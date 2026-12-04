from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import CatalogoArticulo, CatalogoPrecio, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_admin import AuditLog
from app.modelos_logistica import MovimientoInventario, TipoMovimientoInventario
from app.seguridad import crear_token_acceso, generar_hash_clave


def test_ver_editar_y_trasladar_componentes_y_accesorios(tmp_path):
    db_file = tmp_path / "test_comp_inv_traslado_alfa.db"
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
        with TestingSessionLocal() as bd:
            almacen = Sucursal(nombre="Bodega Alfa", estado="ACTIVA")
            tienda = Sucursal(nombre="Alfa Chacaíto", estado="ACTIVA")
            bd.add_all([almacen, tienda])
            bd.flush()

            user_edit = Usuario(
                nombre="Operador Inventario Alfa",
                usuario="operador_comp_alfa",
                correo="operador_comp@alfaimportaciones.com",
                clave_hash=generar_hash_clave("Alfa2026!"),
                rol=RolUsuario.TECNICO.value,
                sucursal_id=almacen.id,
                tiene_acceso=True,
                activo=True,
                permisos_personalizados=[
                    "inventario_equipos",
                    "inventario_equipos:editar",
                    "traslados",
                    "traslados:editar",
                ],
            )
            receptor = Usuario(
                nombre="Asesora Tienda Alfa",
                usuario="asesora_comp_alfa",
                correo="asesora_comp@alfaimportaciones.com",
                clave_hash=generar_hash_clave("Alfa2026!"),
                rol=RolUsuario.ASESORA.value,
                sucursal_id=tienda.id,
                tiene_acceso=True,
                activo=True,
            )
            bd.add_all([user_edit, receptor])
            bd.flush()

            cargador = CatalogoArticulo(
                sku="AC-CARG-65W-USBC",
                descripcion="Cargador USB-C 65W Original",
                tipo=TipoArticulo.ACCESORIO.value,
                categoria="Accesorios",
                activo=True,
            )
            bd.add(cargador)
            bd.flush()

            bd.add(
                CatalogoPrecio(
                    articulo_id=cargador.id,
                    precio_promo_usd=Decimal("25.00"),
                    costo_referencia_usd=Decimal("12.00"),
                    fecha_vigencia=date.today(),
                )
            )
            bd.flush()

            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                    articulo_id=cargador.id,
                    equipo_id=None,
                    sucursal_id=almacen.id,
                    cantidad=10,
                    costo_unitario_usd=Decimal("12.00"),
                    documento_ref="CMP-0001",
                    motivo="Ingreso inicial cargadores",
                    usuario_id=user_edit.id,
                )
            )
            bd.commit()

            alm_id = almacen.id
            tie_id = tienda.id
            art_id = cargador.id
            tok_edit = crear_token_acceso(user_edit)
            tok_rec = crear_token_acceso(receptor)

        cliente = TestClient(app)
        h_edit = {"Authorization": f"Bearer {tok_edit}"}
        h_rec = {"Authorization": f"Bearer {tok_rec}"}

        # 1. Consultar Kardex enriquecido con filtros
        r_kar = cliente.get(
            f"/api/logistica/inventario/kardex?sucursal_id={alm_id}&tipo=ACCESORIO&busqueda=65W",
            headers=h_edit,
        )
        assert r_kar.status_code == 200, r_kar.text
        saldos = r_kar.json()["saldos"]
        assert len(saldos) == 1
        assert saldos[0]["sku"] == "AC-CARG-65W-USBC"
        assert saldos[0]["tipo"] == "ACCESORIO"
        assert saldos[0]["categoria"] == "Accesorios"
        assert saldos[0]["precio_promo_usd"] == 25.0
        assert saldos[0]["stock_actual"] == 10
        assert "costo_referencia_usd" not in saldos[0]

        # 2. Editar stock directamente con permiso inventario_equipos:editar (10 -> 15)
        r_stk = cliente.patch(
            "/api/logistica/inventario/componentes/stock",
            headers=h_edit,
            json={
                "articulo_id": art_id,
                "sucursal_id": alm_id,
                "nuevo_stock": 15,
                "motivo": "Conteo físico semanal",
            },
        )
        assert r_stk.status_code == 200, r_stk.text
        assert r_stk.json()["stock_actual"] == 15
        assert r_stk.json()["delta"] == 5

        with TestingSessionLocal() as bd_chk:
            audit = (
                bd_chk.query(AuditLog)
                .filter(AuditLog.accion == "EDITAR_STOCK_COMPONENTE")
                .first()
            )
            assert audit is not None
            assert audit.modulo == "INVENTARIO"

        # 3. Trasladar 4 cargadores de Bodega a Tienda
        r_trs = cliente.post(
            "/api/logistica/traslados",
            headers=h_edit,
            json={
                "origen_id": alm_id,
                "destino_id": tie_id,
                "equipos_ids": [],
                "componentes": [{"articulo_id": art_id, "cantidad": 4}],
                "nota": "Reposición cargadores tienda",
            },
        )
        assert r_trs.status_code == 201, r_trs.text
        body_trs = r_trs.json()
        trs_id = body_trs["id"]
        assert body_trs["componentes_en_transito"] == 4
        assert body_trs["equipos_en_transito"] == 0
        assert body_trs["origen"] == "Bodega Alfa"
        assert body_trs["destino"] == "Alfa Chacaíto"
        assert len(body_trs["detalles"]) == 1
        assert body_trs["detalles"][0]["sku"] == "AC-CARG-65W-USBC"
        assert body_trs["detalles"][0]["descripcion"] == "Cargador USB-C 65W Original"
        assert body_trs["detalles"][0]["tipo_articulo"] == "ACCESORIO"
        assert body_trs["detalles"][0]["cantidad"] == 4

        # 3b. Descargar Nota de Despacho PDF oficial con membrete Alfa
        r_pdf = cliente.get(f"/api/logistica/traslados/{trs_id}/pdf", headers=h_edit)
        assert r_pdf.status_code == 200, r_pdf.text
        assert r_pdf.headers["content-type"].startswith("application/pdf")
        assert r_pdf.content.startswith(b"%PDF")
        assert len(r_pdf.content) > 500

        # Verificar que listar traslados incluye descripción y tipo_articulo
        r_list = cliente.get("/api/logistica/traslados", headers=h_edit)
        assert r_list.status_code == 200
        det = r_list.json()[0]["detalles"][0]
        assert det["descripcion"] == "Cargador USB-C 65W Original"
        assert det["tipo_articulo"] == "ACCESORIO"

        # 4. Confirmar recepción en Tienda -> Bodega queda en 11 y Tienda en 4
        r_conf = cliente.post(
            f"/api/logistica/traslados/{trs_id}/confirmar",
            headers=h_rec,
            json={"nota_recepcion": "Recibidos 4 cargadores"},
        )
        assert r_conf.status_code == 200, r_conf.text

        r_alm = cliente.get(f"/api/logistica/inventario/kardex?sucursal_id={alm_id}", headers=h_edit)
        r_tie = cliente.get(f"/api/logistica/inventario/kardex?sucursal_id={tie_id}", headers=h_rec)
        assert r_alm.json()["saldos"][0]["stock_actual"] == 11
        assert r_tie.json()["saldos"][0]["stock_actual"] == 4
    finally:
        app.dependency_overrides.pop(obtener_bd, None)
        engine.dispose()
