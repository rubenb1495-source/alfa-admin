"""
Pruebas de Nómina Quincenal con Prorrateo (Ingreso/Egreso), Días Extras,
Horas Extras, Días No Trabajados, Bloqueo 400 y Comprobante PDF con firmas:
1. Empleado $300/mes ($10/día, $1.25/hr), ingreso día 6 de Q1 (10 días = $100.00),
   + 1 día extra (1.0x = $10.00), + 4 horas extras (1.5x = $7.50),
   - 1 día no trabajado (-$10.00) -> Neto exacto = $107.50.
2. Empleado con fecha_egreso a mitad de quincena -> prorrateo exacto.
3. Bloqueo 400 al intentar pagar más cuando el neto prorrateado ya se cubrió al 100%,
   permitiendo únicamente ADELANTO_SUELDO.
4. Generación 200 OK del PDF con desglose de asignaciones/deducciones y firmas.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import EstadoSucursal, Sucursal, Usuario
from app.modelos_finanzas import InstrumentoFinanciero
from app.seguridad import generar_hash_clave
from app.semilla import ejecutar_semilla
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.semilla_finanzas import ejecutar_semilla_finanzas
from app.servicios.nomina_calculo import calcular_nomina_quincena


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

    suc = (
        bd.query(Sucursal)
        .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
        .order_by(Sucursal.id.asc())
        .first()
    )
    inst_efe = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.nombre == "Efectivo divisas")
        .first()
    )
    assert suc is not None and inst_efe is not None

    emp_ingreso = Usuario(
        nombre="Empleado Ingreso Dia 6",
        usuario="emp_ing_6",
        correo="emp.ing6@alfaimportaciones.com",
        clave_hash=generar_hash_clave("Clave2026!"),
        rol="ASESORA",
        sucursal_id=suc.id,
        fecha_ingreso=date(2026, 12, 6),
        horas_jornada_diaria=Decimal("8.00"),
        salario_base_usd=Decimal("300.00"),
        bono_alimentacion_usd=Decimal("0.00"),
        bonos_fijos_usd=Decimal("0.00"),
        activo=True,
        tiene_acceso=False,
    )
    emp_egreso = Usuario(
        nombre="Empleado Egreso Mitad Q",
        usuario="emp_egr_q",
        correo="emp.egrq@alfaimportaciones.com",
        clave_hash=generar_hash_clave("Clave2026!"),
        rol="ASESORA",
        sucursal_id=suc.id,
        fecha_ingreso=date(2026, 1, 1),
        fecha_egreso=date(2026, 12, 8),
        horas_jornada_diaria=Decimal("8.00"),
        salario_base_usd=Decimal("300.00"),
        bono_alimentacion_usd=Decimal("0.00"),
        bonos_fijos_usd=Decimal("0.00"),
        activo=True,
        tiene_acceso=False,
    )
    bd.add_all([emp_ingreso, emp_egreso])
    bd.commit()
    bd.refresh(emp_ingreso)
    bd.refresh(emp_egreso)

    datos = {
        "emp_ing_id": emp_ingreso.id,
        "emp_egr_id": emp_egreso.id,
        "efe_id": inst_efe.id,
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
    yield cliente, datos
    app.dependency_overrides.clear()


def _login_admin(cliente: TestClient) -> dict[str, str]:
    r = cliente.post(
        "/api/auth/login",
        json={"usuario": "direccion@alfaimportaciones.com", "clave": "Alfa2026!"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_calculo_puro_prorrateo_ingreso_extras_faltas():
    res = calcular_nomina_quincena(
        sueldo_base_mensual=Decimal("300.00"),
        fecha_inicio_q=date(2026, 12, 1),
        fecha_fin_q=date(2026, 12, 15),
        fecha_ingreso=date(2026, 12, 6),
        horas_jornada_diaria=Decimal("8.00"),
        dias_extras=Decimal("1.00"),
        factor_dia_extra=Decimal("1.00"),
        horas_extras=Decimal("4.00"),
        factor_hora_extra=Decimal("1.50"),
        dias_no_trabajados=Decimal("1.00"),
    )
    assert res["salario_diario_usd"] == 10.0
    assert res["salario_hora_usd"] == 1.25
    assert res["dias_laborados_prorrateo"] == 10.0
    assert res["es_prorrateado"] is True
    assert res["monto_prorrateado_usd"] == 100.0
    assert res["monto_dias_extras_usd"] == 10.0
    assert res["monto_horas_extras_usd"] == 7.5
    assert res["monto_descuento_faltas_usd"] == 10.0
    assert res["sueldo_neto_quincena_usd"] == 107.5


def test_flujo_api_prorrateo_bloqueo_400_adelanto_y_pdf(entorno):
    cliente, datos = entorno
    hdr = _login_admin(cliente)
    uid = datos["emp_ing_id"]

    # 1. Consultar estado-quincena con novedades -> neto exacto $107.50
    st = cliente.get(
        f"/api/admin/nominas/estado-quincena?usuario_id={uid}&quincena=2026-12-Q1"
        "&dias_extras=1&factor_dia_extra=1.0&horas_extras=4&factor_hora_extra=1.5&dias_no_trabajados=1",
        headers=hdr,
    )
    assert st.status_code == 200, st.text
    st_json = st.json()
    assert st_json["dias_laborados_prorrateo"] == 10.0
    assert st_json["es_prorrateado"] is True
    assert st_json["sueldo_neto_quincena_usd"] == 107.5
    assert st_json["faltante_sueldo_usd"] == 107.5

    # 2. Registrar pago quincenal por $107.50 exactos (sin pasar monto_usd -> lo calcula automático)
    r_pago = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=hdr,
        json={
            "usuario_id": uid,
            "tipo_pago": "QUINCENA",
            "quincena": "2026-12-Q1",
            "instrumento_id": datos["efe_id"],
            "dias_extras": 1,
            "factor_dia_extra": 1.0,
            "horas_extras": 4,
            "factor_hora_extra": 1.5,
            "dias_no_trabajados": 1,
            "detalle_novedades": "Ingresó 06/12, 1 día extra, 4h extras, faltó 1 día",
            "referencia_pago": "Q1-PROR-10750",
        },
    )
    assert r_pago.status_code == 201, r_pago.text
    pago_json = r_pago.json()
    assert pago_json["neto_desembolsado_usd"] == 107.5
    pdf_url = pago_json["comprobante_pdf_url"]
    assert pdf_url and pdf_url.endswith("/pdf")

    # 3. Bloqueo 400 al intentar pagar más en la quincena ya cubierta al 100%
    r_bloq = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=hdr,
        json={
            "usuario_id": uid,
            "tipo_pago": "QUINCENA",
            "quincena": "2026-12-Q1",
            "monto_usd": 10,
            "instrumento_id": datos["efe_id"],
        },
    )
    assert r_bloq.status_code == 400, r_bloq.text

    # 4. Pero SÍ permite registrar ADELANTO_SUELDO
    r_adl = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=hdr,
        json={
            "usuario_id": uid,
            "tipo_pago": "ADELANTO_SUELDO",
            "monto_usd": 25,
            "instrumento_id": datos["efe_id"],
            "notas": "Adelanto quincena siguiente",
        },
    )
    assert r_adl.status_code == 201, r_adl.text
    assert r_adl.json()["tipo_pago"] == "ADELANTO"

    # 5. Comprobante PDF 200 OK
    r_pdf = cliente.get(pdf_url, headers=hdr)
    assert r_pdf.status_code == 200, r_pdf.text
    assert r_pdf.headers.get("content-type", "").startswith("application/pdf")
    assert r_pdf.content.startswith(b"%PDF")


def test_prorrateo_por_fecha_egreso(entorno):
    cliente, datos = entorno
    hdr = _login_admin(cliente)
    uid = datos["emp_egr_id"]

    # Empleado con fecha_egreso = 2026-12-08 en Q1 (01 al 08 = 8 días -> $80.00)
    st = cliente.get(
        f"/api/admin/nominas/estado-quincena?usuario_id={uid}&quincena=2026-12-Q1",
        headers=hdr,
    )
    assert st.status_code == 200, st.text
    st_json = st.json()
    assert st_json["es_prorrateado"] is True
    assert st_json["dias_laborados_prorrateo"] == 8.0
    assert st_json["monto_prorrateado_usd"] == 80.0
    assert st_json["sueldo_neto_quincena_usd"] == 80.0
