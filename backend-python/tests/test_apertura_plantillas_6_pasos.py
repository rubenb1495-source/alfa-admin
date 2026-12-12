from __future__ import annotations

import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, Usuario
from app.modelos_contabilidad import AsientoContable, AsientoDetalle
from app.seguridad import generar_hash_clave
from app.semilla_contabilidad import ejecutar_semilla_contabilidad


ARCHIVOS_OFICIALES = [
    "01_Saldos_Cajas_Bancos.xlsx",
    "02_Inventario_Equipos_Serial.xlsx",
    "03_Inventario_Componentes_Accesorios.xlsx",
    "04_CxC_y_Cashea_Pendiente.xlsx",
    "05_CxP_y_Prestamos_Iniciales.xlsx",
    "06_Personal_Nomina_Socios.xlsx",
]

TIPOS_OFICIALES = [
    "saldos_cajas_bancos",
    "inventario_equipos",
    "inventario_componentes",
    "cxc_cashea",
    "cxp_prestamos",
    "personal_nomina_socios",
]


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
    s1 = Sucursal(nombre="Local T38", direccion="C.C. Free Market")
    s2 = Sucursal(nombre="Local V30-V31", direccion="C.C. Free Market")
    s3 = Sucursal(nombre="Almacén Guaparo Norte", direccion="Guaparo Norte")
    bd.add_all([s1, s2, s3])
    bd.flush()

    admin = Usuario(
        nombre="Admin Apertura",
        usuario="admin_ap",
        correo="admin_ap@alfa.test",
        clave_hash=generar_hash_clave("Alfa1234!"),
        rol=RolUsuario.DIRECCION.value,
        sucursal_id=s1.id,
        tiene_acceso=True,
        activo=True,
    )
    bd.add(admin)
    ejecutar_semilla_contabilidad(bd)
    bd.commit()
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


def _login_admin(client: TestClient) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"usuario": "admin_ap", "clave": "Alfa1234!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_zip_y_plantillas_individuales_paridad_tekio(entorno):
    client, _ = entorno
    headers = _login_admin(client)

    r_zip = client.get("/api/apertura/plantillas-zip", headers=headers)
    assert r_zip.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf:
        nombres = zf.namelist()
        assert nombres == ARCHIVOS_OFICIALES

    for tipo in TIPOS_OFICIALES:
        r_ind = client.get(f"/api/apertura/plantillas/{tipo}", headers=headers)
        assert r_ind.status_code == 200, tipo
        wb = load_workbook(io.BytesIO(r_ind.content))
        assert wb.active.freeze_panes == "A3"


def test_flujo_completo_6_planillas_preview_y_confirmar(entorno):
    client, Sesion = entorno
    headers = _login_admin(client)

    for tipo in TIPOS_OFICIALES:
        r_tpl = client.get(f"/api/apertura/plantillas/{tipo}", headers=headers)
        assert r_tpl.status_code == 200
        contenido = r_tpl.content

        # Para saldos_cajas_bancos, simular carga de saldo > 0 en la primera fila (plantilla oficial viene en 0.00)
        if tipo == "saldos_cajas_bancos":
            wb = load_workbook(io.BytesIO(contenido))
            wb.active["E3"].value = 100.00
            buf = io.BytesIO()
            wb.save(buf)
            contenido = buf.getvalue()

        # Para inventario_componentes, vaciar SKU de la primera fila de datos (fila 3) y verificar SKU auto
        if tipo == "inventario_componentes":
            wb = load_workbook(io.BytesIO(contenido))
            wb.active["B3"].value = ""
            buf = io.BytesIO()
            wb.save(buf)
            contenido = buf.getvalue()

        r_prev = client.post(
            f"/api/apertura/importar/{tipo}/preview",
            headers=headers,
            files={"archivo": (f"{tipo}.xlsx", contenido, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert r_prev.status_code == 200, f"{tipo}: {r_prev.text}"
        prev = r_prev.json()
        assert prev["con_errores"] == 0, f"{tipo} errores: {prev}"
        assert prev["validas"] >= 1, f"{tipo} sin filas válidas"

        r_conf = client.post(
            f"/api/apertura/importar/{tipo}/confirmar",
            headers=headers,
            files={"archivo": (f"{tipo}.xlsx", contenido, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert r_conf.status_code == 201, f"{tipo}: {r_conf.text}"
        assert r_conf.json()["estado"] == "CONFIRMADO"

    # Verificar estado con los 6 pasos marcados como cargados
    r_est = client.get("/api/apertura/estado", headers=headers)
    assert r_est.status_code == 200
    pasos = r_est.json()["pasos"]
    assert len(pasos) == 6
    assert all(p["cargado"] for p in pasos), pasos

    # Verificar SKU automático creado y partida doble cuadrada
    bd = Sesion()
    articulos = bd.query(CatalogoArticulo).all()
    assert any(a.sku.startswith("RAM-") for a in articulos)
    asientos = bd.query(AsientoContable).all()
    assert len(asientos) >= 5
    for asiento in asientos:
        detalles = bd.query(AsientoDetalle).filter(AsientoDetalle.asiento_id == asiento.id).all()
        debe = sum(d.debe_usd for d in detalles)
        haber = sum(d.haber_usd for d in detalles)
        assert debe == haber and debe > 0
    bd.close()
