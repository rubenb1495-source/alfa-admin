from __future__ import annotations

import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import CatalogoArticulo, Sucursal
from app.semilla import ejecutar_semilla
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.semilla_finanzas import ejecutar_semilla_finanzas
from app.utils.sku import construir_sku_base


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


def test_construir_sku_base_normalizacion_limpia():
    assert construir_sku_base("Batería Dell 3190 Original") == "BAT-DELL-3190-ORIGINAL"
    assert construir_sku_base("Batería Dell 3190 Original", "BAT") == "BAT-DELL-3190-ORIGINAL"
    assert construir_sku_base("Memoria RAM DDR4 8GB Kingston", "RAM") == "RAM-DDR4-8GB-KINGSTON"
    assert construir_sku_base("Cargador Lenovo 65W Tipo C", "CARG") == "CARG-LENOVO-65W-TIPO-C"
    # Conectores y símbolos especiales + límite de 30 caracteres sin guion final
    largo = construir_sku_base("Cable HDMI de 2m para Monitor y TV (Ultra HD 4K!)", "ACC")
    assert len(largo) <= 30
    assert not largo.endswith("-")
    assert largo.startswith("ACC-CABLE-HDMI-2M-MONITOR")


def test_catalogo_sku_automatico_duplicados_y_manual(entorno):
    client, _Sesion = entorno
    headers = _login_admin(client)

    # 1. Vista previa en tiempo real
    r_prev = client.get(
        "/api/inventario/componentes/sugerir-sku",
        params={"descripcion": "Batería Dell 3190 Original", "categoria": "BAT"},
        headers=headers,
    )
    assert r_prev.status_code == 200, r_prev.text
    assert r_prev.json()["sku_sugerido"] == "BAT-DELL-3190-ORIGINAL"

    # 2. Crear primer componente dejando sku vacío -> BAT-DELL-3190-ORIGINAL
    r1 = client.post(
        "/api/catalogo",
        headers=headers,
        json={
            "sku": "",
            "descripcion": "Batería Dell 3190 Original",
            "tipo": "COMPONENTE",
            "categoria": "BAT",
            "precio_promo_usd": 35.0,
            "costo_referencia_usd": 18.0,
        },
    )
    assert r1.status_code == 201, r1.text
    assert r1.json()["sku"] == "BAT-DELL-3190-ORIGINAL"

    # 3. Crear segundo componente con descripción equivalente y sku=None -> BAT-DELL-3190-ORIGINAL-02
    r2 = client.post(
        "/api/catalogo",
        headers=headers,
        json={
            "sku": None,
            "descripcion": "Bateria Dell 3190 Original",
            "tipo": "COMPONENTE",
            "categoria": "Baterías",
            "precio_promo_usd": 36.0,
            "costo_referencia_usd": 19.0,
        },
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["sku"] == "BAT-DELL-3190-ORIGINAL-02"

    # 4. Respeto de SKU manual y validación de duplicado manual (409)
    r3 = client.post(
        "/api/catalogo",
        headers=headers,
        json={
            "sku": "mi-codigo-manual-99",
            "descripcion": "Teclado HP 840 G5",
            "tipo": "COMPONENTE",
            "categoria": "TEC",
            "precio_promo_usd": 28.0,
        },
    )
    assert r3.status_code == 201, r3.text
    assert r3.json()["sku"] == "MI-CODIGO-MANUAL-99"

    r_dup = client.post(
        "/api/catalogo",
        headers=headers,
        json={
            "sku": "MI-CODIGO-MANUAL-99",
            "descripcion": "Otro Teclado",
            "tipo": "COMPONENTE",
            "categoria": "TEC",
            "precio_promo_usd": 28.0,
        },
    )
    assert r_dup.status_code == 409


def test_ingreso_manual_y_carga_masiva_xlsx_con_sku_vacio(entorno):
    client, Sesion = entorno
    headers = _login_admin(client)

    bd = Sesion()
    almacen_id = bd.query(Sucursal).filter(Sucursal.nombre == "Almacén Guaparo Norte").first().id
    bd.close()

    # 1. Ingreso uno a uno sin SKU (con descripción)
    r_ing = client.post(
        "/api/logistica/ingresos",
        headers=headers,
        json={
            "tipo_ingreso": "COMPRA_NACIONAL",
            "proveedor_nombre": "Proveedor Repuestos",
            "almacen_destino_id": almacen_id,
            "items": [
                {
                    "sku": "",
                    "descripcion": "Cargador Lenovo 65W Tipo C",
                    "categoria": "CARG",
                    "cantidad": 5,
                    "costo_unitario_usd": 12.0,
                    "precio_venta_usd": 25.0,
                }
            ],
        },
    )
    assert r_ing.status_code == 201, r_ing.text

    bd = Sesion()
    art_carg = bd.query(CatalogoArticulo).filter(CatalogoArticulo.sku == "CARG-LENOVO-65W-TIPO-C").first()
    assert art_carg is not None
    bd.close()

    # 2. Carga masiva .xlsx dejando la columna sku vacía (incluyendo descripción repetida)
    wb = Workbook()
    ws = wb.active
    ws.append(["sku", "descripcion", "categoria", "serial", "cantidad", "costo_unitario_usd", "precio_venta_usd", "estado_inicial", "nota"])
    ws.append(["", "Memoria RAM DDR4 8GB Kingston", "RAM", "", 8, 14.0, 28.0, "DISPONIBLE", "Lote 1"])
    ws.append(["", "Memoria RAM DDR4 8GB Kingston", "RAM", "", 4, 15.0, 29.0, "DISPONIBLE", "Lote 2"])
    ws.append(["SSD-MANUAL-512", "Disco SSD 512GB NVMe", "SSD", "", 3, 30.0, 55.0, "DISPONIBLE", "Manual"])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    r_val = client.post(
        "/api/logistica/importar/COMPRA_NACIONAL/preview",
        headers=headers,
        data={"almacen_destino_id": str(almacen_id)},
        files={"archivo": ("componentes_sin_sku.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_val.status_code == 200, r_val.text
    val = r_val.json()
    assert val["validas_count"] == 3, val
    assert val["errores_count"] == 0, val
    skus_val = [f["sku"] for f in val["filas_validas"]]
    assert skus_val == ["RAM-DDR4-8GB-KINGSTON", "RAM-DDR4-8GB-KINGSTON-02", "SSD-MANUAL-512"]

    r_conf = client.post(
        "/api/logistica/importar/COMPRA_NACIONAL/confirmar",
        headers=headers,
        data={
            "almacen_destino_id": str(almacen_id),
            "proveedor_nombre": "Proveedor Masivo",
        },
        files={"archivo": ("componentes_sin_sku.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_conf.status_code == 201, r_conf.text
    assert r_conf.json()["filas_procesadas"] == 3

    bd = Sesion()
    for sku_esp in ["RAM-DDR4-8GB-KINGSTON", "RAM-DDR4-8GB-KINGSTON-02", "SSD-MANUAL-512"]:
        assert bd.query(CatalogoArticulo).filter(CatalogoArticulo.sku == sku_esp).first() is not None
    bd.close()


def test_plantillas_excel_incluyen_instruccion_sku_opcional(entorno):
    client, _Sesion = entorno
    headers = _login_admin(client)

    # Plantilla de compra nacional
    r_tpl = client.get("/api/logistica/plantilla/COMPRA_NACIONAL", headers=headers)
    assert r_tpl.status_code == 200
    wb = load_workbook(io.BytesIO(r_tpl.content))
    texto_inst = " ".join(str(row[0] or "") for row in wb["Instrucciones"].iter_rows(values_only=True)).lower()
    assert "opcional" in texto_inst and "automáticamente" in texto_inst

    # Plantilla ZIP de apertura oficial (03_Inventario_Componentes_Accesorios.xlsx)
    r_zip = client.get("/api/apertura/plantillas-zip", headers=headers)
    assert r_zip.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf:
        wb_comp = load_workbook(io.BytesIO(zf.read("03_Inventario_Componentes_Accesorios.xlsx")))
        ws_comp = wb_comp.active
        texto_comp = " ".join(str(cell.value or "") for cell in ws_comp[2]).lower()
        assert "opcional" in texto_comp and "automáticamente" in texto_comp
