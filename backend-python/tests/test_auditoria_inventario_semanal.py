from __future__ import annotations

import io
from datetime import date, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import CatalogoArticulo, CatalogoPrecio, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_finanzas import EstadoVenta, Venta, VentaDetalle
from app.modelos_logistica import Equipo, EstadoEquipo, MovimientoInventario, TipoMovimientoInventario
from app.seguridad import crear_token_acceso, generar_hash_clave


def test_auditoria_semanal_conteo_ciego_aging_pareto_pdf_y_excel(tmp_path):
    db_file = tmp_path / "test_auditoria_semanal_alfa.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_bd():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[obtener_bd] = override_bd
    try:
        hoy = date.today()
        with TestingSessionLocal() as bd:
            suc = Sucursal(nombre="Alfa Local T38", estado="ACTIVA")
            bd.add(suc)
            bd.flush()

            dir_u = Usuario(
                nombre="Ruben Direccion",
                usuario="ruben_aud_inv",
                correo="ruben_aud_inv@alfaimportaciones.com",
                clave_hash=generar_hash_clave("Dir2026!"),
                rol=RolUsuario.DIRECCION.value,
                sucursal_id=suc.id,
                tiene_acceso=True,
                activo=True,
            )
            enc_u = Usuario(
                nombre="Encargado T38",
                usuario="enc_aud_inv",
                correo="enc_aud_inv@alfaimportaciones.com",
                clave_hash=generar_hash_clave("Enc2026!"),
                rol=RolUsuario.ENCARGADO_TIENDA.value,
                sucursal_id=suc.id,
                tiene_acceso=True,
                activo=True,
            )
            bd.add_all([dir_u, enc_u])
            bd.flush()

            art_lap = CatalogoArticulo(
                sku="LEN-T14-I5-16-256",
                descripcion="Lenovo ThinkPad T14 i5 16GB 256GB",
                tipo=TipoArticulo.EQUIPO.value,
                categoria="Laptop",
                activo=True,
            )
            art_carg = CatalogoArticulo(
                sku="AC-CARG-65W",
                descripcion="Cargador USB-C 65W",
                tipo=TipoArticulo.ACCESORIO.value,
                categoria="Accesorios",
                activo=True,
            )
            bd.add_all([art_lap, art_carg])
            bd.flush()

            bd.add_all([
                CatalogoPrecio(
                    articulo_id=art_lap.id,
                    precio_promo_usd=Decimal("320.00"),
                    costo_referencia_usd=Decimal("180.00"),
                    fecha_vigencia=hoy,
                ),
                CatalogoPrecio(
                    articulo_id=art_carg.id,
                    precio_promo_usd=Decimal("25.00"),
                    costo_referencia_usd=Decimal("10.00"),
                    fecha_vigencia=hoy,
                ),
            ])
            bd.flush()

            eq_nuevo = Equipo(
                serial="SN-NEW-001",
                articulo_id=art_lap.id,
                modelo="ThinkPad T14",
                configuracion="i5 16GB 256GB",
                categoria="Laptop",
                ubicacion_id=suc.id,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=Decimal("180.00"),
                costo_final_usd=Decimal("180.00"),
                precio_promo_usd=Decimal("320.00"),
                fecha_recepcion=hoy - timedelta(days=10),
            )
            eq_viejo = Equipo(
                serial="SN-OLD-095",
                articulo_id=art_lap.id,
                modelo="ThinkPad T14 Viejo",
                configuracion="i5 8GB 256GB",
                categoria="Laptop",
                ubicacion_id=suc.id,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=Decimal("170.00"),
                costo_final_usd=Decimal("170.00"),
                precio_promo_usd=Decimal("300.00"),
                fecha_recepcion=hoy - timedelta(days=95),
            )
            bd.add_all([eq_nuevo, eq_viejo])
            bd.flush()

            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                    articulo_id=art_carg.id,
                    equipo_id=None,
                    sucursal_id=suc.id,
                    cantidad=10,
                    costo_unitario_usd=Decimal("10.00"),
                    documento_ref="ING-001",
                    motivo="Stock inicial cargadores",
                    usuario_id=dir_u.id,
                )
            )

            # Venta para Pareto 80/20
            v = Venta(
                numero_venta="VTA-AUD-001",
                fecha=hoy,
                sucursal_id=suc.id,
                creado_por_id=dir_u.id,
                total_promo_usd=Decimal("345.00"),
                total_regular_usd=Decimal("414.00"),
                tasa_bcv_snapshot=Decimal("100.00"),
                recargo_porcentaje_snapshot=Decimal("20.00"),
                estado=EstadoVenta.CUADRADA.value,
            )
            bd.add(v)
            bd.flush()
            bd.add_all([
                VentaDetalle(
                    venta_id=v.id,
                    articulo_id=art_lap.id,
                    descripcion="Lenovo ThinkPad T14 i5 16GB 256GB",
                    cantidad=1,
                    precio_promo_usd=Decimal("320.00"),
                    precio_regular_usd=Decimal("384.00"),
                ),
                VentaDetalle(
                    venta_id=v.id,
                    articulo_id=art_carg.id,
                    descripcion="Cargador USB-C 65W",
                    cantidad=1,
                    precio_promo_usd=Decimal("25.00"),
                    precio_regular_usd=Decimal("30.00"),
                ),
            ])
            bd.commit()

            suc_id = suc.id
            tok_dir = crear_token_acceso(dir_u)
            tok_enc = crear_token_acceso(enc_u)

        cliente = TestClient(app)
        h_dir = {"Authorization": f"Bearer {tok_dir}"}
        h_enc = {"Authorization": f"Bearer {tok_enc}"}

        # 1. Abrir auditoría semanal con conteo ciego
        r_open = cliente.post(
            "/api/logistica/auditoria-inventario",
            headers=h_dir,
            json={"sucursal_id": suc_id, "conteo_ciego": True, "observaciones": "Auditoría semanal"},
        )
        assert r_open.status_code == 201, r_open.text
        aud_id = r_open.json()["id"]
        assert r_open.json()["resumen"]["total_items"] == 3  # 2 equipos + 1 SKU cargador

        # 2. Encargado en modo ciego NO ve cantidad_teorica ni costos
        r_enc = cliente.get(f"/api/logistica/auditoria-inventario/{aud_id}", headers=h_enc)
        assert r_enc.status_code == 200
        assert r_enc.json()["modo_ciego_activo"] is True
        assert all(d["cantidad_teorica"] is None for d in r_enc.json()["detalles"])
        assert all("costo_unitario_usd" not in d for d in r_enc.json()["detalles"])

        # 3. Escaneo de serial existente (CONFIRMADO) y uno desconocido (SOBRANTE)
        r_scan1 = cliente.post(
            f"/api/logistica/auditoria-inventario/{aud_id}/escanear-serial",
            headers=h_enc,
            json={"serial": "SN-NEW-001"},
        )
        assert r_scan1.status_code == 200
        assert r_scan1.json()["resultado"] == "CONFIRMADO"

        r_scan2 = cliente.post(
            f"/api/logistica/auditoria-inventario/{aud_id}/escanear-serial",
            headers=h_enc,
            json={"serial": "SN-EXTRA-999"},
        )
        assert r_scan2.status_code == 200
        assert r_scan2.json()["resultado"] == "SOBRANTE"

        # 4. Conteo de cargadores: físico 8 vs teórico 10 -> FALTANTE (-2)
        det_carg = next(d for d in r_open.json()["detalles"] if d["sku"] == "AC-CARG-65W")
        r_cnt = cliente.patch(
            f"/api/logistica/auditoria-inventario/{aud_id}/conteo",
            headers=h_enc,
            json={"items": [{"detalle_id": det_carg["id"], "cantidad_contada": 8, "observacion": "Faltan 2"}]},
        )
        assert r_cnt.status_code == 200

        # 5. Cerrar con aplicar_ajustes=True (solo Dirección/Admin)
        r_close = cliente.post(
            f"/api/logistica/auditoria-inventario/{aud_id}/cerrar",
            headers=h_dir,
            json={"aplicar_ajustes": True, "observaciones": "Cuadre cerrado"},
        )
        assert r_close.status_code == 200, r_close.text
        assert r_close.json()["estado"] == "CERRADA"
        assert r_close.json()["ajustes_aplicados"] == 1

        # Verificar que el stock del cargador quedó ajustado a 8
        r_kar = cliente.get(f"/api/logistica/inventario/kardex?sucursal_id={suc_id}", headers=h_dir)
        assert r_kar.status_code == 200
        assert r_kar.json()["saldos"][0]["stock_actual"] == 8

        # 6. Aging: 1 equipo en 0_30 y 1 equipo en MAS_90 (+90 días)
        r_ag = cliente.get(f"/api/logistica/auditoria-inventario/analisis/antiguedad?sucursal_id={suc_id}", headers=h_dir)
        assert r_ag.status_code == 200
        assert r_ag.json()["equipos_mas_90_dias"] == 1
        assert r_ag.json()["capital_inmovilizado_90_mas_usd"] == 170.0

        # 7. Pareto 80/20: Laptop es Clase A (~92.8%)
        r_par = cliente.get(f"/api/logistica/auditoria-inventario/analisis/pareto?sucursal_id={suc_id}", headers=h_dir)
        assert r_par.status_code == 200
        assert r_par.json()["ranking"][0]["clase_abc"] == "A"
        assert r_par.json()["ranking"][0]["sku"] == "LEN-T14-I5-16-256"

        # 8. PDF con membrete Alfa y Excel 5 hojas
        r_pdf = cliente.get(f"/api/logistica/auditoria-inventario/{aud_id}/pdf", headers=h_dir)
        assert r_pdf.status_code == 200
        assert r_pdf.headers["content-type"].startswith("application/pdf")

        r_xlsx = cliente.get(f"/api/logistica/auditoria-inventario/{aud_id}/excel", headers=h_dir)
        assert r_xlsx.status_code == 200
        wb = load_workbook(io.BytesIO(r_xlsx.content))
        assert len(wb.sheetnames) == 5
    finally:
        app.dependency_overrides.pop(obtener_bd, None)
        engine.dispose()
