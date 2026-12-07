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
from app.modelos import RolUsuario, Sucursal, TasaDiaria, Usuario
from app.modelos_admin import FacturaGastoFiscal
from app.modelos_finanzas import (
    EstadoVenta,
    EstadoVerificacionPago,
    ExtractoBancario,
    InstrumentoFinanciero,
    MonedaInstrumento,
    Pago,
    TipoDocumentoPago,
    TipoMovimientoPago,
    Venta,
)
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


def test_corregir_venta_direccion(cliente: TestClient) -> None:
    headers = _headers_direccion()
    bd = _sesion()
    try:
        suc = bd.query(Sucursal).first()
        asesor = bd.query(Usuario).filter(Usuario.rol == RolUsuario.DIRECCION.value).first()
        inst_usd_1 = (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.moneda == MonedaInstrumento.USD.value, InstrumentoFinanciero.activo.is_(True))
            .order_by(InstrumentoFinanciero.id.asc())
            .first()
        )
        inst_usd_2 = (
            bd.query(InstrumentoFinanciero)
            .filter(
                InstrumentoFinanciero.moneda == MonedaInstrumento.USD.value,
                InstrumentoFinanciero.activo.is_(True),
                InstrumentoFinanciero.id != inst_usd_1.id,
            )
            .order_by(InstrumentoFinanciero.id.asc())
            .first()
        )
        venta = Venta(
            numero_venta="N-TEST-001",
            fecha=date.today(),
            sucursal_id=suc.id,
            estado=EstadoVenta.CUADRADA.value,
            total_promo_usd=Decimal("100.00"),
            total_regular_usd=Decimal("120.00"),
            tasa_bcv_aplicada=Decimal("50.00"),
            tasa_usdt_aplicada=Decimal("60.00"),
            recargo_porcentaje_snapshot=Decimal("20.00"),
            creado_por_id=asesor.id,
            nota="Original",
        )
        bd.add(venta)
        bd.flush()
        pago = Pago(
            venta_id=venta.id,
            instrumento_id=inst_usd_1.id,
            fecha=date.today(),
            tipo_movimiento=TipoMovimientoPago.INGRESO.value,
            tipo_documento=TipoDocumentoPago.VENTA.value,
            monto_moneda_origen=Decimal("100.00"),
            moneda=MonedaInstrumento.USD.value,
            tasa_bcv_dia=Decimal("50.00"),
            tasa_usdt_dia=Decimal("60.00"),
            usd_nominal=Decimal("100.00"),
            usd_real=Decimal("100.00"),
            cubre_promo_usd=Decimal("100.00"),
            referencia="REF-OLD",
            estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        )
        bd.add(pago)
        bd.commit()
        venta_id, pago_id, asesor_id, inst2_id = venta.id, pago.id, asesor.id, inst_usd_2.id
    finally:
        bd.close()

    resp = cliente.patch(
        f"/api/ventas/{venta_id}/corregir",
        headers=headers,
        json={
            "asesor_id": asesor_id,
            "nota": "Nota corregida",
            "pagos": [{"pago_id": pago_id, "instrumento_id": inst2_id, "referencia": "REF-NEW"}],
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True


def test_cxc_manual_editar_y_excel(cliente: TestClient) -> None:
    headers = _headers_direccion()
    r_create = cliente.post(
        "/api/finanzas/cuentas-por-cobrar",
        headers=headers,
        json={
            "cliente_nombre": "Cliente Prueba Alfa",
            "monto_original_usd": 250.0,
            "nro_nota_anterior": "ANT-001",
            "observaciones": "Saldo inicial",
        },
    )
    assert r_create.status_code == 201, r_create.text
    cxc_id = r_create.json()["id"]

    r_edit = cliente.patch(
        f"/api/finanzas/cuentas-por-cobrar/{cxc_id}",
        headers=headers,
        json={"saldo_pendiente_usd": 120.0},
    )
    assert r_edit.status_code == 200, r_edit.text
    assert r_edit.json()["saldo_pendiente_usd"] == 120.0

    r_xlsx = cliente.get("/api/finanzas/cuentas-por-cobrar/excel", headers=headers)
    assert r_xlsx.status_code == 200
    assert "Alfa" in r_xlsx.headers.get("content-disposition", "")
    assert r_xlsx.content[:2] == b"PK"


def test_tesoreria_movimiento_directo_anular_y_excel(cliente: TestClient) -> None:
    headers = _headers_direccion()
    bd = _sesion()
    try:
        inst = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.activo.is_(True)).first()
        inst_id = inst.id
    finally:
        bd.close()

    r_mov = cliente.post(
        "/api/finanzas/tesoreria/movimiento-directo",
        headers=headers,
        json={
            "tipo_movimiento": "INGRESO",
            "instrumento_id": inst_id,
            "monto_moneda_origen": 150.0,
            "referencia": "TES-001",
            "nota": "Aporte de prueba",
        },
    )
    assert r_mov.status_code == 201, r_mov.text
    pago_id = r_mov.json()["id"]

    r_xlsx = cliente.get("/api/finanzas/tesoreria/excel", headers=headers)
    assert r_xlsx.status_code == 200
    assert "Tesoreria_Alfa.xlsx" in r_xlsx.headers.get("content-disposition", "")
    assert r_xlsx.content[:2] == b"PK"

    r_del = cliente.delete(f"/api/finanzas/tesoreria/movimientos/{pago_id}", headers=headers)
    assert r_del.status_code == 200, r_del.text
    assert r_del.json()["ok"] is True


def test_editar_eliminar_gasto_y_registrar_y_conciliar(cliente: TestClient) -> None:
    headers = _headers_direccion()
    bd = _sesion()
    try:
        inst_bs = (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.moneda == MonedaInstrumento.BS.value, InstrumentoFinanciero.activo.is_(True))
            .first()
        )
        gasto = FacturaGastoFiscal(
            rif_proveedor="J-12345678-9",
            razon_social="Proveedor Prueba",
            numero_factura="FAC-999",
            fecha_emision=date.today(),
            categoria="Servicios",
            base_imponible_bs=Decimal("500.00"),
            monto_total_bs=Decimal("500.00"),
            tasa_bcv_fecha=Decimal("50.00"),
            monto_total_usd=Decimal("10.00"),
            monto_pagado_usd=Decimal("10.00"),
            estado="PAGADA",
        )
        bd.add(gasto)
        ext = ExtractoBancario(
            instrumento_id=inst_bs.id,
            fecha=date.today(),
            referencia="COM-555",
            descripcion="Comision bancaria prueba",
            monto_con_signo=Decimal("-250.00"),
            conciliado=False,
        )
        bd.add(ext)
        bd.commit()
        gasto_id, ext_id = gasto.id, ext.id
    finally:
        bd.close()

    r_edit = cliente.patch(
        f"/api/admin/gastos/{gasto_id}",
        headers=headers,
        json={"monto_total_usd": 20.0, "categoria": "Mantenimiento"},
    )
    assert r_edit.status_code == 200, r_edit.text

    r_del = cliente.delete(f"/api/admin/gastos/{gasto_id}", headers=headers)
    assert r_del.status_code == 200, r_del.text

    r_conc = cliente.post(
        f"/api/finanzas/conciliacion/extractos/{ext_id}/registrar-y-conciliar",
        headers=headers,
        json={"tipo_registro": "COMISION_BANCARIA", "descripcion": "Comision POS"},
    )
    assert r_conc.status_code == 200, r_conc.text
    assert r_conc.json()["ok"] is True
