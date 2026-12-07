"""
Pruebas integrales del Panel del Líder de Ventas (LIDER_VENTAS):
1. RBAC completo: acceso a ventas globales (sin costos), garantías (pendientes/entregadas),
   servicios técnicos (pendientes/entregados) y comisiones filtradas por origen_venta (LEAD vs PASILLO);
   mantiene 403 Forbidden en costos/tesorería/administración.
2. Cierre Diario Comercial en JSON, PDF (application/pdf) y Excel (.xlsx).
3. Ranking de Equipos y Productos Más Vendidos + Excel.
4. Registro de Demanda Insatisfecha (demanda_sin_stock) en 3 medios (WHATSAPP, PASILLO_TIENDA, INSTAGRAM),
   reporte agrupado exacto por producto y desglose por medio + Excel y PDF.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from io import BytesIO

from fastapi.testclient import TestClient
from openpyxl import load_workbook
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import EstadoSucursal, Sucursal, Usuario
from app.modelos_finanzas import EstadoVenta, Venta, VentaDetalle
from app.modelos_logistica import Equipo, EstadoEquipo, Tercero
from app.modelos_taller import CasoPostventa, EstadoCasoPostventa, TipoCasoPostventa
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

    lider = Usuario(
        nombre="Líder Comercial Test",
        usuario="lider_test",
        correo="lider.test@alfaimportaciones.com",
        clave_hash=generar_hash_clave("Lider2026!"),
        rol="LIDER_VENTAS",
        sucursal_id=suc.id,
        activo=True,
        tiene_acceso=True,
    )
    asesora = Usuario(
        nombre="Asesora Comercial Test",
        usuario="asesora_test",
        correo="asesora.lider@alfaimportaciones.com",
        clave_hash=generar_hash_clave("Asesora2026!"),
        rol="ASESORA",
        sucursal_id=suc.id,
        activo=True,
        tiene_acceso=True,
        meta_mensual_usd=Decimal("2600.00"),
    )
    cliente_ter = Tercero(nombre="Cliente Prueba SA", tipo="CLIENTE", telefono="0414-0001122")
    bd.add_all([lider, asesora, cliente_ter])
    bd.flush()

    eq1 = Equipo(
        serial="SN-LD-01",
        modelo="Lenovo ThinkPad T14",
        configuracion="i5 16GB 512GB",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.VENDIDO.value,
        costo_compra_usd=Decimal("220.00"),
        precio_promo_usd=Decimal("400.00"),
    )
    eq2 = Equipo(
        serial="SN-LD-02",
        modelo="Lenovo ThinkPad T14",
        configuracion="i5 16GB 512GB",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.VENDIDO.value,
        costo_compra_usd=Decimal("220.00"),
        precio_promo_usd=Decimal("400.00"),
    )
    eq3 = Equipo(
        serial="SN-LD-03",
        modelo="Dell Latitude 5420",
        configuracion="i5 8GB 256GB",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.VENDIDO.value,
        costo_compra_usd=Decimal("200.00"),
        precio_promo_usd=Decimal("350.00"),
    )
    bd.add_all([eq1, eq2, eq3])
    bd.flush()

    hoy = obtener_fecha_hoy()
    v1 = Venta(
        numero_venta="VTA-LD-001",
        sucursal_id=suc.id,
        fecha=hoy,
        cliente_id=cliente_ter.id,
        asesor_id=asesora.id,
        creado_por_id=asesora.id,
        origen_venta="LEAD",
        total_promo_usd=Decimal("800.00"),
        total_regular_usd=Decimal("880.00"),
    )
    v2 = Venta(
        numero_venta="VTA-LD-002",
        sucursal_id=suc.id,
        fecha=hoy,
        cliente_id=cliente_ter.id,
        asesor_id=asesora.id,
        creado_por_id=asesora.id,
        origen_venta="PASILLO",
        total_promo_usd=Decimal("350.00"),
        total_regular_usd=Decimal("390.00"),
    )
    bd.add_all([v1, v2])
    bd.flush()

    bd.add_all([
        VentaDetalle(venta_id=v1.id, equipo_id=eq1.id, cantidad=1, precio_promo_usd=Decimal("400.00")),
        VentaDetalle(venta_id=v1.id, equipo_id=eq2.id, cantidad=1, precio_promo_usd=Decimal("400.00")),
        VentaDetalle(venta_id=v2.id, equipo_id=eq3.id, cantidad=1, precio_promo_usd=Decimal("350.00")),
    ])

    # Casos de Garantía y Servicio Técnico (pendientes y entregados)
    bd.add_all([
        CasoPostventa(
            numero_caso="GT-9001",
            tipo=TipoCasoPostventa.GARANTIA.value,
            sucursal_id=suc.id,
            cliente_id=cliente_ter.id,
            serial_o_codigo="SN-GT-1",
            descripcion_equipo="Lenovo T14",
            falla_reportada="No enciende",
            estado=EstadoCasoPostventa.EN_DIAGNOSTICO.value,
        ),
        CasoPostventa(
            numero_caso="GT-9002",
            tipo=TipoCasoPostventa.GARANTIA.value,
            sucursal_id=suc.id,
            cliente_id=cliente_ter.id,
            serial_o_codigo="SN-GT-2",
            descripcion_equipo="Dell 5420",
            falla_reportada="Teclado",
            estado=EstadoCasoPostventa.ENTREGADO.value,
        ),
        CasoPostventa(
            numero_caso="ST-9001",
            tipo=TipoCasoPostventa.SERVICIO.value,
            sucursal_id=suc.id,
            cliente_id=cliente_ter.id,
            serial_o_codigo="SN-ST-1",
            descripcion_equipo="HP ProBook",
            falla_reportada="Mantenimiento",
            estado=EstadoCasoPostventa.EN_DIAGNOSTICO.value,
        ),
        CasoPostventa(
            numero_caso="ST-9002",
            tipo=TipoCasoPostventa.SERVICIO.value,
            sucursal_id=suc.id,
            cliente_id=cliente_ter.id,
            serial_o_codigo="SN-ST-2",
            descripcion_equipo="MacBook Air",
            falla_reportada="Cambio pasta",
            estado=EstadoCasoPostventa.ENTREGADO.value,
        ),
    ])
    bd.commit()
    datos = {"suc_id": suc.id, "hoy": hoy.isoformat()}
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


def test_rbac_lider_ventas_visibilidad_y_restricciones(entorno):
    cliente, datos = entorno
    hdr = _login(cliente, "lider.test@alfaimportaciones.com", "Lider2026!")

    # 1. Ventas globales visibles SIN costos
    r_v = cliente.get("/api/ventas", headers=hdr)
    assert r_v.status_code == 200, r_v.text
    assert len(r_v.json()) >= 2
    assert r_v.json()[0].get("costo_total_usd") is None

    # 2. Garantías filtradas pendientes vs entregadas
    gt_p = cliente.get("/api/taller/casos?tipo=GARANTIA&grupo_estado=PENDIENTES", headers=hdr)
    gt_e = cliente.get("/api/taller/casos?tipo=GARANTIA&grupo_estado=ENTREGADAS", headers=hdr)
    assert gt_p.status_code == 200 and len(gt_p.json()) == 1
    assert gt_e.status_code == 200 and len(gt_e.json()) == 1

    # 3. Servicios técnicos filtrados pendientes vs entregados
    st_p = cliente.get("/api/taller/casos?tipo=SERVICIO&grupo_estado=PENDIENTES", headers=hdr)
    st_e = cliente.get("/api/taller/casos?tipo=SERVICIO&grupo_estado=ENTREGADAS", headers=hdr)
    assert st_p.status_code == 200 and len(st_p.json()) == 1
    assert st_e.status_code == 200 and len(st_e.json()) == 1

    # 4. Comisiones filtradas por origen_venta (LEAD vs PASILLO)
    com_lead = cliente.get("/api/ventas/lider/comisiones?origen_venta=LEAD", headers=hdr)
    assert com_lead.status_code == 200, com_lead.text
    assert com_lead.json()["totales"]["cantidad_ventas"] == 1
    assert com_lead.json()["totales"]["monto_total_usd"] == 800.0
    assert com_lead.json()["totales"]["comision_total_usd"] == 64.0  # 8% Lead

    com_pas = cliente.get("/api/ventas/lider/comisiones?origen_venta=PASILLO", headers=hdr)
    assert com_pas.status_code == 200, com_pas.text
    assert com_pas.json()["totales"]["cantidad_ventas"] == 1
    assert com_pas.json()["totales"]["monto_total_usd"] == 350.0
    assert com_pas.json()["totales"]["comision_total_usd"] == 7.0  # 2% Pasillo asesora

    # 5. Restricciones de seguridad intactas (403 Forbidden en costos/tesorería/admin)
    assert cliente.get("/api/tesoreria/movimientos", headers=hdr).status_code == 403
    assert cliente.get("/api/admin/gastos", headers=hdr).status_code == 403
    assert cliente.get("/api/activos-fijos", headers=hdr).status_code == 403


def test_cierre_diario_comercial_json_pdf_excel_y_ranking(entorno):
    cliente, datos = entorno
    hdr = _login(cliente, "lider.test@alfaimportaciones.com", "Lider2026!")

    # Cierre diario JSON
    r_json = cliente.get(f"/api/ventas/lider/cierre-diario?fecha={datos['hoy']}", headers=hdr)
    assert r_json.status_code == 200, r_json.text
    cierre = r_json.json()
    assert cierre["totales"]["cantidad_ventas"] == 2
    assert cierre["totales"]["unidades_vendidas"] == 3
    assert cierre["totales"]["monto_total_usd"] == 1150.0
    assert "CIERRE DIARIO COMERCIAL" in cierre["texto_whatsapp"]

    # Cierre diario PDF
    r_pdf = cliente.get(f"/api/ventas/lider/cierre-diario/pdf?fecha={datos['hoy']}", headers=hdr)
    assert r_pdf.status_code == 200, r_pdf.text
    assert r_pdf.headers.get("content-type", "").startswith("application/pdf")
    assert r_pdf.content.startswith(b"%PDF")

    # Cierre diario Excel
    r_xls = cliente.get(f"/api/ventas/lider/cierre-diario/excel?fecha={datos['hoy']}", headers=hdr)
    assert r_xls.status_code == 200, r_xls.text
    assert "spreadsheetml" in r_xls.headers.get("content-type", "")
    wb = load_workbook(BytesIO(r_xls.content))
    assert "Resumen_por_Asesor" in wb.sheetnames
    assert "Detalle_Ventas_Equipos" in wb.sheetnames

    # Ranking de Más Vendidos
    r_rk = cliente.get("/api/ventas/lider/mas-vendidos", headers=hdr)
    assert r_rk.status_code == 200, r_rk.text
    rk = r_rk.json()
    assert rk["total_unidades"] == 3
    assert rk["items"][0]["ranking"] == 1
    assert "Lenovo ThinkPad T14" in rk["items"][0]["producto"]
    assert rk["items"][0]["unidades_vendidas"] == 2
    assert rk["items"][0]["alerta_stock"] == "AGOTADO"

    r_rk_xls = cliente.get("/api/ventas/lider/mas-vendidos/excel", headers=hdr)
    assert r_rk_xls.status_code == 200, r_rk_xls.text
    assert "spreadsheetml" in r_rk_xls.headers.get("content-type", "")


def test_demanda_sin_stock_agrupado_medios_excel_y_pdf(entorno):
    cliente, _ = entorno
    hdr_asesora = _login(cliente, "asesora.lider@alfaimportaciones.com", "Asesora2026!")
    hdr_lider = _login(cliente, "lider.test@alfaimportaciones.com", "Lider2026!")

    # Registrar 3 solicitudes por distintos medios (WHATSAPP, PASILLO_TIENDA, INSTAGRAM)
    for medio, cant, hdr in [
        ("WHATSAPP", 2, hdr_asesora),
        ("PASILLO_TIENDA", 1, hdr_lider),
        ("INSTAGRAM", 1, hdr_asesora),
    ]:
        r = cliente.post(
            "/api/ventas/demanda-sin-stock",
            headers=hdr,
            json={
                "categoria": "LAPTOP",
                "producto_solicitado": "  Lenovo ThinkPad T14 i5 16GB ",
                "cantidad_solicitada": cant,
                "medio_contacto": medio,
                "telefono_cliente": "0414-1112233",
            },
        )
        assert r.status_code == 201, r.text

    # Verificar reporte agrupado
    rep = cliente.get("/api/ventas/demanda-sin-stock/reporte", headers=hdr_lider)
    assert rep.status_code == 200, rep.text
    data = rep.json()
    assert data["total_solicitudes"] == 3
    assert data["total_unidades"] == 4
    assert len(data["items"]) == 1
    top = data["items"][0]
    assert top["producto_solicitado"] == "Lenovo ThinkPad T14 i5 16GB"
    assert top["veces_pedido"] == 3
    assert top["unidades_totales"] == 4
    assert top["desglose_medios"] == {"WHATSAPP": 1, "PASILLO_TIENDA": 1, "INSTAGRAM": 1}

    # Exportación Excel y PDF
    r_xls = cliente.get("/api/ventas/demanda-sin-stock/reporte/excel", headers=hdr_lider)
    assert r_xls.status_code == 200 and "spreadsheetml" in r_xls.headers.get("content-type", "")

    r_pdf = cliente.get("/api/ventas/demanda-sin-stock/reporte/pdf", headers=hdr_lider)
    assert r_pdf.status_code == 200 and r_pdf.headers.get("content-type", "").startswith("application/pdf")
    assert r_pdf.content.startswith(b"%PDF")
