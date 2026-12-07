from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, TasaDiaria, TipoArticulo, Usuario
from app.modelos_contabilidad import PrestamoFinanciamiento
from app.modelos_logistica import Equipo, EstadoEquipo
from app.seguridad import crear_token_acceso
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
        hoy = date.today()
        if not bd_seed.query(TasaDiaria).filter(TasaDiaria.fecha == hoy).first():
            bd_seed.add(
                TasaDiaria(
                    fecha=hoy,
                    tasa_bcv=Decimal("50.00"),
                    tasa_usdt=Decimal("60.00"),
                    recargo_porcentaje=Decimal("20.00"),
                )
            )
            bd_seed.commit()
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


def _headers_direccion() -> dict[str, str]:
    bd = _sesion()
    try:
        u = bd.query(Usuario).filter(Usuario.rol == RolUsuario.DIRECCION.value).first()
        assert u is not None
        return {"Authorization": f"Bearer {crear_token_acceso(u)}"}
    finally:
        bd.close()


def test_prestamos_editar_eliminar_y_excel(cliente: TestClient) -> None:
    headers = _headers_direccion()
    bd = _sesion()
    try:
        p = PrestamoFinanciamiento(
            codigo="PREST-TEST-001",
            acreedor="Acreedor Inicial",
            concepto="Capital trabajo",
            fecha_desembolso=date.today(),
            capital_original_usd=Decimal("1000.00"),
            saldo_capital_usd=Decimal("1000.00"),
            tasa_interes_mensual_pct=Decimal("5.00"),
            estado="ACTIVO",
        )
        bd.add(p)
        bd.commit()
        prestamo_id = p.id
    finally:
        bd.close()

    r_edit = cliente.patch(
        f"/api/contabilidad/prestamos/{prestamo_id}",
        headers=headers,
        json={"acreedor": "Acreedor Actualizado", "capital_original_usd": 1200.0},
    )
    assert r_edit.status_code == 200, r_edit.text
    assert r_edit.json()["acreedor"] == "Acreedor Actualizado"
    assert r_edit.json()["capital_original_usd"] == 1200.0

    r_xlsx = cliente.get("/api/contabilidad/prestamos/excel", headers=headers)
    assert r_xlsx.status_code == 200
    assert "Alfa" in r_xlsx.headers.get("content-disposition", "")
    assert r_xlsx.content[:2] == b"PK"

    r_del = cliente.delete(f"/api/contabilidad/prestamos/{prestamo_id}", headers=headers)
    assert r_del.status_code == 200, r_del.text
    assert r_del.json()["ok"] is True


def test_cierre_diario_excel(cliente: TestClient) -> None:
    headers = _headers_direccion()
    r = cliente.get("/api/cierre-diario/excel", headers=headers)
    assert r.status_code == 200
    assert "Cierres_Diarios_Alfa" in r.headers.get("content-disposition", "")
    assert r.content[:2] == b"PK"


def test_inventario_equipo_editar_rapido_y_excel(cliente: TestClient) -> None:
    headers = _headers_direccion()
    bd = _sesion()
    try:
        suc = bd.query(Sucursal).first()
        eq = Equipo(
            serial="SN-ALFA-999",
            modelo="MacBook Air M2",
            configuracion="8GB/256GB",
            categoria="Laptop",
            ubicacion_id=suc.id,
            estado=EstadoEquipo.LISTO.value,
            costo_compra_usd=Decimal("600.00"),
            costo_flete_usd=Decimal("30.00"),
            costo_taller_usd=Decimal("0.00"),
            costo_final_usd=Decimal("630.00"),
            precio_promo_usd=Decimal("850.00"),
        )
        bd.add(eq)
        bd.commit()
        eq_id = eq.id
    finally:
        bd.close()

    r_edit = cliente.patch(
        f"/api/inventario/equipos/{eq_id}",
        headers=headers,
        json={"modelo": "MacBook Air M2 13", "precio_promo_usd": 880.0, "costo_taller_usd": 20.0},
    )
    assert r_edit.status_code == 200, r_edit.text
    assert r_edit.json()["precio_promo_usd"] == 880.0
    assert r_edit.json()["costo_final_usd"] == 650.0

    r_xlsx = cliente.get("/api/inventario/equipos/excel", headers=headers)
    assert r_xlsx.status_code == 200
    assert "Inventario_Equipos_Alfa" in r_xlsx.headers.get("content-disposition", "")
    assert r_xlsx.content[:2] == b"PK"


def test_catalogo_editar_y_excel(cliente: TestClient) -> None:
    headers = _headers_direccion()
    bd = _sesion()
    try:
        art = CatalogoArticulo(
            sku="ALFA-TEST-01",
            descripcion="Cargador USB-C 65W",
            tipo=TipoArticulo.ACCESORIO.value,
            categoria="Accesorios",
            activo=True,
        )
        bd.add(art)
        bd.commit()
        art_id = art.id
    finally:
        bd.close()

    r_edit = cliente.patch(
        f"/api/catalogo/{art_id}",
        headers=headers,
        json={"descripcion": "Cargador USB-C 65W GaN", "categoria": "Cargadores"},
    )
    assert r_edit.status_code == 200, r_edit.text
    assert r_edit.json()["descripcion"] == "Cargador USB-C 65W GaN"

    r_xlsx = cliente.get("/api/catalogo/excel", headers=headers)
    assert r_xlsx.status_code == 200
    assert "Catalogo_Alfa" in r_xlsx.headers.get("content-disposition", "")
    assert r_xlsx.content[:2] == b"PK"
