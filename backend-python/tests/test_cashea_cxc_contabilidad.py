"""
Pruebas de auditoría contable y de tesorería para Cashea:
1. Bloqueo 400 Bad Request al intentar usar CASHEA o CXC como instrumento líquido de pago/egreso/tesorería.
2. Doble momento contable:
   - Momento 1 (POS venta Cashea): inicial líquida -> 1.1.01, 100% financiado -> 1.1.07 CxC Cashea (separada de 1.1.02),
     sin gastos de comisiones Cashea todavía, y Cierre Diario excluye Cashea financiado de recibido líquido.
   - Momento 2 (liquidación Cashea): neto real -> 1.1.01, descuento real -> 8.1.01, cancela 100% de 1.1.07 CxC Cashea.
   - Balance General cuadrado en todo momento.
"""
from __future__ import annotations

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import Sucursal
from app.modelos_finanzas import InstrumentoFinanciero
from app.semilla import ejecutar_semilla
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.semilla_finanzas import ejecutar_semilla_finanzas


@pytest.fixture()
def entorno():
    motor = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=motor)
    Sesion = sessionmaker(autocommit=False, autoflush=False, bind=motor)

    bd = Sesion()
    ejecutar_semilla(bd)
    ejecutar_semilla_finanzas(bd)
    ejecutar_semilla_contabilidad(bd)

    suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
    inst_efe = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre == "Efectivo divisas").first()
    inst_cashea = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre.ilike("%cashea%")).first()
    inst_cxc = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre.ilike("%cuenta por cobrar%")).first()
    inst_zelle = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre == "Zelle").first()
    assert suc and inst_efe and inst_cashea and inst_cxc and inst_zelle

    ids = {
        "suc_id": suc.id,
        "efe_id": inst_efe.id,
        "cashea_id": inst_cashea.id,
        "cxc_id": inst_cxc.id,
        "zelle_id": inst_zelle.id,
    }
    bd.close()

    def _override_bd():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[obtener_bd] = _override_bd
    cliente = TestClient(app)
    yield cliente, ids
    app.dependency_overrides.clear()


def _login_admin(cliente: TestClient) -> dict[str, str]:
    r = cliente.post(
        "/api/auth/login",
        json={"usuario": "direccion@alfaimportaciones.com", "clave": "Alfa2026!"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_bloqueo_400_cashea_y_cxc_en_egresos_y_tesoreria(entorno):
    cliente, ids = entorno
    hdr = _login_admin(cliente)

    # 1. GET /api/finanzas/instrumentos marca es_liquido=False para Cashea y CxC
    r_insts = cliente.get("/api/finanzas/instrumentos", headers=hdr)
    assert r_insts.status_code == 200
    por_id = {i["id"]: i for i in r_insts.json()}
    assert por_id[ids["efe_id"]]["es_liquido"] is True
    assert por_id[ids["cashea_id"]]["es_liquido"] is False
    assert por_id[ids["cxc_id"]]["es_liquido"] is False

    # 2. Crear factura de gasto y luego intentar pagarla usando CASHEA -> 400
    r_gasto = cliente.post(
        "/api/admin/gastos",
        headers=hdr,
        json={
            "rif_proveedor": "J-12345678-9",
            "razon_social": "Proveedor Luz",
            "numero_factura": "FAC-001",
            "fecha_emision": "2026-12-01",
            "categoria": "Servicios",
            "base_imponible_bs": 0,
            "monto_exento_bs": 5000,
            "alicuota_iva": 0,
            "igtf_bs": 0,
        },
    )
    assert r_gasto.status_code == 201, r_gasto.text
    gasto_id = r_gasto.json()["id"]

    r_pagar_gasto = cliente.post(
        f"/api/admin/gastos/{gasto_id}/pagar",
        headers=hdr,
        json={
            "instrumento_pago_id": ids["cashea_id"],
            "monto_usd": 50.0,
            "referencia": "PAGO-BAD",
        },
    )
    assert r_pagar_gasto.status_code == 400, r_pagar_gasto.text

    # 3. Intentar traslado de tesorería desde CASHEA -> 400
    r_tes = cliente.post(
        "/api/tesoreria/movimientos",
        headers=hdr,
        json={
            "tipo": "TRASLADO",
            "instrumento_origen_id": ids["cashea_id"],
            "instrumento_destino_id": ids["efe_id"],
            "monto_origen": 50.0,
            "nota": "Intento ilegal",
        },
    )
    assert r_tes.status_code == 400, r_tes.text

    # 4. Intentar reparto de utilidades desde CXC -> 400
    r_util = cliente.post(
        "/api/contabilidad/utilidades/repartir",
        headers=hdr,
        json={
            "monto_total_usd": 100.0,
            "instrumento_pago_id": ids["cxc_id"],
            "socios": [{"nombre": "Socio 1", "porcentaje": 100.0}],
        },
    )
    assert r_util.status_code == 400, r_util.text


def test_venta_cashea_doble_momento_contable_y_cierre_diario(entorno):
    cliente, ids = entorno
    hdr = _login_admin(cliente)

    # Confirmar tasa del día (BCV 50, USDT 60, Recargo 20% -> Promo $250 => Regular $300)
    r_tasa = cliente.post(
        "/api/tasas/hoy/confirmar",
        headers=hdr,
        json={"tasa_bcv": 50.0, "tasa_usdt": 60.0, "porcentaje_recargo": 20.0},
    )
    assert r_tasa.status_code == 200, r_tasa.text

    # Crear artículo ($250 promo -> $300 regular con recargo 20%) e ingresar stock
    r_art = cliente.post(
        "/api/catalogo",
        headers=hdr,
        json={
            "sku": "AC-CASHEA-300",
            "descripcion": "Tablet Cashea Test",
            "tipo": "ACCESORIO",
            "categoria": "Tablets",
            "costo_referencia_usd": 150.0,
            "precio_promo_usd": 250.0,
        },
    )
    assert r_art.status_code == 201, r_art.text
    art_id = r_art.json()["id"]

    r_ing = cliente.post(
        "/api/logistica/ingresos",
        headers=hdr,
        json={
            "tipo_ingreso": "COMPRA_NACIONAL",
            "proveedor_nombre": "Proveedor Test",
            "almacen_destino_id": ids["suc_id"],
            "items": [
                {
                    "tipo_item": "ACCESORIO",
                    "sku": "AC-CASHEA-300",
                    "descripcion": "Tablet Cashea Test",
                    "cantidad": 5,
                    "costo_unitario_usd": 150.0,
                    "precio_promo_usd": 250.0,
                }
            ],
        },
    )
    assert r_ing.status_code == 201, r_ing.text

    # Balance inicial antes de la venta
    bal0 = cliente.get("/api/contabilidad/balance-general", headers=hdr).json()
    act0 = {a["codigo"]: a["saldo_usd"] for a in bal0["activos"]["detalle"]}
    cajas0 = act0["1.1.01"]

    # MOMENTO 1: Emitir venta Cashea ($300 regular = $100 inicial efectivo USD + $200 financiado Cashea)
    r_vta = cliente.post(
        "/api/ventas",
        headers=hdr,
        json={
            "sucursal_id": ids["suc_id"],
            "origen_venta": "PASILLO",
            "numero_orden_cashea": "CSH-990011",
            "items": [{"articulo_id": art_id, "cantidad": 1}],
            "pagos": [
                {"instrumento_id": ids["efe_id"], "monto_moneda_origen": 100.0, "referencia": "INI-100"},
                {"instrumento_id": ids["cashea_id"], "monto_moneda_origen": 200.0, "referencia": "CSH-990011"},
            ],
        },
    )
    assert r_vta.status_code == 201, r_vta.text

    # Verificar Balance General tras Momento 1:
    # - 1.1.01 Cajas y Bancos subió SOLO $100.00 (no $300!)
    # - 1.1.07 CxC Cashea == $200.00 (100% financiado)
    # - 1.1.02 CxC Clientes == $0.00
    # - Balance cuadrado
    bal1 = cliente.get("/api/contabilidad/balance-general", headers=hdr).json()
    assert bal1["ecuacion_cuadrada"] is True
    act1 = {a["codigo"]: a["saldo_usd"] for a in bal1["activos"]["detalle"]}
    assert round(act1["1.1.01"] - cajas0, 2) == 100.0
    assert act1["1.1.07"] == 200.0
    assert act1["1.1.02"] == 0.0

    # Verificar Cierre Diario: recibido_por_instrumento suma SOLO $100 (excluye los $200 de Cashea CxC)
    r_cie = cliente.get(f"/api/cierre-diario?alcance=TIENDA&sucursal_id={ids['suc_id']}", headers=hdr)
    assert r_cie.status_code == 200, r_cie.text
    cie = r_cie.json()
    assert cie["recibido_por_instrumento"]["total_usd"] == 100.0
    assert cie["ventas_dia"]["cashea_financiado_usd"] == 200.0
    assert "Financiado Cashea (CxC)" in cie["mensaje_whatsapp"]

    # MOMENTO 2: Liquidar la orden Cashea depositando el neto en Zelle
    r_c_list = cliente.get("/api/finanzas/cashea", headers=hdr)
    assert r_c_list.status_code == 200, r_c_list.text
    ord_cashea = r_c_list.json()["items"][0]
    neto_esperado = ord_cashea["cashea_neto_por_cobrar_usd"]

    # Intentar liquidar usando CASHEA como destino -> 400
    r_cob_bad = cliente.post(
        f"/api/finanzas/cashea/{ord_cashea['id']}/registrar-cobro",
        headers=hdr,
        json={"instrumento_destino_id": ids["cashea_id"], "referencia": "BAD-01"},
    )
    assert r_cob_bad.status_code == 400, r_cob_bad.text

    # Liquidar correctamente hacia Zelle (instrumento líquido)
    r_cob = cliente.post(
        f"/api/finanzas/cashea/{ord_cashea['id']}/registrar-cobro",
        headers=hdr,
        json={"instrumento_destino_id": ids["zelle_id"], "referencia": "ZELLE-CSH-990011"},
    )
    assert r_cob.status_code == 200, r_cob.text

    # Verificar Balance General tras Momento 2:
    # - 1.1.07 CxC Cashea == $0.00 (100% cancelado)
    # - 1.1.01 Cajas y Bancos subió por el neto real depositado
    # - Balance General cuadrado
    bal2 = cliente.get("/api/contabilidad/balance-general", headers=hdr).json()
    assert bal2["ecuacion_cuadrada"] is True
    act2 = {a["codigo"]: a["saldo_usd"] for a in bal2["activos"]["detalle"]}
    assert act2["1.1.07"] == 0.0
    assert round(act2["1.1.01"] - act1["1.1.01"], 2) == round(neto_esperado, 2)
