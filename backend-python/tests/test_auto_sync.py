"""Pruebas para el marcador global de sincronización automática (/api/sistema/sync-version)."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def test_sync_version_incrementa_en_mutaciones_y_no_en_lecturas() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_auto_sync.db"
        os.environ["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"

        import app.base_datos as bd_mod
        import app.main as main_mod
        from app.base_datos import Base, obtener_bd
        from app.modelos import RolUsuario, Sucursal, Usuario
        from app.seguridad import crear_token_acceso

        engine = create_engine(
            os.environ["DATABASE_URL"],
            connect_args={"check_same_thread": False},
        )
        TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)

        # Apuntar el motor global temporalmente a SQLite de prueba
        motor_orig = main_mod.motor
        bd_motor_orig = bd_mod.motor
        main_mod.motor = engine
        bd_mod.motor = engine
        Base.metadata.create_all(bind=engine)
        main_mod.asegurar_columnas_compatibles()

        def _override_bd():
            db = TestingSession()
            try:
                yield db
            finally:
                db.close()

        main_mod.app.dependency_overrides[obtener_bd] = _override_bd
        try:
            with TestingSession() as db:
                suc = Sucursal(nombre="Alfa Central")
                db.add(suc)
                db.flush()
                u = Usuario(
                    nombre="Admin Sync",
                    usuario="adminsync",
                    correo="adminsync@alfa.local",
                    clave_hash="hash_prueba",
                    rol=RolUsuario.DIRECCION.value,
                    sucursal_id=suc.id,
                    activo=True,
                    tiene_acceso=True,
                )
                db.add(u)
                db.commit()
                token = crear_token_acceso(u)

            cliente = TestClient(main_mod.app)
            headers = {"Authorization": f"Bearer {token}"}

            r0 = cliente.get("/api/sistema/sync-version")
            assert r0.status_code == 200
            assert "no-store" in r0.headers.get("cache-control", "").lower()
            v0 = r0.json()["version"]

            # Una lectura GET no debe incrementar la versión
            r_get = cliente.get("/api/catalogo", headers=headers)
            assert r_get.status_code == 200
            v_after_get = cliente.get("/api/sistema/sync-version").json()["version"]
            assert v_after_get == v0

            # Una mutación POST exitosa sí debe incrementar la versión
            r_post = cliente.post(
                "/api/catalogo",
                headers=headers,
                json={
                    "sku": "SYNC-TEST-01",
                    "tipo": "COMPONENTE",
                    "categoria": "Cargadores",
                    "descripcion": "Cargador Prueba Sync",
                    "costo_referencia_usd": 10.0,
                    "precio_promo_usd": 20.0,
                    "stock_minimo": 2,
                },
            )
            assert r_post.status_code in (200, 201), r_post.text

            r1 = cliente.get("/api/sistema/sync-version")
            assert r1.status_code == 200
            datos1 = r1.json()
            assert datos1["version"] == v0 + 1
            assert "catalogo" in datos1["ultimo_modulo"]
        finally:
            main_mod.app.dependency_overrides.clear()
            main_mod.motor = motor_orig
            bd_mod.motor = bd_motor_orig
            engine.dispose()
