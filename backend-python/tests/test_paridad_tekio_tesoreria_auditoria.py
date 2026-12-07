from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_finanzas import (
    InstrumentoFinanciero,
    MonedaInstrumento,
    Pago,
    TipoDocumentoPago,
    TipoMovimientoPago,
    VentaDetalle,
)
from app.modelos_logistica import Equipo, EstadoEquipo
from app.rutas.lider_ventas import _descripcion_item_venta
from app.seguridad import crear_token_acceso


def _crear_token(rol: RolUsuario, correo: str, nombre: str) -> str:
    bd = SesionLocal()
    try:
        u = bd.query(Usuario).filter(Usuario.correo == correo).first()
        if u is None:
            suc = bd.query(Sucursal).first()
            u = Usuario(
                nombre=nombre,
                correo=correo,
                clave_hash="scrypt$test$hash",
                rol=rol.value,
                sucursal_id=suc.id if suc else None,
                activo=True,
                tiene_acceso=True,
                usuario=nombre,
            )
            bd.add(u)
            bd.commit()
            bd.refresh(u)
        return crear_token_acceso(u)
    finally:
        bd.close()


def test_lider_descripcion_articulo_usa_descripcion() -> None:
    art = CatalogoArticulo(
        sku="SKU-TEST-DESC-01",
        descripcion="Cargador USB-C 65W Original",
        tipo=TipoArticulo.ACCESORIO.value,
        categoria="Cargadores",
        activo=True,
    )
    det = VentaDetalle(articulo=art, cantidad=1)
    nombre, serial, tipo = _descripcion_item_venta(det)
    assert "Cargador USB-C 65W Original" in nombre
    assert serial == "SKU-TEST-DESC-01"
    assert tipo == TipoArticulo.ACCESORIO.value


def test_libro_movimientos_bancos_cajas_y_rbac() -> None:
    with TestClient(app) as cliente:
        token_dir = _crear_token(
            RolUsuario.DIRECCION, "dir_libro_test@alfa.local", "Director Libro Test"
        )
        token_asesora = _crear_token(
            RolUsuario.ASESORA, "asesora_libro_test@alfa.local", "Asesora Libro Test"
        )

        # RBAC: asesora no puede ver el libro de tesorería
        r_forb = cliente.get(
            "/api/finanzas/tesoreria/libro-movimientos",
            headers={"Authorization": f"Bearer {token_asesora}"},
        )
        assert r_forb.status_code == 403

        # Crear movimiento directo de prueba y verificarlo en el libro
        bd = SesionLocal()
        try:
            inst = (
                bd.query(InstrumentoFinanciero)
                .filter(
                    InstrumentoFinanciero.activo.is_(True),
                    InstrumentoFinanciero.moneda == MonedaInstrumento.USD.value,
                )
                .first()
            )
            assert inst is not None
            inst_id = inst.id
            pago = Pago(
                instrumento_id=inst_id,
                fecha=date(2026, 12, 6),
                tipo_movimiento=TipoMovimientoPago.INGRESO.value,
                tipo_documento="INGRESO_DIRECTO",
                monto_moneda_origen=Decimal("77.50"),
                moneda=MonedaInstrumento.USD.value,
                tasa_bcv_dia=Decimal("50.00"),
                tasa_usdt_dia=Decimal("52.00"),
                usd_nominal=Decimal("77.50"),
                usd_real=Decimal("77.50"),
                referencia="REF-LIBRO-ALFA-7750",
                nota="Ingreso de prueba libro bancos y cajas",
                anulado=False,
            )
            bd.add(pago)
            bd.commit()
            pago_id = pago.id
        finally:
            bd.close()

        try:
            r_ok = cliente.get(
                "/api/finanzas/tesoreria/libro-movimientos",
                params={"busqueda": "REF-LIBRO-ALFA-7750", "tipo_movimiento": "INGRESO"},
                headers={"Authorization": f"Bearer {token_dir}"},
            )
            assert r_ok.status_code == 200, r_ok.text
            data = r_ok.json()
            assert len(data["saldos_cuentas"]) >= 1
            assert any(m["id"] == pago_id for m in data["movimientos"])
            assert data["resumen"]["cantidad_entradas"] >= 1
            assert data["resumen"]["total_entradas_usd"] >= 77.50
        finally:
            bd = SesionLocal()
            try:
                p_del = bd.query(Pago).filter(Pago.id == pago_id).first()
                if p_del is not None:
                    bd.delete(p_del)
                    bd.commit()
            finally:
                bd.close()


def test_auditoria_editar_fusionar_y_quitar_serial() -> None:
    import uuid

    suf = uuid.uuid4().hex[:6].upper()
    serial_real = f"SN-ALFA-REAL-{suf}"
    serial_typo = f"SN-ALFA-TYPO-{suf}"
    with TestClient(app) as cliente:
        token_dir = _crear_token(
            RolUsuario.DIRECCION, "dir_aud_edit_test@alfa.local", "Director Aud Edit"
        )
        bd = SesionLocal()
        try:
            suc = bd.query(Sucursal).first()
            assert suc is not None
            suc_id = suc.id
            eq = Equipo(
                serial=serial_real,
                modelo="Dell Latitude 5420",
                configuracion="16GB 512GB",
                ubicacion_id=suc_id,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=Decimal("200.00"),
                costo_final_usd=Decimal("220.00"),
                precio_promo_usd=Decimal("320.00"),
            )
            bd.add(eq)
            bd.commit()
            eq_id = eq.id
        finally:
            bd.close()

        aud_id = None
        try:
            # 1. Crear auditoría abierta
            r_new = cliente.post(
                "/api/logistica/auditoria-inventario",
                json={"sucursal_id": suc_id, "conteo_ciego": False, "observaciones": "Test edit serial"},
                headers={"Authorization": f"Bearer {token_dir}"},
            )
            assert r_new.status_code == 201, r_new.text
            aud_id = r_new.json()["id"]

            # 2. Escanear serial mal tipeado -> crea SOBRANTE
            r_scan = cliente.post(
                f"/api/logistica/auditoria-inventario/{aud_id}/escanear-serial",
                json={"serial": serial_typo},
                headers={"Authorization": f"Bearer {token_dir}"},
            )
            assert r_scan.status_code == 200, r_scan.text
            assert r_scan.json()["resultado"] == "SOBRANTE"

            # Obtener detalle sobrante
            r_det = cliente.get(
                f"/api/logistica/auditoria-inventario/{aud_id}",
                headers={"Authorization": f"Bearer {token_dir}"},
            )
            assert r_det.status_code == 200
            detalles = r_det.json()["detalles"]
            det_sobrante = next(d for d in detalles if d["serial"] == serial_typo)

            # 3. Corregir serial sobrante al serial real -> debe fusionarse y confirmar el esperado
            r_patch = cliente.patch(
                f"/api/logistica/auditoria-inventario/{aud_id}/detalles/{det_sobrante['id']}",
                json={"serial": serial_real, "observacion": "Tipeo corregido"},
                headers={"Authorization": f"Bearer {token_dir}"},
            )
            assert r_patch.status_code == 200, r_patch.text
            assert r_patch.json().get("fusionado") is True

            # 4. Reiniciar ítem esperado a PENDIENTE con DELETE
            det_esperado_id = r_patch.json()["detalle_id"]
            r_del = cliente.delete(
                f"/api/logistica/auditoria-inventario/{aud_id}/detalles/{det_esperado_id}",
                headers={"Authorization": f"Bearer {token_dir}"},
            )
            assert r_del.status_code == 200, r_del.text
            assert r_del.json()["eliminado"] is False
        finally:
            bd = SesionLocal()
            try:
                if aud_id is not None:
                    from app.modelos_logistica import AuditoriaInventario, AuditoriaInventarioDetalle

                    bd.query(AuditoriaInventarioDetalle).filter(
                        AuditoriaInventarioDetalle.auditoria_id == aud_id
                    ).delete()
                    aud_obj = bd.query(AuditoriaInventario).filter(AuditoriaInventario.id == aud_id).first()
                    if aud_obj is not None:
                        bd.delete(aud_obj)
                    bd.flush()
                eq_obj = bd.query(Equipo).filter(Equipo.id == eq_id).first()
                if eq_obj is not None:
                    bd.delete(eq_obj)
                bd.commit()
            finally:
                bd.close()
