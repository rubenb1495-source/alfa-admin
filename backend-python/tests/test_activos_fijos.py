"""
Pruebas integrales del Módulo de Inventario de Activos Fijos por Tienda y Almacén:
1. Descarga de Plantilla_Activos_Fijos.xlsx con sedes dinámicas de `sucursales`.
2. Carga masiva en 2 pasos (preview + confirmar) en 2 tiendas/almacenes distintos,
   verificando Balance General cuadrado y Estado de Resultados (P&L) sin impacto.
3. Compra nueva de activo con instrumento líquido (y bloqueo 400 para Cashea),
   traslado entre sedes con historial en `activos_fijos_movimientos` y comprobante PDF,
   y desincorporación con motivo obligatorio y asiento de baja.
4. Generación de Acta de Inventario PDF (`application/pdf`) y reporte Excel.
5. RBAC estricto: 403 Forbidden para roles operativos (ASESORA).
"""
from __future__ import annotations

from io import BytesIO

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import EstadoSucursal, Sucursal, Usuario
from app.modelos_admin import ActivoFijoMovimiento
from app.modelos_contabilidad import AsientoContable, AsientoDetalle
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

    sucursales = (
        bd.query(Sucursal)
        .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
        .order_by(Sucursal.id.asc())
        .all()
    )
    if len(sucursales) < 2:
        almacen = Sucursal(nombre="Almacén Central", direccion="Depósito Principal", estado=EstadoSucursal.ACTIVA.value)
        bd.add(almacen)
        bd.commit()
        bd.refresh(almacen)
        sucursales = (
            bd.query(Sucursal)
            .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
            .order_by(Sucursal.id.asc())
            .all()
        )

    inst_efe = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre == "Efectivo divisas").first()
    inst_cashea = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre.ilike("%cashea%")).first()
    assert inst_efe is not None and inst_cashea is not None

    # Crear usuaria operativa (ASESORA) para probar RBAC 403
    asesora = bd.query(Usuario).filter(Usuario.correo == "asesora.af@alfaimportaciones.com").first()
    if not asesora:
        asesora = Usuario(
            nombre="Asesora Prueba",
            usuario="asesora_af",
            correo="asesora.af@alfaimportaciones.com",
            clave_hash=generar_hash_clave("Asesora2026!"),
            rol="ASESORA",
            sucursal_id=sucursales[0].id,
            activo=True,
            tiene_acceso=True,
        )
        bd.add(asesora)
        bd.commit()

    datos = {
        "suc1_id": sucursales[0].id,
        "suc1_nombre": sucursales[0].nombre,
        "suc2_id": sucursales[1].id,
        "suc2_nombre": sucursales[1].nombre,
        "efe_id": inst_efe.id,
        "cashea_id": inst_cashea.id,
        "Sesion": Sesion,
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


def _login(cliente: TestClient, usuario: str, clave: str) -> dict[str, str]:
    r = cliente.post("/api/auth/login", json={"usuario": usuario, "clave": clave})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _headers_admin(cliente: TestClient) -> dict[str, str]:
    return _login(cliente, "direccion@alfaimportaciones.com", "Alfa2026!")


def _headers_asesora(cliente: TestClient) -> dict[str, str]:
    return _login(cliente, "asesora.af@alfaimportaciones.com", "Asesora2026!")


def _construir_excel_importacion(filas: list[list[object]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Activos_Fijos"
    ws.append([
        "sucursal",
        "ubicacion_interna",
        "categoria",
        "descripcion",
        "marca",
        "modelo",
        "serial",
        "cantidad",
        "costo_unitario_usd",
        "estado",
        "fecha_adquisicion",
        "responsable",
        "observaciones",
    ])
    for f in filas:
        ws.append(f)
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()


def test_descarga_plantilla_excel_dinamica(entorno):
    cliente, datos = entorno
    headers = _headers_admin(cliente)

    r = cliente.get("/api/activos-fijos/plantilla-excel", headers=headers)
    assert r.status_code == 200, r.text
    assert "spreadsheetml" in r.headers.get("content-type", "")
    assert "Plantilla_Activos_Fijos.xlsx" in r.headers.get("content-disposition", "")

    wb = load_workbook(BytesIO(r.content))
    assert "Activos_Fijos" in wb.sheetnames
    assert "Catalogos_Validos" in wb.sheetnames
    ws_cat = wb["Catalogos_Validos"]
    texto_cat = "\n".join(
        str(ws_cat.cell(row=row, column=1).value or "")
        for row in range(1, ws_cat.max_row + 1)
    )
    assert datos["suc1_nombre"] in texto_cat
    assert datos["suc2_nombre"] in texto_cat


def test_carga_masiva_2_pasos_balance_cuadrado_y_pyl_inalterado(entorno):
    cliente, datos = entorno
    headers = _headers_admin(cliente)

    # Capturar Estado de Resultados (P&L) ANTES de la carga de apertura
    pyl_antes = cliente.get("/api/contabilidad/estado-resultados", headers=headers)
    assert pyl_antes.status_code == 200, pyl_antes.text
    utilidad_antes = float(pyl_antes.json()["utilidad_neta_usd"])

    archivo_bytes = _construir_excel_importacion([
        [
            datos["suc1_nombre"], "Vitrina Principal", "MOBILIARIO_EQUIPO",
            "Vitrina de Aluminio y Vidrio", "AlfaMuebles", "V-200", "VIT-001",
            2, 450.00, "OPERATIVO", "2026-01-15", "Encargado Tienda", "Apertura inicial",
        ],
        [
            datos["suc2_nombre"], "Depósito Norte", "HERRAMIENTAS_TALLER",
            "Estación de Soldadura Profesional", "Hakko", "FX-888D", "HK-991",
            1, 300.00, "OPERATIVO", "2026-02-01", "Jefe de Almacén", "Inventario de almacén",
        ],
    ])

    # Paso 1: Preview
    r_prev = cliente.post(
        "/api/activos-fijos/importar/preview",
        headers=headers,
        files={"archivo": ("activos.xlsx", archivo_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_prev.status_code == 200, r_prev.text
    prev = r_prev.json()
    assert prev["filas_validas"] == 2
    assert prev["filas_con_error"] == 0
    assert prev["valor_total_usd"] == 1200.0

    # Paso 2: Confirmar
    r_conf = cliente.post(
        "/api/activos-fijos/importar/confirmar",
        headers=headers,
        json={"filas": prev["filas"]},
    )
    assert r_conf.status_code == 201, r_conf.text
    conf = r_conf.json()
    assert conf["cantidad_creados"] == 2
    assert conf["valor_total_usd"] == 1200.0
    assert len(conf["activos"]) == 2

    # Verificar listado y resumen por tienda/almacén
    r_list = cliente.get("/api/activos-fijos", headers=headers)
    assert r_list.status_code == 200, r_list.text
    data_list = r_list.json()
    assert data_list["totales"]["valor_total_usd"] == 1200.0
    assert data_list["totales"]["cantidad_unidades"] == 3
    por_suc = {s["sucursal_id"]: s for s in data_list["resumen_por_sede"]}
    assert por_suc[datos["suc1_id"]]["valor_total_usd"] == 900.0
    assert por_suc[datos["suc2_id"]]["valor_total_usd"] == 300.0

    # Verificar Balance General cuadrado y P&L sin alteración
    bg = cliente.get("/api/contabilidad/balance-general", headers=headers)
    assert bg.status_code == 200, bg.text
    bg_json = bg.json()
    assert bg_json["ecuacion_cuadrada"] is True

    pyl_despues = cliente.get("/api/contabilidad/estado-resultados", headers=headers)
    assert pyl_despues.status_code == 200, pyl_despues.text
    assert float(pyl_despues.json()["utilidad_neta_usd"]) == utilidad_antes

    # Verificar partida doble en asientos generados
    bd = datos["Sesion"]()
    try:
        asientos = (
            bd.query(AsientoContable)
            .filter(AsientoContable.origen_tipo == "ACTIVO_FIJO_IMPORT")
            .all()
        )
        assert len(asientos) == 1
        for a in asientos:
            detalles = bd.query(AsientoDetalle).filter(AsientoDetalle.asiento_id == a.id).all()
            assert round(sum(float(d.debe_usd) for d in detalles), 2) == round(
                sum(float(d.haber_usd) for d in detalles), 2
            )
    finally:
        bd.close()


def test_compra_nueva_traslado_baja_y_documentos_pdf_excel(entorno):
    cliente, datos = entorno
    headers = _headers_admin(cliente)

    # Rechazar Cashea como instrumento líquido al comprar activo nuevo
    r_bad = cliente.post(
        "/api/activos-fijos",
        headers=headers,
        json={
            "sucursal_id": datos["suc1_id"],
            "categoria": "COMPUTACION_OFICINA",
            "descripcion": "Laptop Caja",
            "cantidad": 1,
            "costo_unitario_usd": 500,
            "es_apertura_inicial": False,
            "forma_pago": "CONTADO",
            "instrumento_pago_id": datos["cashea_id"],
        },
    )
    assert r_bad.status_code == 400, r_bad.text

    # Compra nueva con instrumento líquido válido
    r_new = cliente.post(
        "/api/activos-fijos",
        headers=headers,
        json={
            "sucursal_id": datos["suc1_id"],
            "ubicacion_interna": "Caja 1",
            "categoria": "COMPUTACION_OFICINA",
            "descripcion": "Laptop Administrativa Dell",
            "marca": "Dell",
            "modelo": "Latitude 5420",
            "serial": "DL-5420-XYZ",
            "cantidad": 1,
            "costo_unitario_usd": 650,
            "es_apertura_inicial": False,
            "forma_pago": "CONTADO",
            "instrumento_pago_id": datos["efe_id"],
            "responsable": "Administración",
        },
    )
    assert r_new.status_code == 201, r_new.text
    activo = r_new.json()
    activo_id = activo["id"]
    assert activo["codigo_activo"].startswith("AF-")
    assert activo["valor_total_usd"] == 650.0

    # Trasladar entre tienda y almacén
    r_tras = cliente.post(
        f"/api/activos-fijos/{activo_id}/trasladar",
        headers=headers,
        json={
            "sucursal_destino_id": datos["suc2_id"],
            "ubicacion_interna": "Oficina Almacén",
            "responsable": "Jefe de Almacén",
            "motivo": "Reubicación temporal por inventario",
        },
    )
    assert r_tras.status_code == 200, r_tras.text
    tras = r_tras.json()
    mov_id = tras["movimiento_id"]
    assert tras["activo"]["sucursal_id"] == datos["suc2_id"]

    # Verificar historial en `activos_fijos_movimientos`
    bd = datos["Sesion"]()
    try:
        movs = (
            bd.query(ActivoFijoMovimiento)
            .filter(ActivoFijoMovimiento.activo_id == activo_id)
            .order_by(ActivoFijoMovimiento.id.asc())
            .all()
        )
        assert [m.tipo_movimiento for m in movs] == ["ALTA", "TRASLADO"]
        assert movs[1].sucursal_origen == datos["suc1_nombre"]
        assert movs[1].sucursal_destino == datos["suc2_nombre"]
    finally:
        bd.close()

    # Comprobante PDF de traslado
    r_pdf_tras = cliente.get(f"/api/activos-fijos/movimientos/{mov_id}/pdf", headers=headers)
    assert r_pdf_tras.status_code == 200, r_pdf_tras.text
    assert r_pdf_tras.headers.get("content-type", "").startswith("application/pdf")
    assert r_pdf_tras.content.startswith(b"%PDF")

    # Acta de Inventario PDF por sede
    r_acta = cliente.get(
        f"/api/activos-fijos/acta-pdf?sucursal_id={datos['suc2_id']}",
        headers=headers,
    )
    assert r_acta.status_code == 200, r_acta.text
    assert r_acta.headers.get("content-type", "").startswith("application/pdf")
    assert r_acta.content.startswith(b"%PDF")

    # Reporte Excel
    r_xlsx = cliente.get("/api/activos-fijos/reporte-excel", headers=headers)
    assert r_xlsx.status_code == 200, r_xlsx.text
    assert "spreadsheetml" in r_xlsx.headers.get("content-type", "")

    # Desincorporación exige motivo obligatorio
    r_baja_sin = cliente.patch(
        f"/api/activos-fijos/{activo_id}",
        headers=headers,
        json={"estado": "DESINCORPORADO", "motivo_cambio": ""},
    )
    assert r_baja_sin.status_code == 400, r_baja_sin.text

    r_baja_ok = cliente.patch(
        f"/api/activos-fijos/{activo_id}",
        headers=headers,
        json={"estado": "DESINCORPORADO", "motivo_cambio": "Equipo obsoleto por daño en placa"},
    )
    assert r_baja_ok.status_code == 200, r_baja_ok.text
    assert r_baja_ok.json()["estado"] == "DESINCORPORADO"


def test_rbac_403_para_roles_operativos(entorno):
    cliente, datos = entorno
    headers_op = _headers_asesora(cliente)

    assert cliente.get("/api/activos-fijos", headers=headers_op).status_code == 403
    assert cliente.get("/api/activos-fijos/plantilla-excel", headers=headers_op).status_code == 403
    assert cliente.get("/api/activos-fijos/acta-pdf", headers=headers_op).status_code == 403
    assert cliente.get("/api/activos-fijos/reporte-excel", headers=headers_op).status_code == 403
    assert (
        cliente.post(
            "/api/activos-fijos",
            headers=headers_op,
            json={
                "sucursal_id": datos["suc1_id"],
                "categoria": "OTROS",
                "descripcion": "No autorizado",
                "cantidad": 1,
                "costo_unitario_usd": 10,
            },
        ).status_code
        == 403
    )
    archivo_bytes = _construir_excel_importacion([])
    assert (
        cliente.post(
            "/api/activos-fijos/importar/preview",
            headers=headers_op,
            files={"archivo": ("vacio.xlsx", archivo_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        ).status_code
        == 403
    )
