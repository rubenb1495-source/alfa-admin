from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import CatalogoArticulo, CatalogoPrecio, Sucursal, TipoArticulo
from app.modelos_finanzas import InstrumentoFinanciero, MonedaInstrumento, Pago
from app.rutas.tasas import obtener_fecha_hoy
from app.rutas.vueltos import calcular_fecha_limite_pago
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
    bd.close()

    def override_bd():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[obtener_bd] = override_bd
    client = TestClient(app)
    yield client, Sesion
    app.dependency_overrides.clear()


def _login(client: TestClient, usuario: str, clave: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"usuario": usuario, "clave": clave})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_regla_plazos_fecha_limite_vueltos_caracas():
    tz = ZoneInfo("America/Caracas")

    # Martes 2026-12-01 15:30 -> Miércoles 2026-12-02 11:00 AM
    martes = datetime(2026, 12, 1, 15, 30, tzinfo=tz)
    lim_mar = calcular_fecha_limite_pago(martes)
    assert lim_mar.year == 2026 and lim_mar.month == 12 and lim_mar.day == 2
    assert lim_mar.hour == 11 and lim_mar.minute == 0

    # Viernes 2026-12-04 16:00 -> Lunes 2026-12-07 11:00 AM
    viernes = datetime(2026, 12, 4, 16, 0, tzinfo=tz)
    lim_vie = calcular_fecha_limite_pago(viernes)
    assert lim_vie.year == 2026 and lim_vie.month == 12 and lim_vie.day == 7
    assert lim_vie.hour == 11 and lim_vie.minute == 0

    # Sábado 2026-12-05 14:00 -> Lunes 2026-12-07 11:00 AM
    sabado = datetime(2026, 12, 5, 14, 0, tzinfo=tz)
    lim_sab = calcular_fecha_limite_pago(sabado)
    assert lim_sab.year == 2026 and lim_sab.month == 12 and lim_sab.day == 7
    assert lim_sab.hour == 11 and lim_sab.minute == 0

    # Domingo 2026-12-06 12:00 -> Lunes 2026-12-07 11:00 AM
    domingo = datetime(2026, 12, 6, 12, 0, tzinfo=tz)
    lim_dom = calcular_fecha_limite_pago(domingo)
    assert lim_dom.year == 2026 and lim_dom.month == 12 and lim_dom.day == 7
    assert lim_dom.hour == 11 and lim_dom.minute == 0


def test_flujo_completo_vuelto_pago_movil_contabilidad_alertas_y_cierre(entorno):
    client, Sesion = entorno
    h_admin = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")
    hoy_str = obtener_fecha_hoy().isoformat()

    # 1. Confirmar tasa del día con USDT = Bs 58.00
    r_tasa = client.post(
        "/api/tasas/hoy/confirmar",
        headers=h_admin,
        json={"tasa_bcv": 55.0, "tasa_usdt": 58.0, "porcentaje_recargo": 20.0},
    )
    assert r_tasa.status_code == 200, r_tasa.text

    bd = Sesion()
    suc = bd.query(Sucursal).filter(Sucursal.nombre == "Local T38").first()
    assert suc is not None
    inst_efe_usd = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.moneda == MonedaInstrumento.USD.value)
        .first()
    )
    inst_banco_bs = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.moneda == MonedaInstrumento.BS.value)
        .first()
    )
    assert inst_efe_usd is not None and inst_banco_bs is not None
    suc_id = suc.id
    efe_usd_id = inst_efe_usd.id
    banco_bs_id = inst_banco_bs.id
    banco_bs_nombre = inst_banco_bs.nombre
    bd.close()

    # 2. Crear accesorio de $85.00 e ingresar stock
    r_art = client.post(
        "/api/catalogo",
        headers=h_admin,
        json={
            "sku": "AC-MOUSE-85",
            "descripcion": "Combo Teclado y Mouse Pro",
            "tipo": "ACCESORIO",
            "categoria": "Periféricos",
            "costo_referencia_usd": 45.0,
            "precio_promo_usd": 85.0,
        },
    )
    assert r_art.status_code == 201, r_art.text
    art_id = r_art.json()["id"]

    r_ing = client.post(
        "/api/logistica/ingresos",
        headers=h_admin,
        json={
            "tipo_ingreso": "COMPRA_NACIONAL",
            "proveedor_nombre": "Proveedor Accesorios",
            "almacen_destino_id": suc_id,
            "fecha": hoy_str,
            "items": [
                {
                    "tipo_item": "ACCESORIO",
                    "sku": "AC-MOUSE-85",
                    "descripcion": "Combo Teclado y Mouse Pro",
                    "cantidad": 5,
                    "costo_unitario_usd": 45.0,
                    "precio_promo_usd": 85.0,
                }
            ],
        },
    )
    assert r_ing.status_code == 201, r_ing.text

    # 3. Venta de $85.00 recibiendo $100.00 en Efectivo USD -> vuelto $15.00 * Bs 58.00 = Bs 870.00
    r_vta = client.post(
        "/api/ventas",
        headers=h_admin,
        json={
            "sucursal_id": suc_id,
            "fecha": hoy_str,
            "origen_venta": "PASILLO",
            "items": [{"articulo_id": art_id, "cantidad": 1}],
            "pagos": [
                {
                    "instrumento_id": efe_usd_id,
                    "monto_moneda_origen": 100.0,
                    "referencia": "BILLETE-100",
                }
            ],
            "vuelto_pago_movil": {
                "activo": True,
                "monto_recibido_usd": 100.0,
                "vuelto_usd": 15.0,
                "tasa_usdt_aplicada": 58.0,
                "cliente_banco": "Banesco",
                "cliente_telefono": "04141234567",
                "cliente_cedula": "V-20123456",
                "cliente_titular": "Juan Pérez",
            },
        },
    )
    assert r_vta.status_code == 201, r_vta.text
    vta = r_vta.json()
    assert vta["estado"] == "CUADRADA"
    assert vta["vuelto_pago_movil"] is not None
    vp = vta["vuelto_pago_movil"]
    assert vp["codigo"] == "VLT-0001"
    assert vp["vuelto_usd"] == 15.0
    assert vp["tasa_usdt_aplicada"] == 58.0
    assert vp["vuelto_bs"] == 870.0
    assert vp["estado"] == "PENDIENTE"

    # Verificar que entró el monto bruto ($100.00) a caja
    assert vta["pagos"][0]["monto_moneda_origen"] == 100.0

    # Verificar Balance General cuadrado en $0.00 estando PENDIENTE
    r_bal1 = client.get("/api/contabilidad/balance-general", headers=h_admin)
    assert r_bal1.status_code == 200, r_bal1.text
    bal1 = r_bal1.json()
    assert bal1["ecuacion_cuadrada"] is True
    assert bal1["diferencia_cuadre_usd"] == 0.0
    cuentas_pasivo_1 = {c["codigo"]: c["saldo_usd"] for c in bal1["pasivos"]["detalle"]}
    assert cuentas_pasivo_1.get("2.1.05") == 15.0

    # Verificar Alertas incluye el vuelto pendiente
    r_al = client.get("/api/alertas/resumen", headers=h_admin)
    assert r_al.status_code == 200, r_al.text
    al = r_al.json()
    assert al["contadores"]["vueltos_pendientes_total"] == 1
    assert al["vueltos_pendientes"][0]["codigo"] == "VLT-0001"

    # 4. Cierre Diario estando PENDIENTE (NO bloquea el cierre y muestra detalle pendiente)
    r_cie_pend = client.get(
        f"/api/cierre-diario?fecha={hoy_str}&alcance=TIENDA&sucursal_id={suc_id}",
        headers=h_admin,
    )
    assert r_cie_pend.status_code == 200, r_cie_pend.text
    cie_p = r_cie_pend.json()
    assert cie_p["vueltos_pago_movil"]["total_pendientes"] == 1
    assert cie_p["vueltos_pago_movil"]["items"][0]["vuelto_bs"] == 870.0
    assert "VUELTOS EN BS" in cie_p["mensaje_whatsapp"]

    # 5. Administración marca el vuelto como PAGADO descontando Bs 870.00 del banco Bs
    r_pag = client.post(
        f"/api/administracion/vueltos/{vp['id']}/pagar",
        headers=h_admin,
        json={
            "cuenta_salida_id": banco_bs_id,
            "referencia_pago": "PM-998877",
            "comprobante_url": "https://comprobantes.alfa/pm-998877",
        },
    )
    assert r_pag.status_code == 200, r_pag.text
    vp_pag = r_pag.json()["vuelto"]
    assert vp_pag["estado"] == "PAGADO"
    assert vp_pag["referencia_pago"] == "PM-998877"
    assert vp_pag["cuenta_salida_nombre"] == banco_bs_nombre

    # Verificar pago EGRESO de Bs 870.00 en Tesorería
    bd = Sesion()
    eg_pago = (
        bd.query(Pago)
        .filter(Pago.origen_tipo == "VUELTO_PAGO_MOVIL", Pago.origen_id == vp["id"])
        .first()
    )
    assert eg_pago is not None
    assert Decimal(eg_pago.monto_moneda_origen) == Decimal("870.00")
    assert eg_pago.instrumento_id == banco_bs_id
    bd.close()

    # Verificar Balance General sigue cuadrado en $0.00 y 2.1.05 queda en $0.00
    r_bal2 = client.get("/api/contabilidad/balance-general", headers=h_admin)
    assert r_bal2.status_code == 200, r_bal2.text
    bal2 = r_bal2.json()
    assert bal2["ecuacion_cuadrada"] is True
    assert bal2["diferencia_cuadre_usd"] == 0.0
    cuentas_pasivo_2 = {c["codigo"]: c["saldo_usd"] for c in bal2["pasivos"]["detalle"]}
    assert cuentas_pasivo_2.get("2.1.05", 0.0) == 0.0

    # 6. Cierre Diario de Tienda y de Administración General reflejan PAGADO + banco + ref
    for qs in (
        f"fecha={hoy_str}&alcance=TIENDA&sucursal_id={suc_id}",
        f"fecha={hoy_str}&alcance=GENERAL",
    ):
        r_cie = client.get(f"/api/cierre-diario?{qs}", headers=h_admin)
        assert r_cie.status_code == 200, r_cie.text
        cie = r_cie.json()
        assert cie["vueltos_pago_movil"]["total_pagados"] == 1
        assert cie["vueltos_pago_movil"]["pagado_hoy_bs"] == 870.0
        item_c = cie["vueltos_pago_movil"]["items"][0]
        assert item_c["numero_nota"] == vta["numero_venta"]
        assert item_c["cuenta_salida_nombre"] == banco_bs_nombre
        assert item_c["referencia_pago"] == "PM-998877"
        assert item_c["estado"] == "PAGADO"
        assert "PM-998877" in cie["mensaje_whatsapp"]
        assert "870.00" in cie["mensaje_whatsapp"]
