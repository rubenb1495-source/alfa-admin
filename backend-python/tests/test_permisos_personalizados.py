from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import RolUsuario, Sucursal, Usuario
from app.seguridad import crear_token_acceso, generar_hash_clave
from app.semilla import ejecutar_semilla
from app.semilla_finanzas import ejecutar_semilla_finanzas


@pytest.fixture()
def cliente() -> TestClient:
    motor = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Sesion = sessionmaker(autocommit=False, autoflush=False, bind=motor)
    Base.metadata.create_all(bind=motor)

    bd_seed = Sesion()
    try:
        ejecutar_semilla(bd_seed)
        ejecutar_semilla_finanzas(bd_seed)
    finally:
        bd_seed.close()

    def obtener_bd_prueba():
        bd = Sesion()
        try:
            yield bd
        finally:
            bd.close()

    app.dependency_overrides[obtener_bd] = obtener_bd_prueba
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def _sesion():
    return next(app.dependency_overrides[obtener_bd]())


def test_control_accesos_permisos_personalizados_restauracion_y_rbac(
    cliente: TestClient,
) -> None:
    resp_dir = cliente.post(
        "/api/auth/login",
        json={"correo": "direccion@alfaimportaciones.com", "clave": "Alfa2026!"},
    )
    assert resp_dir.status_code == 200, resp_dir.text
    h_dir = {"Authorization": f"Bearer {resp_dir.json()['token']}"}

    bd = _sesion()
    try:
        suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
        u_enc = Usuario(
            nombre="Encargado Permisos Test",
            usuario="encargado_perm_test",
            correo="encargado.perm@alfa.test",
            clave_hash=generar_hash_clave("Clave1234!"),
            rol=RolUsuario.ENCARGADO_TIENDA.value,
            sucursal_id=suc.id if suc else None,
            activo=True,
            tiene_acceso=True,
        )
        bd.add(u_enc)
        bd.commit()
        bd.refresh(u_enc)
        enc_id = u_enc.id
        h_enc = {"Authorization": f"Bearer {crear_token_acceso(u_enc)}"}
    finally:
        bd.close()

    # Catálogo y listado de usuarios con acceso
    r_cat = cliente.get("/api/usuarios/permisos/catalogo", headers=h_dir)
    assert r_cat.status_code == 200, r_cat.text
    grupos_cat = r_cat.json()["grupos"]
    assert len(grupos_cat) == 6
    assert sum(len(g["permisos"]) for g in grupos_cat) >= 40

    r_list = cliente.get("/api/usuarios/permisos", headers=h_dir)
    assert r_list.status_code == 200, r_list.text
    assert any(u["id"] == enc_id and u["es_personalizado"] is False for u in r_list.json())

    # Por defecto ENCARGADO_TIENDA recibe 403 en gastos y 403 en balance-general
    assert cliente.get("/api/admin/gastos", headers=h_enc).status_code == 403
    assert cliente.get("/api/contabilidad/balance-general", headers=h_enc).status_code == 403

    # 1. DIRECCION habilita 'gastos' (Solo Ver) y 'ventas_pos:editar' (Ver y Editar)
    r_put = cliente.put(
        f"/api/usuarios/{enc_id}/permisos",
        headers=h_dir,
        json={"permisos": ["ventas_pos:editar", "gastos"], "restaurar_defecto": False},
    )
    assert r_put.status_code == 200, r_put.text
    assert r_put.json()["es_personalizado"] is True
    efectivos = r_put.json()["permisos_efectivos"]
    assert "ventas_pos" in efectivos and "ventas_pos:editar" in efectivos
    assert "gastos" in efectivos and "gastos:editar" not in efectivos
    assert "estados_financieros" not in efectivos

    # 2. Verificar 200 OK en módulo marcado (/api/admin/gastos) y 403 en desmarcado (/api/contabilidad/balance-general)
    assert cliente.get("/api/admin/gastos", headers=h_enc).status_code == 200
    assert cliente.get("/api/contabilidad/balance-general", headers=h_enc).status_code == 403
    # Verificar 403 en POST /api/admin/gastos porque solo tiene 'gastos' (Ver), NO 'gastos:editar'
    r_post_gasto = cliente.post(
        "/api/admin/gastos",
        headers=h_enc,
        json={
            "rif_proveedor": "J-12345678-9",
            "razon_social": "Proveedor Test",
            "numero_factura": "FAC-001",
            "categoria": "Servicios",
            "base_imponible_bs": 100.0,
        },
    )
    assert r_post_gasto.status_code == 403

    # Verificar que GET /api/auth/me incluye permisos_efectivos y es_permisos_personalizados
    r_me = cliente.get("/api/auth/me", headers=h_enc)
    assert r_me.status_code == 200, r_me.text
    assert "gastos" in r_me.json()["permisos_efectivos"]
    assert r_me.json()["es_permisos_personalizados"] is True

    # 3. Restaurar permisos por defecto del rol -> vuelve a 403 en gastos
    r_reset = cliente.put(
        f"/api/usuarios/{enc_id}/permisos",
        headers=h_dir,
        json={"permisos": None, "restaurar_defecto": True},
    )
    assert r_reset.status_code == 200, r_reset.text
    assert r_reset.json()["es_personalizado"] is False
    assert cliente.get("/api/admin/gastos", headers=h_enc).status_code == 403

    # 4. Usuario no-DIRECCION recibe 403 al intentar modificar permisos
    r_forb = cliente.put(
        f"/api/usuarios/{enc_id}/permisos",
        headers=h_enc,
        json={"permisos": ["gastos"], "restaurar_defecto": False},
    )
    assert r_forb.status_code == 403


def test_cobertura_total_rutas_api_y_asesora_con_permisos() -> None:
    from types import SimpleNamespace
    from app.main import app as fastapi_app
    from app.utils.permisos import (
        RUTAS_API_LECTURA_COMPARTIDA,
        resolver_clave_modulo_api,
        usuario_autorizado_por_permisos,
    )

    # 1. Ninguna ruta de negocio puede quedar sin mapeo en RUTAS_API_A_PERMISO
    sin_mapa = []
    for p in fastapi_app.openapi()["paths"]:
        if p.startswith("/api/auth") or p in ("/api/health", "/api/salud", "/api/sistema/sync-version"):
            continue
        if any(p == pref or p.startswith(pref + "/") for pref in RUTAS_API_LECTURA_COMPARTIDA):
            continue
        if resolver_clave_modulo_api(p) is None:
            sin_mapa.append(p)
    assert sin_mapa == [], f"Rutas API sin mapeo de permiso: {sin_mapa}"

    # 2. Una ASESORA con permisos personalizados accede a los módulos otorgados y a consultas compartidas
    asesora = SimpleNamespace(
        rol="ASESORA",
        correo="asesora@alfa.local",
        permisos_personalizados=[
            "historial_ventas",
            "ventas_en_vivo",
            "cierre_diario_comercial",
            "activos_fijos",
            "vueltos_pago_movil",
            "clientes",
            "inventario_equipos:editar",
            "taller_recepcion:editar",
            "taller_repuestos",
            "taller_resumen",
        ],
    )
    assert usuario_autorizado_por_permisos(asesora, "/api/ventas", "GET") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/ventas/dashboard-vivo", "GET") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/ventas/lider/cierre-diario", "GET") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/activos-fijos", "GET") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/administracion/vueltos", "GET") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/finanzas/cuentas-por-cobrar", "GET") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/inventario/equipos/1/estado", "PATCH") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/taller/recepciones", "POST") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/taller/repuestos-solicitados", "GET") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/taller/resumen-tecnico", "GET") is True
    # Consultas compartidas (dropdowns) no se bloquean por usuarios_permisos
    assert usuario_autorizado_por_permisos(asesora, "/api/usuarios/operativos", "GET") is None
    assert usuario_autorizado_por_permisos(asesora, "/api/sucursales", "GET") is None
    # Módulos NO otorgados siguen bloqueados
    assert usuario_autorizado_por_permisos(asesora, "/api/finanzas/tesoreria", "GET") is False
    assert usuario_autorizado_por_permisos(asesora, "/api/ventas/1/anular", "POST") is False
