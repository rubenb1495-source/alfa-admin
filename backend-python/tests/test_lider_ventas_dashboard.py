from __future__ import annotations

import io
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import EquipoVenta, RolUsuario, Sucursal, Usuario
from app.modelos_finanzas import InstrumentoFinanciero, MonedaInstrumento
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


def test_lider_ventas_rbac_metas_dashboard_vivo_y_reporte_excel(entorno):
    client, Sesion = entorno
    h_admin = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")
    hoy_str = obtener_fecha_hoy().isoformat()

    # Confirmar tasa del día
    r_tasa = client.post(
        "/api/tasas/hoy/confirmar",
        headers=h_admin,
        json={"tasa_bcv": 60.0, "tasa_usdt": 65.0, "porcentaje_recargo": 20.0},
    )
    assert r_tasa.status_code == 200, r_tasa.text

    bd = Sesion()
    suc = bd.query(Sucursal).filter(Sucursal.nombre == "Local T38").first()
    inst_usd = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.moneda == MonedaInstrumento.USD.value)
        .first()
    )
    equipos = bd.query(EquipoVenta).order_by(EquipoVenta.id.asc()).all()
    assert suc is not None and inst_usd is not None
    assert len(equipos) >= 2
    suc_id = suc.id
    inst_usd_id = inst_usd.id
    eq1_id = equipos[0].id
    eq2_id = equipos[1].id
    bd.close()

    # 1. Crear usuario LIDER_VENTAS y 2 asesoras (una en Equipo 1, otra en Equipo 2)
    r_lv = client.post(
        "/api/usuarios",
        headers=h_admin,
        json={
            "nombre": "María Líder Ventas",
            "usuario": "lider.ventas",
            "correo": "lider.ventas@alfaimportaciones.com",
            "clave": "LiderVentas2026!",
            "rol": "LIDER_VENTAS",
            "sucursal_id": suc_id,
            "tiene_acceso": True,
            "debe_cambiar_clave": False,
        },
    )
    assert r_lv.status_code == 201, r_lv.text

    r_a1 = client.post(
        "/api/usuarios",
        headers=h_admin,
        json={
            "nombre": "Sofía Equipo 1",
            "usuario": "sofia.eq1",
            "clave": "Asesora2026!",
            "rol": "ASESORA",
            "sucursal_id": suc_id,
            "equipo_venta_id": eq1_id,
            "meta_mensual_usd": 1000.0,
            "tiene_acceso": True,
            "debe_cambiar_clave": False,
        },
    )
    assert r_a1.status_code == 201, r_a1.text
    a1_id = r_a1.json()["id"]

    r_a2 = client.post(
        "/api/usuarios",
        headers=h_admin,
        json={
            "nombre": "Valentina Equipo 2",
            "usuario": "valentina.eq2",
            "clave": "Asesora2026!",
            "rol": "ASESORA",
            "sucursal_id": suc_id,
            "equipo_venta_id": eq2_id,
            "meta_mensual_usd": 2000.0,
            "tiene_acceso": True,
            "debe_cambiar_clave": False,
        },
    )
    assert r_a2.status_code == 201, r_a2.text
    a2_id = r_a2.json()["id"]

    h_lv = _login(client, "lider.ventas", "LiderVentas2026!")

    # 2. Verificar restricciones RBAC (403 Forbidden en Contabilidad, Tesorería y Respaldo BD)
    assert (
        client.post(
            "/api/contabilidad/asientos",
            headers=h_lv,
            json={"fecha": hoy_str, "descripcion": "Intento", "lineas": []},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/tesoreria/movimientos",
            headers=h_lv,
            json={"tipo": "INGRESO_ADMIN", "cuenta_destino_id": inst_usd_id, "monto_entrada": 10},
        ).status_code
        == 403
    )
    assert client.get("/api/admin/respaldo/descargar", headers=h_lv).status_code == 403

    # 3. LIDER_VENTAS configura metas de Equipo 1 ($2,000) y Equipo 2 ($2,000) y asigna metas individuales
    r_put = client.put(
        "/api/ventas/equipos-metas",
        headers=h_lv,
        json={
            "equipos": [
                {"id": eq1_id, "nombre": "Equipo 1", "meta_mensual_usd": 2000.0, "meta_diaria_usd": 500.0, "activo": True},
                {"id": eq2_id, "nombre": "Equipo 2", "meta_mensual_usd": 2000.0, "meta_diaria_usd": 1000.0, "activo": True},
            ],
            "asesores": [
                {"usuario_id": a1_id, "equipo_venta_id": eq1_id, "meta_mensual_usd": 1000.0},
                {"usuario_id": a2_id, "equipo_venta_id": eq2_id, "meta_mensual_usd": 2000.0},
            ],
        },
    )
    assert r_put.status_code == 200, r_put.text

    # 4. Crear producto e inventario y registrar 1 venta en Equipo 1 ($500 Pasillo -> 1% = $5) y 1 en Equipo 2 ($1000 Lead -> 8% = $80)
    r_art = client.post(
        "/api/catalogo",
        headers=h_admin,
        json={
            "sku": "AC-VIVO-500",
            "descripcion": "Monitor Gamer 27",
            "tipo": "ACCESORIO",
            "categoria": "Monitores",
            "costo_referencia_usd": 250.0,
            "precio_promo_usd": 500.0,
        },
    )
    assert r_art.status_code == 201, r_art.text
    art_id = r_art.json()["id"]

    r_ing = client.post(
        "/api/logistica/ingresos",
        headers=h_admin,
        json={
            "tipo_ingreso": "COMPRA_NACIONAL",
            "proveedor_nombre": "Proveedor Monitores",
            "almacen_destino_id": suc_id,
            "fecha": hoy_str,
            "items": [
                {
                    "tipo_item": "ACCESORIO",
                    "sku": "AC-VIVO-500",
                    "descripcion": "Monitor Gamer 27",
                    "cantidad": 10,
                    "costo_unitario_usd": 250.0,
                    "precio_promo_usd": 500.0,
                }
            ],
        },
    )
    assert r_ing.status_code == 201, r_ing.text

    # Venta 1: Sofía (Equipo 1) - 1 unidad ($500) PASILLO -> comisión 1% = $5.00
    r_v1 = client.post(
        "/api/ventas",
        headers=h_admin,
        json={
            "sucursal_id": suc_id,
            "fecha": hoy_str,
            "asesor_id": a1_id,
            "origen_venta": "PASILLO",
            "items": [{"articulo_id": art_id, "cantidad": 1}],
            "pagos": [{"instrumento_id": inst_usd_id, "monto_moneda_origen": 500.0, "referencia": "V1"}],
        },
    )
    assert r_v1.status_code == 201, r_v1.text

    # Venta 2: Valentina (Equipo 2) - 2 unidades ($1,000) LEAD -> comisión 8% = $80.00
    r_v2 = client.post(
        "/api/ventas",
        headers=h_admin,
        json={
            "sucursal_id": suc_id,
            "fecha": hoy_str,
            "asesor_id": a2_id,
            "origen_venta": "LEAD",
            "items": [{"articulo_id": art_id, "cantidad": 2}],
            "pagos": [{"instrumento_id": inst_usd_id, "monto_moneda_origen": 1000.0, "referencia": "V2"}],
        },
    )
    assert r_v2.status_code == 201, r_v2.text

    # 5. LIDER_VENTAS consulta /api/ventas/dashboard-vivo (rango completo del mes, evitando rango de 1 día el día 1)
    hoy_d = obtener_fecha_hoy()
    f_ini_mes = hoy_d.replace(day=1).isoformat()
    f_fin_mes = max(hoy_d, hoy_d.replace(day=28)).isoformat()
    r_dash = client.get(
        f"/api/ventas/dashboard-vivo?fecha_inicio={f_ini_mes}&fecha_fin={f_fin_mes}",
        headers=h_lv,
    )
    assert r_dash.status_code == 200, r_dash.text
    dash = r_dash.json()

    assert dash["kpis"]["total_vendido_usd"] == 1500.0
    assert dash["kpis"]["meta_global_usd"] == 4000.0
    assert dash["kpis"]["cumplimiento_pct"] == 37.5
    assert dash["kpis"]["cantidad_ventas"] == 2
    assert dash["kpis"]["unidades_vendidas"] == 3
    assert dash["kpis"]["comisiones_totales_usd"] == 85.0

    eq_map = {e["nombre"]: e for e in dash["equipos"]}
    assert eq_map["Equipo 1"]["vendido_usd"] == 500.0
    assert eq_map["Equipo 1"]["cumplimiento_pct"] == 25.0
    assert eq_map["Equipo 1"]["comisiones_usd"] == 5.0
    assert eq_map["Equipo 2"]["vendido_usd"] == 1000.0
    assert eq_map["Equipo 2"]["cumplimiento_pct"] == 50.0
    assert eq_map["Equipo 2"]["comisiones_usd"] == 80.0

    as_map = {a["nombre"]: a for a in dash["asesores"]}
    assert as_map["Sofía Equipo 1"]["vendido_usd"] == 500.0
    assert as_map["Sofía Equipo 1"]["cumplimiento_pct"] == 50.0
    assert as_map["Sofía Equipo 1"]["comision_usd"] == 5.0
    assert as_map["Valentina Equipo 2"]["vendido_usd"] == 1000.0
    assert as_map["Valentina Equipo 2"]["cumplimiento_pct"] == 50.0
    assert as_map["Valentina Equipo 2"]["comision_usd"] == 80.0

    # 6. LIDER_VENTAS descarga Reporte Excel (.xlsx) con 3 pestañas y valores exactos
    r_xlsx = client.get(
        f"/api/ventas/reporte-excel?fecha_inicio={f_ini_mes}&fecha_fin={hoy_str}",
        headers=h_lv,
    )
    assert r_xlsx.status_code == 200, r_xlsx.text
    assert "spreadsheetml.sheet" in r_xlsx.headers["content-type"]

    wb = load_workbook(io.BytesIO(r_xlsx.content))
    assert wb.sheetnames == ["Ventas_Detalladas", "Resumen_Asesores", "Resumen_Equipos"]
    ws1 = wb["Ventas_Detalladas"]
    assert ws1.max_row == 3  # encabezado + 2 ventas
    comisiones_excel = sorted([float(ws1.cell(r, 14).value) for r in range(2, ws1.max_row + 1)])
    assert comisiones_excel == [5.0, 80.0]

    ws3 = wb["Resumen_Equipos"]
    assert ws3.max_row == 3  # encabezado + Equipo 1 + Equipo 2
