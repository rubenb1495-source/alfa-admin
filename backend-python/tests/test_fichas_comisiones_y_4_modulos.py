"""
Pruebas de Fichas de Empleados (Sueldo + Doble Escala Pasillo/Leads) y RBAC de los 4 Módulos:
1. Guardado y lectura de sueldo_base_usd, comision_pasillo_pct y comision_leads_pct en
   ASESORA, ENCARGADO_TIENDA y LIDER_VENTAS.
2. Cálculo dinámico de comisiones leyendo directamente los porcentajes configurados en la ficha
   (distinguiendo PASILLO vs. LEAD sin porcentajes quemados).
3. Acceso 200 OK para DIRECCION/ADMINISTRACION y 403 Forbidden para roles operativos en
   Fiscal, Laboral, Contable y Auditoría.
"""
from __future__ import annotations

from decimal import Decimal

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import EstadoSucursal, Sucursal, Usuario
from app.modelos_finanzas import Venta
from app.modelos_logistica import Tercero
from app.rutas.tasas import obtener_fecha_hoy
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
    assert suc is not None

    asesora_op = Usuario(
        nombre="Asesora RBAC Test",
        usuario="asesora_rbac4",
        correo="asesora.rbac4@alfaimportaciones.com",
        clave_hash=generar_hash_clave("Asesora2026!"),
        rol="ASESORA",
        sucursal_id=suc.id,
        activo=True,
        tiene_acceso=True,
    )
    cli = Tercero(nombre="Cliente Comision Test", tipo="CLIENTE")
    bd.add_all([asesora_op, cli])
    bd.commit()
    datos = {"suc_id": suc.id, "cli_id": cli.id, "Sesion": Sesion}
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


def test_fichas_doble_escala_y_calculo_dinamico_comisiones(entorno):
    cliente, datos = entorno
    hdr = _login(cliente, "direccion@alfaimportaciones.com", "Alfa2026!")

    # 1. Guardar y leer sueldo_base_usd, comision_pasillo_pct y comision_leads_pct en los 3 roles
    roles_prueba = [
        ("Asesora Custom", "ASESORA", 200.0, 2.5, 9.5, "as.custom@alfaimportaciones.com"),
        ("Encargado Custom", "ENCARGADO_TIENDA", 350.0, 6.0, 10.0, "enc.custom@alfaimportaciones.com"),
        ("Lider Custom", "LIDER_VENTAS", 400.0, 3.0, 8.5, "lid.custom@alfaimportaciones.com"),
    ]
    ids_creados: dict[str, int] = {}
    for nombre, rol, sueldo, pas, lead, correo in roles_prueba:
        r = cliente.post(
            "/api/admin/nominas/nuevo-ingreso",
            headers=hdr,
            json={
                "nombre": nombre,
                "rol": rol,
                "sucursal_id": datos["suc_id"],
                "correo": correo,
                "tiene_acceso": False,
                "sueldo_base_usd": sueldo,
                "comision_pasillo_pct": pas,
                "comision_leads_pct": lead,
            },
        )
        assert r.status_code == 201, r.text
        resp = r.json()
        assert resp["sueldo_base_usd"] == sueldo
        assert resp["comision_pasillo_pct"] == pas
        assert resp["comision_leads_pct"] == lead
        ids_creados[rol] = resp["usuario_id"]

        # Verificar lectura en Ficha Integral
        f = cliente.get(f"/api/admin/nominas/ficha-empleado/{resp['usuario_id']}", headers=hdr)
        assert f.status_code == 200, f.text
        col = f.json()["colaborador"]
        assert col["sueldo_base_usd"] == sueldo
        assert col["comision_pasillo_pct"] == pas
        assert col["comision_leads_pct"] == lead

    # 2. Crear 1 venta PASILLO ($1,000) y 1 venta LEAD ($1,000) para ASESORA (2.5% / 9.5%)
    asesora_id = ids_creados["ASESORA"]
    bd = datos["Sesion"]()
    try:
        hoy = obtener_fecha_hoy()
        bd.add_all([
            Venta(
                numero_venta="VTA-COM-PAS",
                sucursal_id=datos["suc_id"],
                fecha=hoy,
                cliente_id=datos["cli_id"],
                asesor_id=asesora_id,
                creado_por_id=asesora_id,
                origen_venta="PASILLO",
                total_promo_usd=Decimal("1000.00"),
                total_regular_usd=Decimal("1050.00"),
            ),
            Venta(
                numero_venta="VTA-COM-LED",
                sucursal_id=datos["suc_id"],
                fecha=hoy,
                cliente_id=datos["cli_id"],
                asesor_id=asesora_id,
                creado_por_id=asesora_id,
                origen_venta="LEAD",
                total_promo_usd=Decimal("1000.00"),
                total_regular_usd=Decimal("1050.00"),
            ),
        ])
        bd.commit()
    finally:
        bd.close()

    # Verificar motor de comisiones en /api/ventas/lider/comisiones (2.5% -> $25, 9.5% -> $95, total $120)
    r_com = cliente.get(f"/api/ventas/lider/comisiones?asesor_id={asesora_id}", headers=hdr)
    assert r_com.status_code == 200, r_com.text
    com_json = r_com.json()
    assert com_json["totales"]["comision_total_usd"] == 120.0
    por_orig = {d["origen_venta"]: d for d in com_json["detalle"]}
    assert por_orig["PASILLO"]["porcentaje_aplicado"] == 2.5
    assert por_orig["PASILLO"]["comision_usd"] == 25.0
    assert por_orig["LEAD"]["porcentaje_aplicado"] == 9.5
    assert por_orig["LEAD"]["comision_usd"] == 95.0


def test_rbac_4_modulos_admin_200_vs_operativo_403(entorno):
    cliente, _ = entorno
    hdr_admin = _login(cliente, "direccion@alfaimportaciones.com", "Alfa2026!")
    hdr_op = _login(cliente, "asesora.rbac4@alfaimportaciones.com", "Asesora2026!")

    rutas_modulos = [
        "/api/admin/fiscal/retenciones",     # Fiscal
        "/api/admin/nominas/personal-rapido",  # Laboral
        "/api/contabilidad/balance-general", # Contable
        "/api/activos-fijos",                # Contable (Activos Fijos)
        "/api/admin/auditoria",              # Auditoría
        "/api/admin/auditoria-operativa",    # Auditoría Operativa
    ]
    for ruta in rutas_modulos:
        assert cliente.get(ruta, headers=hdr_admin).status_code == 200, f"Admin fallo en {ruta}"
        assert cliente.get(ruta, headers=hdr_op).status_code == 403, f"Operativo no bloqueado en {ruta}"
