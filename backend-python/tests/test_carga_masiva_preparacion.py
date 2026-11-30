from __future__ import annotations

import io
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import Sucursal
from app.modelos_logistica import Equipo, EstadoEquipo
from app.modelos_taller import EstadoRequisicionRepuesto, RequisicionRepuesto
from app.rutas.logistica import calcular_stock_componente
from app.rutas.preparacion_masiva import COLUMNAS_PREPARACION_28
from app.rutas.tasas import obtener_fecha_hoy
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

    def _override_bd():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[obtener_bd] = _override_bd
    client = TestClient(app)
    yield client, Sesion
    app.dependency_overrides.clear()


def _login_admin(client: TestClient) -> dict[str, str]:
    r = client.post(
        "/api/auth/login",
        json={"usuario": "Dirección General Alfa", "clave": "Alfa2026!"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_carga_masiva_preparacion_limpieza_stock_requisiciones_alerta_y_balance(entorno):
    client, Sesion = entorno
    headers = _login_admin(client)
    hoy_str = obtener_fecha_hoy().isoformat()

    bd = Sesion()
    almacen = bd.query(Sucursal).filter(Sucursal.nombre == "Almacén Guaparo Norte").first()
    almacen_id = almacen.id
    almacen_nombre = almacen.nombre
    bd.close()

    # 1. Crear catálogo: 1 laptop + 1 SSD componente ($25 costo)
    art_lap = client.post(
        "/api/catalogo",
        headers=headers,
        json={
            "sku": "DELL-5420-PREP",
            "descripcion": "Dell Latitude 5420",
            "tipo": "EQUIPO",
            "categoria": "Laptop",
            "costo_referencia_usd": 200.0,
            "precio_promo_usd": 320.0,
        },
    ).json()

    art_ssd = client.post(
        "/api/catalogo",
        headers=headers,
        json={
            "sku": "SSD-256GB-NVME",
            "descripcion": "Disco SSD 256GB NVMe",
            "tipo": "COMPONENTE",
            "categoria": "SSD",
            "costo_referencia_usd": 25.0,
            "precio_promo_usd": 45.0,
        },
    ).json()

    # 2. Ingresar 2 equipos en PENDIENTE_REVISION y 5 discos SSD en Almacén Guaparo Norte
    r_ing = client.post(
        "/api/logistica/ingresos",
        headers=headers,
        json={
            "tipo_ingreso": "COMPRA_NACIONAL",
            "proveedor_nombre": "Proveedor Taller",
            "almacen_destino_id": almacen_id,
            "items": [
                {
                    "sku": "DELL-5420-PREP",
                    "serial": "SN-PREP-OK-01",
                    "cantidad": 1,
                    "costo_unitario_usd": 200.0,
                    "precio_venta_usd": 320.0,
                    "estado_inicial": "PENDIENTE_REVISION",
                },
                {
                    "sku": "DELL-5420-PREP",
                    "serial": "SN-PREP-INC-02",
                    "cantidad": 1,
                    "costo_unitario_usd": 190.0,
                    "precio_venta_usd": 310.0,
                    "estado_inicial": "PENDIENTE_REVISION",
                },
                {
                    "sku": "SSD-256GB-NVME",
                    "cantidad": 5,
                    "costo_unitario_usd": 25.0,
                    "precio_venta_usd": 45.0,
                },
            ],
        },
    )
    assert r_ing.status_code == 201, r_ing.text

    # 3. Construir CSV con delimitador ';', mojibake 'MÃ³dulo(s)' y USB 'Generic Flash Disk'
    header_line = ";".join(COLUMNAS_PREPARACION_28)
    fila_ok = ";".join(
        [
            hoy_str,
            "Carlos Técnico",
            "Dell",
            "Latitude 5420",
            "SN-PREP-OK-01",
            "Windows 11 Pro",
            "OEM Digital",
            "Intel Core i5-1145G7",
            "Intel Iris Xe",
            "16GB DDR4 (2 MÃ³dulo(s))",
            "NVMe KIOXIA 256GB | Generic Flash Disk USB Device (32GB)",
            "92%",
            "AA:BB:CC:11:22:33",
            "", "", "SSD-256GB-NVME", almacen_nombre, "", "", "", "", "", "", "", "",
            "", "", "Alistamiento completo OK",
        ]
    )
    fila_inc = ";".join(
        [
            hoy_str,
            "Carlos Técnico",
            "Dell",
            "Latitude 3190",
            "SN-PREP-INC-02",
            "Windows 11 Pro",
            "OEM",
            "Intel Pentium N5030",
            "Intel UHD",
            "8GB DDR4 (1 MÃ³dulo(s))",
            "SSD 128GB | SanDisk Cruzer USB Device",
            "25%",
            "AA:BB:CC:44:55:66",
            "", "", "", "", "", "", "", "", "", "", "", "",
            "Batería, Teclado", "ALTA", "Batería degradada y teclas fallando",
        ]
    )
    csv_bytes = f"\ufeff{header_line}\n{fila_ok}\n{fila_inc}\n".encode("utf-8")

    # 4. Preview -> valida limpieza de mojibake, filtro USB, stock y clasificación LISTO vs POR_INCIDENCIA
    r_prev = client.post(
        "/api/preparacion/carga-masiva/preview",
        headers=headers,
        files={"archivo": ("Inventario_Laptops formato.csv", csv_bytes, "text/csv")},
    )
    assert r_prev.status_code == 200, r_prev.text
    prev = r_prev.json()
    assert prev["resumen"]["total_filas"] == 2
    assert prev["resumen"]["con_error"] == 0
    assert prev["resumen"]["pasan_a_listo"] == 1
    assert prev["resumen"]["pasan_a_incidencia"] == 1
    assert prev["resumen"]["total_componentes_a_descontar"] == 1
    assert prev["resumen"]["total_requisiciones_a_crear"] == 2

    f1 = prev["filas"][0]
    assert f1["ficha_tecnica"]["ram_detectada"] == "16GB DDR4 (2 Módulo(s))"
    assert f1["ficha_tecnica"]["disco_detectado"] == "NVMe KIOXIA 256GB"
    assert "Generic Flash Disk" not in f1["ficha_tecnica"]["disco_detectado"]

    # 5. Confirmar carga masiva atómica
    r_conf = client.post(
        "/api/preparacion/carga-masiva/confirmar",
        headers=headers,
        files={"archivo": ("Inventario_Laptops formato.csv", csv_bytes, "text/csv")},
    )
    assert r_conf.status_code == 201, r_conf.text
    conf = r_conf.json()
    assert conf["equipos_actualizados"] == 2
    assert conf["componentes_descontados"] == 1
    assert len(conf["requisiciones_creadas"]) == 2

    # Verificar BD: estados, ficha técnica, stock descontado (5 -> 4), costo sumado (+$25) y requisiciones
    bd = Sesion()
    eq1 = bd.query(Equipo).filter(Equipo.serial == "SN-PREP-OK-01").first()
    eq2 = bd.query(Equipo).filter(Equipo.serial == "SN-PREP-INC-02").first()
    assert eq1.estado == EstadoEquipo.LISTO.value
    assert eq1.ram_detectada == "16GB DDR4 (2 Módulo(s))"
    assert eq1.disco_detectado == "NVMe KIOXIA 256GB"
    assert float(eq1.costo_taller_usd) == 25.0
    assert float(eq1.costo_componentes_usd) == 25.0
    assert eq2.estado == EstadoEquipo.POR_INCIDENCIA.value
    assert eq2.observaciones_tecnico == "Batería degradada y teclas fallando"

    stock_restante = calcular_stock_componente(bd, art_ssd["id"], almacen_id)
    assert stock_restante == 4

    reqs_db = bd.query(RequisicionRepuesto).filter(RequisicionRepuesto.serial_equipo == "SN-PREP-INC-02").all()
    assert len(reqs_db) == 2
    assert {r.repuesto_solicitado for r in reqs_db} == {"Batería", "Teclado"}
    assert all(r.prioridad == "ALTA" and r.estado == EstadoRequisicionRepuesto.PENDIENTE.value for r in reqs_db)
    req_bat_id = next(r.id for r in reqs_db if r.repuesto_solicitado == "Batería")
    bd.close()

    # 6. Balance General cuadrado en $0.00
    r_bal = client.get("/api/contabilidad/balance-general", headers=headers)
    assert r_bal.status_code == 200, r_bal.text
    bal = r_bal.json()
    assert bal["ecuacion_cuadrada"] is True
    assert abs(bal["diferencia_cuadre_usd"]) < 0.01

    # 7. Consultar Requisiciones + Vista Agrupada
    r_reqs = client.get("/api/compras/requisiciones-repuestos", headers=headers)
    assert r_reqs.status_code == 200, r_reqs.text
    reqs_data = r_reqs.json()
    assert reqs_data["resumen"]["pendientes"] == 2
    assert len(reqs_data["agrupado_por_repuesto"]) == 2

    # 8. Avanzar requisición a RECIBIDO -> dispara alerta en Centro de Alertas con Serial
    r_patch = client.patch(
        f"/api/compras/requisiciones-repuestos/{req_bat_id}/estado",
        headers=headers,
        json={"estado": "RECIBIDO"},
    )
    assert r_patch.status_code == 200, r_patch.text
    assert r_patch.json()["estado"] == "RECIBIDO"

    r_al = client.get("/api/alertas/resumen", headers=headers)
    assert r_al.status_code == 200, r_al.text
    al_rep = r_al.json()["repuestos_recibidos"]
    assert len(al_rep) == 1
    assert al_rep[0]["serial_equipo"] == "SN-PREP-INC-02"
    assert "SN-PREP-INC-02" in al_rep[0]["mensaje"]

    r_al_tec = client.get("/api/alertas/repuestos-recibidos", headers=headers)
    assert r_al_tec.status_code == 200
    assert len(r_al_tec.json()) == 1


def test_descargar_plantilla_preparacion_28_columnas(entorno):
    client, _Sesion = entorno
    headers = _login_admin(client)

    r_xlsx = client.get("/api/preparacion/carga-masiva/plantilla?formato=xlsx", headers=headers)
    assert r_xlsx.status_code == 200
    wb = load_workbook(io.BytesIO(r_xlsx.content))
    cols = [c.value for c in wb.active[1]]
    assert len(cols) == 28
    assert cols == COLUMNAS_PREPARACION_28

    r_csv = client.get("/api/preparacion/carga-masiva/plantilla?formato=csv", headers=headers)
    assert r_csv.status_code == 200
    primera = r_csv.content.decode("utf-8-sig").splitlines()[0]
    assert len(primera.split(";")) == 28
