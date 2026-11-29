from __future__ import annotations

import io
from openpyxl import load_workbook
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import Sucursal
from app.modelos_admin import AuditLog
from app.modelos_finanzas import InstrumentoFinanciero, MonedaInstrumento, Venta, VentaCasheaFinanzas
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


def _preparar_base_pos(client: TestClient, Sesion):
    r_login = client.post(
        "/api/auth/login",
        json={"usuario": "Dirección General Alfa", "clave": "Alfa2026!"},
    )
    assert r_login.status_code == 200, r_login.text
    headers = {"Authorization": f"Bearer {r_login.json()['token']}"}
    hoy_str = obtener_fecha_hoy().isoformat()

    r_tasa = client.post(
        "/api/tasas/hoy/confirmar",
        headers=headers,
        json={"tasa_bcv": 52.50, "tasa_usdt": 54.00, "porcentaje_recargo": 20.0},
    )
    assert r_tasa.status_code == 200, r_tasa.text

    bd = Sesion()
    suc_id = bd.query(Sucursal).filter(Sucursal.nombre == "Local T38").first().id
    inst_efe = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.moneda == MonedaInstrumento.USD.value)
        .first()
        .id
    )
    inst_cashea = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.nombre.ilike("%cashea%"))
        .first()
        .id
    )
    bd.close()

    art = client.post(
        "/api/catalogo",
        headers=headers,
        json={
            "sku": "ACC-ORD-01",
            "descripcion": "Mouse Inalámbrico Test",
            "tipo": "COMPONENTE",
            "categoria": "Accesorio",
            "costo_referencia_usd": 10.0,
            "precio_promo_usd": 25.0,
        },
    ).json()

    client.post(
        "/api/logistica/ingresos",
        headers=headers,
        json={
            "tipo_ingreso": "COMPRA_NACIONAL",
            "proveedor_nombre": "Prov Test",
            "almacen_destino_id": suc_id,
            "fecha": hoy_str,
            "items": [
                {
                    "tipo_item": "COMPONENTE",
                    "sku": "ACC-ORD-01",
                    "descripcion": "Mouse Inalámbrico Test",
                    "cantidad": 10,
                    "costo_unitario_usd": 10.0,
                    "precio_promo_usd": 25.0,
                }
            ],
        },
    )

    cli = client.post(
        "/api/clientes",
        headers=headers,
        json={
            "nombre": "Cliente Orden Cashea",
            "tipo_persona": "NATURAL",
            "tipo_documento": "V",
            "documento": "20111222",
            "telefono": "04141112233",
        },
    ).json()

    return headers, suc_id, inst_efe, inst_cashea, art["id"], cli["id"]


def test_venta_cashea_sin_numero_orden_retorna_422(entorno):
    client, Sesion = entorno
    headers, suc_id, inst_efe, inst_cashea, art_id, cli_id = _preparar_base_pos(client, Sesion)

    # Promo $25.00 -> Regular $30.00 (20% recargo). Inicial $12.00 + Cashea $18.00
    resp_sin_campo = client.post(
        "/api/ventas",
        headers=headers,
        json={
            "sucursal_id": suc_id,
            "cliente_id": cli_id,
            "origen_venta": "PASILLO",
            "items": [{"articulo_id": art_id, "cantidad": 1}],
            "pagos": [
                {"instrumento_id": inst_efe, "monto_moneda_origen": 12.0, "referencia": "INI-1"},
                {"instrumento_id": inst_cashea, "monto_moneda_origen": 18.0, "referencia": "C-1"},
            ],
        },
    )
    assert resp_sin_campo.status_code == 422, resp_sin_campo.text
    assert resp_sin_campo.json()["detail"] == "Debes ingresar el N° de Orden de Cashea para registrar esta venta."

    # También debe rechazar espacios en blanco
    resp_vacio = client.post(
        "/api/ventas",
        headers=headers,
        json={
            "sucursal_id": suc_id,
            "cliente_id": cli_id,
            "origen_venta": "PASILLO",
            "numero_orden_cashea": "   ",
            "items": [{"articulo_id": art_id, "cantidad": 1}],
            "pagos": [
                {"instrumento_id": inst_efe, "monto_moneda_origen": 12.0, "referencia": "INI-2"},
                {"instrumento_id": inst_cashea, "monto_moneda_origen": 18.0, "referencia": "C-2"},
            ],
        },
    )
    assert resp_vacio.status_code == 422, resp_vacio.text


def test_venta_cashea_con_orden_busqueda_duplicado_edicion_excel_pdf_y_cuadre(entorno):
    client, Sesion = entorno
    headers, suc_id, inst_efe, inst_cashea, art_id, cli_id = _preparar_base_pos(client, Sesion)

    # 1. Crear venta Cashea con numero_orden_cashea en minúsculas/espacios -> normaliza a mayúsculas
    r_vta = client.post(
        "/api/ventas",
        headers=headers,
        json={
            "sucursal_id": suc_id,
            "cliente_id": cli_id,
            "origen_venta": "PASILLO",
            "numero_orden_cashea": "  csh-998877  ",
            "items": [{"articulo_id": art_id, "cantidad": 1}],
            "pagos": [
                {"instrumento_id": inst_efe, "monto_moneda_origen": 12.0, "referencia": "INI-OK"},
                {"instrumento_id": inst_cashea, "monto_moneda_origen": 18.0, "referencia": "CASHEA-OK"},
            ],
        },
    )
    assert r_vta.status_code == 201, r_vta.text
    vta = r_vta.json()
    assert vta["es_cashea"] is True
    assert vta["numero_orden_cashea"] == "CSH-998877"

    # 2. Rechazar duplicado en otra venta activa -> 409 Conflict
    r_dup = client.post(
        "/api/ventas",
        headers=headers,
        json={
            "sucursal_id": suc_id,
            "cliente_id": cli_id,
            "origen_venta": "PASILLO",
            "numero_orden_cashea": "csh-998877",
            "items": [{"articulo_id": art_id, "cantidad": 1}],
            "pagos": [
                {"instrumento_id": inst_efe, "monto_moneda_origen": 12.0, "referencia": "INI-DUP"},
                {"instrumento_id": inst_cashea, "monto_moneda_origen": 18.0, "referencia": "CASHEA-DUP"},
            ],
        },
    )
    assert r_dup.status_code == 409, r_dup.text

    # 3. Buscar en Finanzas -> Conciliación Cashea por q y por orden_cashea
    r_q = client.get("/api/finanzas/cashea?q=CSH-998877", headers=headers)
    assert r_q.status_code == 200, r_q.text
    items_q = r_q.json()["items"]
    assert len(items_q) == 1
    assert items_q[0]["numero_orden_cashea"] == "CSH-998877"
    reg_id = items_q[0]["id"]

    r_ord = client.get("/api/finanzas/cashea?orden_cashea=998877", headers=headers)
    assert r_ord.status_code == 200
    assert len(r_ord.json()["items"]) == 1

    # 4. Verificar exportación Excel incluye columna N° Orden Cashea
    r_xlsx = client.get("/api/finanzas/cashea/excel?q=CSH-998877", headers=headers)
    assert r_xlsx.status_code == 200
    wb = load_workbook(io.BytesIO(r_xlsx.content))
    ws = wb.active
    headers_xlsx = [cell.value for cell in ws[1]]
    assert "N° Orden Cashea" in headers_xlsx
    col_idx = headers_xlsx.index("N° Orden Cashea") + 1
    assert ws.cell(row=2, column=col_idx).value == "CSH-998877"

    # 5. Verificar Nota de Entrega PDF se genera correctamente
    r_pdf = client.get(f"/api/ventas/{vta['id']}/nota-pdf", headers=headers)
    assert r_pdf.status_code == 200
    assert r_pdf.content.startswith(b"%PDF")

    # 6. ADMIN corrige error tipográfico en el N° Orden Cashea -> sincroniza Venta + AuditLog
    r_edit = client.patch(
        f"/api/finanzas/cashea/{reg_id}/orden",
        headers=headers,
        json={"numero_orden_cashea": " csh-998878 "},
    )
    assert r_edit.status_code == 200, r_edit.text
    assert r_edit.json()["numero_orden_cashea"] == "CSH-998878"

    bd = Sesion()
    vta_db = bd.query(Venta).filter(Venta.id == vta["id"]).first()
    reg_db = bd.query(VentaCasheaFinanzas).filter(VentaCasheaFinanzas.id == reg_id).first()
    audit = bd.query(AuditLog).filter(AuditLog.modulo == "CASHEA", AuditLog.accion == "EDITAR_ORDEN").first()
    assert vta_db.numero_orden_cashea == "CSH-998878"
    assert reg_db.numero_orden_cashea == "CSH-998878"
    assert audit is not None
    assert "CSH-998877" in audit.datos_anteriores_json
    assert "CSH-998878" in audit.datos_nuevos_json
    bd.close()

    # 7. Conciliar / cobrar la orden y verificar Balance General cuadrado ($0.00)
    r_cobro = client.post(
        f"/api/finanzas/cashea/{reg_id}/registrar-cobro",
        headers=headers,
        json={
            "instrumento_destino_id": inst_efe,
            "referencia": "DEP-CASHEA-998878",
        },
    )
    assert r_cobro.status_code == 200, r_cobro.text
    assert r_cobro.json()["estado"] == "COBRADO"

    r_bal = client.get("/api/contabilidad/balance-general", headers=headers)
    assert r_bal.status_code == 200, r_bal.text
    bal = r_bal.json()
    assert bal["ecuacion_cuadrada"] is True
    assert abs(bal["diferencia_cuadre_usd"]) < 0.01


def test_venta_sin_cashea_no_exige_numero_orden(entorno):
    client, Sesion = entorno
    headers, suc_id, inst_efe, _inst_cashea, art_id, cli_id = _preparar_base_pos(client, Sesion)

    r_vta = client.post(
        "/api/ventas",
        headers=headers,
        json={
            "sucursal_id": suc_id,
            "cliente_id": cli_id,
            "origen_venta": "PASILLO",
            "items": [{"articulo_id": art_id, "cantidad": 1}],
            "pagos": [
                {"instrumento_id": inst_efe, "monto_moneda_origen": 25.0, "referencia": "EFE-1"},
            ],
        },
    )
    assert r_vta.status_code == 201, r_vta.text
    data = r_vta.json()
    assert data["es_cashea"] is False
    assert data["numero_orden_cashea"] is None
