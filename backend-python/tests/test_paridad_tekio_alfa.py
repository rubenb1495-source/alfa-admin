from __future__ import annotations

from decimal import Decimal

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_finanzas import InstrumentoFinanciero
from app.seguridad import generar_hash_clave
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
    insts_usd = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.moneda == "USD", InstrumentoFinanciero.activo.is_(True))
        .order_by(InstrumentoFinanciero.id.asc())
        .all()
    )
    assert suc is not None and len(insts_usd) >= 2

    emp = Usuario(
        nombre="Carlos Colaborador",
        usuario="carlos_emp",
        correo="carlos.emp@alfadigitalstore.com",
        clave_hash=generar_hash_clave("Clave2026!"),
        rol=RolUsuario.ASESORA.value,
        cedula="V-25123456",
        cargo="Asesor Comercial",
        salario_base_usd=Decimal("300.00"),
        bono_alimentacion_usd=Decimal("60.00"),
        bonos_fijos_usd=Decimal("40.00"),
        sucursal_id=suc.id,
        activo=True,
    )
    bd.add(emp)
    bd.commit()
    emp_id = emp.id
    inst1_id = insts_usd[0].id
    inst2_id = insts_usd[1].id
    suc_id = suc.id
    bd.close()

    def _override_bd():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[obtener_bd] = _override_bd
    cliente = TestClient(app)
    yield {
        "cliente": cliente,
        "emp_id": emp_id,
        "inst1_id": inst1_id,
        "inst2_id": inst2_id,
        "suc_id": suc_id,
    }
    app.dependency_overrides.clear()


def _login_admin(cliente: TestClient) -> dict[str, str]:
    r = cliente.post(
        "/api/auth/login",
        json={"usuario": "direccion@alfaimportaciones.com", "clave": "Alfa2026!"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_paridad_tekio_prestamos_cierre_y_nomina_rapida(entorno):
    cliente: TestClient = entorno["cliente"]
    emp_id: int = entorno["emp_id"]
    inst1_id: int = entorno["inst1_id"]
    inst2_id: int = entorno["inst2_id"]
    suc_id: int = entorno["suc_id"]

    hdr = _login_admin(cliente)

    # 1. Préstamos: tasa mensual + SOLO_INTERES + ABONO_CAPITAL + liquidación
    r_pre = cliente.post(
        "/api/contabilidad/prestamos",
        headers=hdr,
        json={
            "acreedor": "Banco Prueba",
            "concepto": "Línea rotativa",
            "capital_usd": 1000,
            "tasa_interes_mensual_pct": 3,
            "instrumento_ingreso_id": inst1_id,
        },
    )
    assert r_pre.status_code == 201, r_pre.text
    pid = r_pre.json()["id"]

    r_list = cliente.get("/api/contabilidad/prestamos", headers=hdr)
    assert r_list.status_code == 200
    p_row = next(x for x in r_list.json() if x["id"] == pid)
    assert p_row["interes_mensual_sugerido_usd"] == 30.0

    r_si = cliente.post(
        f"/api/contabilidad/prestamos/{pid}/pagar",
        headers=hdr,
        json={
            "modalidad_pago": "SOLO_INTERES",
            "monto_capital_usd": 0,
            "monto_interes_usd": 30,
            "instrumento_pago_id": inst1_id,
        },
    )
    assert r_si.status_code == 200, r_si.text
    assert r_si.json()["saldo_capital_usd"] == 1000.0

    r_liq = cliente.post(
        f"/api/contabilidad/prestamos/{pid}/pagar",
        headers=hdr,
        json={
            "modalidad_pago": "ABONO_CAPITAL",
            "monto_capital_usd": 1000,
            "monto_interes_usd": 30,
            "instrumento_pago_id": inst1_id,
        },
    )
    assert r_liq.status_code == 200, r_liq.text
    assert r_liq.json()["estado"] == "PAGADO"

    # 2. Cierre Diario: recibir caja no contamina recibido_por_instrumento
    r_rec = cliente.post(
        "/api/cierre-diario/recibir-caja",
        headers=hdr,
        json={
            "instrumento_origen_id": inst1_id,
            "instrumento_destino_id": inst2_id,
            "monto_origen": 250,
            "observacion": "Entrega efectivo cierre",
        },
    )
    assert r_rec.status_code == 201, r_rec.text

    r_cie = cliente.get(f"/api/cierre-diario?sucursal_id={suc_id}&alcance=TIENDA", headers=hdr)
    assert r_cie.status_code == 200, r_cie.text
    cie = r_cie.json()
    assert "total_ventas_regular_usd" in cie["ventas_dia"]
    assert cie["recibido_por_instrumento"]["total_usd"] == 0.0

    # 3. Nómina: buscador por cédula + préstamo personal + quincena con descuento parcial y total
    r_bus = cliente.get("/api/admin/nominas/personal-rapido?q=25123456", headers=hdr)
    assert r_bus.status_code == 200, r_bus.text
    assert len(r_bus.json()) == 1
    assert r_bus.json()[0]["quincena_sugerida_usd"] == 200.0

    # Otorgar préstamo personal de $100
    r_pp = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=hdr,
        json={
            "usuario_id": emp_id,
            "tipo_pago": "PRESTAMO",
            "monto_usd": 100,
            "instrumento_id": inst1_id,
            "notas": "Préstamo emergencia",
        },
    )
    assert r_pp.status_code == 201, r_pp.text
    assert r_pp.json()["nuevo_saldo_deuda_usd"] == 100.0

    # Pagar quincena ($200) descontando $60 parcial -> neto $140, saldo deuda $40
    r_q1 = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=hdr,
        json={
            "usuario_id": emp_id,
            "tipo_pago": "QUINCENA",
            "quincena": "2026-12-Q1",
            "descuento_deuda_usd": 60,
            "instrumento_id": inst1_id,
        },
    )
    assert r_q1.status_code == 201, r_q1.text
    assert r_q1.json()["monto_bruto_usd"] == 200.0
    assert r_q1.json()["neto_desembolsado_usd"] == 140.0
    assert r_q1.json()["nuevo_saldo_deuda_usd"] == 40.0

    # Pagar 2da quincena ($200) descontando $40 total -> neto $160, saldo deuda $0
    r_q2 = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=hdr,
        json={
            "usuario_id": emp_id,
            "tipo_pago": "QUINCENA",
            "quincena": "2026-12-Q2",
            "descuento_deuda_usd": 40,
            "instrumento_id": inst1_id,
        },
    )
    assert r_q2.status_code == 201, r_q2.text
    assert r_q2.json()["neto_desembolsado_usd"] == 160.0
    assert r_q2.json()["nuevo_saldo_deuda_usd"] == 0.0

    # Balance General cuadrado en $0.00
    r_bal = cliente.get("/api/contabilidad/balance-general", headers=hdr)
    assert r_bal.status_code == 200
    assert r_bal.json()["ecuacion_cuadrada"] is True


def test_vueltos_pm_tasa_bcv_y_bs_exacto(entorno):
    """Valida creación de vuelto PM con tasa BCV y pago con override de monto exacto en Bs."""
    cliente: TestClient = entorno["cliente"]
    emp_id: int = entorno["emp_id"]
    inst1_id: int = entorno["inst1_id"]
    suc_id: int = entorno["suc_id"]
    hdr = _login_admin(cliente)

    # Confirmar tasa del día (BCV 50, USDT 60)
    r_tasa = cliente.post(
        "/api/tasas/hoy/confirmar",
        headers=hdr,
        json={"tasa_bcv": 50.0, "tasa_usdt": 60.0, "porcentaje_recargo": 20.0},
    )
    assert r_tasa.status_code == 200, r_tasa.text

    # Buscar un instrumento BS para pagar el vuelto
    r_insts = cliente.get("/api/finanzas/instrumentos", headers=hdr)
    assert r_insts.status_code == 200
    inst_bs = next(i for i in r_insts.json() if i["moneda"] == "BS")

    # Crear artículo con stock en la sucursal
    r_art = cliente.post(
        "/api/catalogo",
        headers=hdr,
        json={
            "sku": "SKU-VUELTO-01",
            "descripcion": "Mouse Test Vuelto",
            "tipo": "ACCESORIO",
            "categoria": "Periféricos",
            "costo_referencia_usd": 10.0,
            "precio_promo_usd": 50.0,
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
            "almacen_destino_id": suc_id,
            "items": [
                {
                    "tipo_item": "ACCESORIO",
                    "sku": "SKU-VUELTO-01",
                    "descripcion": "Mouse Test Vuelto",
                    "cantidad": 5,
                    "costo_unitario_usd": 10.0,
                    "precio_promo_usd": 50.0,
                }
            ],
        },
    )
    assert r_ing.status_code == 201, r_ing.text

    # Crear venta de $50 pagando $60 en efectivo USD con $10 de vuelto en Bs a Tasa BCV (500 Bs)
    r_vta = cliente.post(
        "/api/ventas",
        headers=hdr,
        json={
            "sucursal_id": suc_id,
            "asesor_id": emp_id,
            "origen_venta": "PASILLO",
            "items": [{"articulo_id": art_id, "cantidad": 1}],
            "pagos": [{"instrumento_id": inst1_id, "monto_moneda_origen": 60.0, "referencia": "EFE-60"}],
            "vuelto_pago_movil": {
                "vuelto_usd": 10.0,
                "tipo_tasa": "BCV",
                "cliente_banco": "Banesco",
                "cliente_telefono": "04141112233",
                "cliente_cedula": "V-12345678",
                "cliente_titular": "Juan Cliente",
            },
        },
    )
    assert r_vta.status_code == 201, r_vta.text

    r_list = cliente.get("/api/administracion/vueltos?estado=PENDIENTE", headers=hdr)
    assert r_list.status_code == 200, r_list.text
    data_list = r_list.json()
    assert data_list["tasa_bcv_hoy"] == 50.0
    assert data_list["tasa_usdt_hoy"] == 60.0
    vuelto = data_list["items"][0]
    assert vuelto["vuelto_bs"] == 500.0
    assert vuelto["tasa_usdt_aplicada"] == 50.0

    # Pagar sobrescribiendo con Bs exacto (555.00 Bs)
    r_pay = cliente.post(
        f"/api/administracion/vueltos/{vuelto['id']}/pagar",
        headers=hdr,
        json={
            "cuenta_salida_id": inst_bs["id"],
            "referencia_pago": "PM-55500",
            "tipo_tasa": "BS_EXACTO",
            "monto_bs_override": 555.0,
        },
    )
    assert r_pay.status_code == 200, r_pay.text
    pagado = r_pay.json().get("vuelto", r_pay.json())
    assert pagado["vuelto_bs"] == 555.0
    assert pagado["tasa_usdt_aplicada"] == 55.5


def test_compras_transito_financiamiento_mixto_y_recepcion(entorno):
    """Valida compra EN_TRANSITO (1.1.06) con financiamiento mixto Contado+Crédito+Préstamo y recepción física."""
    cliente: TestClient = entorno["cliente"]
    inst1_id: int = entorno["inst1_id"]
    suc_id: int = entorno["suc_id"]
    hdr = _login_admin(cliente)

    r_art = cliente.post(
        "/api/catalogo",
        headers=hdr,
        json={
            "sku": "EQ-TRN-300",
            "descripcion": "Laptop Dell Latitude 5420",
            "tipo": "EQUIPO",
            "categoria": "Laptop",
            "costo_referencia_usd": 300.0,
            "precio_promo_usd": 450.0,
        },
    )
    assert r_art.status_code == 201, r_art.text

    r_ing = cliente.post(
        "/api/logistica/ingresos",
        headers=hdr,
        json={
            "tipo_ingreso": "COMPRA_INTERNACIONAL",
            "proveedor_nombre": "Miami Tech Wholesale",
            "almacen_destino_id": suc_id,
            "referencia_factura": "INV-MIAMI-001",
            "recibida": False,
            "pagos_compra": [
                {"tipo": "CONTADO", "monto_usd": 100.0, "instrumento_id": inst1_id, "referencia": "ZELLE-100"},
                {"tipo": "CREDITO", "monto_usd": 150.0, "referencia": "CRED-150", "descripcion": "30 días"},
                {"tipo": "PRESTAMO", "monto_usd": 50.0, "descripcion": "Socio Financista"},
            ],
            "items": [
                {
                    "sku": "EQ-TRN-300",
                    "serial": "SN-TRN-5420-01",
                    "cantidad": 1,
                    "costo_unitario_usd": 300.0,
                    "precio_venta_usd": 450.0,
                }
            ],
        },
    )
    assert r_ing.status_code == 201, r_ing.text
    ing = r_ing.json()
    assert ing["estado"] == "EN_TRANSITO"
    compra_id = ing["id"]

    # Balance General antes de recibir: 1.1.06 == $300.00 y ecuación cuadrada
    r_bal1 = cliente.get("/api/contabilidad/balance-general", headers=hdr)
    assert r_bal1.status_code == 200, r_bal1.text
    bal1 = r_bal1.json()
    assert bal1["ecuacion_cuadrada"] is True
    act1 = {a["codigo"]: a["saldo_usd"] for a in bal1["activos"]["detalle"]}
    assert act1["1.1.06"] == 300.0

    # Recibir físicamente la compra en almacén (reclasifica 1.1.06 -> 1.1.04)
    r_rec = cliente.post(f"/api/logistica/compras/{compra_id}/recibir", headers=hdr)
    assert r_rec.status_code == 200, r_rec.text
    rec = r_rec.json()
    assert rec["estado"] == "RECIBIDA"
    assert rec["equipos_recibidos"] == 1
    assert rec["reclasificado_usd"] == 300.0

    # Balance General tras recepción: 1.1.06 == $0.00, 1.1.04 >= $300.00 y ecuación cuadrada
    r_bal2 = cliente.get("/api/contabilidad/balance-general", headers=hdr)
    assert r_bal2.status_code == 200, r_bal2.text
    bal2 = r_bal2.json()
    assert bal2["ecuacion_cuadrada"] is True
    act2 = {a["codigo"]: a["saldo_usd"] for a in bal2["activos"]["detalle"]}
    assert act2["1.1.06"] == 0.0
    assert act2["1.1.04"] >= 300.0


def test_reparto_utilidades_socios(entorno):
    """Valida panel de utilidades y reparto proporcional con 3 socios iguales (33.33/33.33/33.34)."""
    cliente: TestClient = entorno["cliente"]
    inst1_id: int = entorno["inst1_id"]
    hdr = _login_admin(cliente)

    r_get = cliente.get("/api/contabilidad/utilidades", headers=hdr)
    assert r_get.status_code == 200, r_get.text
    assert "utilidad_disponible_usd" in r_get.json()

    r_rep = cliente.post(
        "/api/contabilidad/utilidades/repartir",
        headers=hdr,
        json={
            "monto_total_usd": 300.0,
            "instrumento_pago_id": inst1_id,
            "descripcion": "Reparto prueba",
            "socios": [
                {"nombre": "Socio A", "porcentaje": 33.33},
                {"nombre": "Socio B", "porcentaje": 33.33},
                {"nombre": "Socio C", "porcentaje": 33.34},
            ],
        },
    )
    assert r_rep.status_code == 201, r_rep.text
    rep = r_rep.json()
    assert rep["monto_total_usd"] == 300.0
    assert len(rep["desglose"]) == 3
    assert round(sum(d["monto_usd"] for d in rep["desglose"]), 2) == 300.0

    r_bal = cliente.get("/api/contabilidad/balance-general", headers=hdr)
    assert r_bal.status_code == 200
    assert r_bal.json()["ecuacion_cuadrada"] is True
