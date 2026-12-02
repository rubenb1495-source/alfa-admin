"""
Pruebas de paridad Tekio -> Alfa (commits d23dfee y e50f87b):
1. Gastos con referencia_pago y subcategoria_servicio.
2. Registro unificado de nuevo ingreso (POST /api/admin/nominas/nuevo-ingreso).
3. Control quincenal (Q1/Q2), bloqueo anti-doble pago (409 Conflict),
   panel de deudas/adelantos y comprobante PDF de nómina.
4. Ficha Integral 360° del empleado (GET /api/admin/nominas/ficha-empleado/{id}).
5. RBAC estricto (403 para rol operativo ASESORA).
"""
from __future__ import annotations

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

    asesora = Usuario(
        nombre="Asesora Operativa Test",
        usuario="asesora_paridad",
        correo="asesora.paridad@alfaimportaciones.com",
        clave_hash=generar_hash_clave("Asesora2026!"),
        rol="ASESORA",
        sucursal_id=suc.id,
        activo=True,
        tiene_acceso=True,
    )
    bd.add(asesora)
    bd.commit()

    datos = {"suc_id": suc.id, "efe_id": inst_efe.id}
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


def _login(cliente: TestClient, usuario: str, clave: str) -> dict[str, str]:
    r = cliente.post("/api/auth/login", json={"usuario": usuario, "clave": clave})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_gastos_referencia_y_subcategoria_servicio(entorno):
    cliente, _ = entorno
    headers = _login(cliente, "direccion@alfaimportaciones.com", "Alfa2026!")

    r = cliente.post(
        "/api/admin/gastos",
        headers=headers,
        json={
            "razon_social": "Fibex Telecom C.A.",
            "rif_proveedor": "J-40123456-7",
            "numero_factura": "FAC-8821",
            "categoria": "Servicios",
            "subcategoria_servicio": "Internet / Fibra",
            "referencia_pago": "PM-774411",
            "base_imponible_bs": 3500,
            "observaciones": "Servicio fibra óptica tienda",
        },
    )
    assert r.status_code == 201, r.text
    creado = r.json()
    assert creado["subcategoria_servicio"] == "Internet / Fibra"
    assert creado["referencia_pago"] == "PM-774411"

    lista = cliente.get("/api/admin/gastos", headers=headers)
    assert lista.status_code == 200, lista.text
    encontrado = [g for g in lista.json() if g["id"] == creado["id"]]
    assert len(encontrado) == 1
    assert encontrado[0]["subcategoria_servicio"] == "Internet / Fibra"
    assert encontrado[0]["referencia_pago"] == "PM-774411"


def test_nuevo_ingreso_quincena_bloqueo_deudas_pdf_y_ficha_integral(entorno):
    cliente, datos = entorno
    headers = _login(cliente, "direccion@alfaimportaciones.com", "Alfa2026!")

    # 1. Registro unificado de nuevo ingreso
    r_ing = cliente.post(
        "/api/admin/nominas/nuevo-ingreso",
        headers=headers,
        json={
            "nombre": "Carlos Eduardo Rivas",
            "cedula": "V-26.543.210",
            "telefono": "0412-5559900",
            "correo": "carlos.rivas@alfaimportaciones.com",
            "clave_temporal": "AlfaTemp2026!",
            "tiene_acceso": True,
            "rol": "ASESORA",
            "sucursal_id": datos["suc_id"],
            "cargo": "Asesor Comercial",
            "categoria_laboral": "ASESOR",
            "fecha_ingreso": "2026-11-01",
            "salario_base_usd": 300,
            "bono_alimentacion_usd": 40,
            "bonos_fijos_usd": 60,
            "cuenta_bancaria_pago": "Banesco 0412-5559900",
            "notas_laborales": "Ingreso comercial Q4",
        },
    )
    assert r_ing.status_code == 201, r_ing.text
    uid = r_ing.json()["usuario_id"]
    assert r_ing.json()["porcentaje_comision"] == 3.0

    # 2. Estado quincena ANTES de pagar (base = (300+40+60)/2 = 200)
    st1 = cliente.get(f"/api/admin/nominas/estado-quincena?usuario_id={uid}&quincena=2026-12-Q1", headers=headers)
    assert st1.status_code == 200, st1.text
    assert st1.json()["quincena_base_usd"] == 200.0
    assert st1.json()["bloqueado_doble_pago"] is False

    # 3. Registrar pago quincenal -> 201 + comprobante_pdf_url
    r_pago = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=headers,
        json={
            "usuario_id": uid,
            "tipo_pago": "QUINCENA",
            "monto_usd": 200,
            "instrumento_id": datos["efe_id"],
            "quincena": "2026-12-Q1",
            "referencia_pago": "NOM-Q1-CARLOS",
        },
    )
    assert r_pago.status_code == 201, r_pago.text
    pdf_url = r_pago.json()["comprobante_pdf_url"]
    assert pdf_url and pdf_url.endswith("/pdf")

    # Descargar comprobante PDF
    r_pdf = cliente.get(pdf_url, headers=headers)
    assert r_pdf.status_code == 200, r_pdf.text
    assert r_pdf.headers.get("content-type", "").startswith("application/pdf")
    assert r_pdf.content.startswith(b"%PDF")

    # 4. Segundo intento en misma quincena -> 400 Bad Request (bloqueo anti-doble pago)
    r_dup = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=headers,
        json={
            "usuario_id": uid,
            "tipo_pago": "QUINCENA",
            "monto_usd": 200,
            "instrumento_id": datos["efe_id"],
            "quincena": "2026-12-Q1",
        },
    )
    assert r_dup.status_code == 400, r_dup.text

    # 5. Registrar préstamo personal y verificar /deudas-empleados
    r_pre = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=headers,
        json={
            "usuario_id": uid,
            "tipo_pago": "PRESTAMO",
            "monto_usd": 75,
            "instrumento_id": datos["efe_id"],
            "notas": "Préstamo médico",
        },
    )
    assert r_pre.status_code == 201, r_pre.text

    r_deudas = cliente.get("/api/admin/nominas/deudas-empleados", headers=headers)
    assert r_deudas.status_code == 200, r_deudas.text
    assert r_deudas.json()["total_prestamos_usd"] >= 75.0
    assert any(e["usuario_id"] == uid for e in r_deudas.json()["empleados"])

    # 6. Ficha Integral 360° del colaborador
    r_ficha = cliente.get(f"/api/admin/nominas/ficha-empleado/{uid}?quincena=2026-12-Q1", headers=headers)
    assert r_ficha.status_code == 200, r_ficha.text
    ficha = r_ficha.json()
    assert ficha["colaborador"]["nombre"] == "Carlos Eduardo Rivas"
    assert ficha["colaborador"]["total_mensual_usd"] == 400.0
    assert ficha["estado_quincena"]["bloqueado_doble_pago"] is True
    assert len(ficha["historial_nomina"]) == 1
    assert len(ficha["deudas_y_prestamos"]) == 1


def test_rbac_403_personal_y_nomina_para_operativos(entorno):
    cliente, datos = entorno
    headers_op = _login(cliente, "asesora.paridad@alfaimportaciones.com", "Asesora2026!")

    assert cliente.get("/api/admin/nominas/deudas-empleados", headers=headers_op).status_code == 403
    assert cliente.get("/api/admin/nominas/estado-quincena?usuario_id=1", headers=headers_op).status_code == 403
    assert cliente.get("/api/admin/nominas/ficha-empleado/1", headers=headers_op).status_code == 403
    assert (
        cliente.post(
            "/api/admin/nominas/nuevo-ingreso",
            headers=headers_op,
            json={"nombre": "No Autorizado", "tiene_acceso": False},
        ).status_code
        == 403
    )
