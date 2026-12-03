from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_admin import AuditLog
from app.seguridad import crear_token_acceso, generar_hash_clave


def test_cierre_diario_impide_duplicados_y_permite_eliminar_a_direccion(tmp_path):
    db_file = tmp_path / "test_cierre_diario_unico.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_cierres_diarios_fecha_sucursal "
                "ON cierres_diarios (fecha, COALESCE(sucursal_id, -1))"
            )
        )

    def override_bd():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[obtener_bd] = override_bd
    try:
        with TestingSessionLocal() as bd:
            suc = Sucursal(nombre="Alfa Local T38", estado="ACTIVA")
            bd.add(suc)
            bd.flush()

            dir_u = Usuario(
                nombre="Ruben Direccion",
                usuario="ruben_dir_cierre",
                correo="ruben_cierre@alfa.com",
                clave_hash=generar_hash_clave("Dir2026!"),
                rol=RolUsuario.DIRECCION.value,
                sucursal_id=suc.id,
                tiene_acceso=True,
                activo=True,
            )
            encargado = Usuario(
                nombre="Carlos Encargado",
                usuario="carlos_enc_cierre",
                correo="carlos_cierre@alfa.com",
                clave_hash=generar_hash_clave("Enc2026!"),
                rol=RolUsuario.ENCARGADO_TIENDA.value,
                sucursal_id=suc.id,
                tiene_acceso=True,
                activo=True,
            )
            bd.add_all([dir_u, encargado])
            bd.commit()
            suc_id = suc.id
            enc_id = encargado.id
            tok_dir = crear_token_acceso(dir_u)
            tok_enc = crear_token_acceso(encargado)

        cliente = TestClient(app)
        h_dir = {"Authorization": f"Bearer {tok_dir}"}
        h_enc = {"Authorization": f"Bearer {tok_enc}"}
        hoy = date.today().isoformat()

        # 1. Primer cierre diario del Encargado -> 201 Created
        r1 = cliente.post(
            "/api/cierre-diario/cerrar",
            headers=h_enc,
            json={
                "fecha": hoy,
                "sucursal_id": suc_id,
                "encargado_tienda_id": enc_id,
                "observaciones": "Primer cierre del día",
            },
        )
        assert r1.status_code == 201, r1.text
        cierre_id = r1.json()["id"]

        # 2. Segundo intento misma fecha y sucursal (Encargado y Dirección) -> 409 Conflict
        r2 = cliente.post(
            "/api/cierre-diario/cerrar",
            headers=h_enc,
            json={
                "fecha": hoy,
                "sucursal_id": suc_id,
                "encargado_tienda_id": enc_id,
                "observaciones": "Intento duplicado encargado",
            },
        )
        assert r2.status_code == 409, r2.text

        r2_dir = cliente.post(
            "/api/cierre-diario/cerrar",
            headers=h_dir,
            json={
                "fecha": hoy,
                "sucursal_id": suc_id,
                "encargado_tienda_id": enc_id,
                "observaciones": "Intento duplicado dirección",
            },
        )
        assert r2_dir.status_code == 409, r2_dir.text

        # 3. No-DIRECCION no puede eliminar el cierre -> 403 Forbidden
        r_del_forb = cliente.delete(f"/api/cierre-diario/{cierre_id}", headers=h_enc)
        assert r_del_forb.status_code == 403, r_del_forb.text

        # 4. DIRECCION sí puede eliminar el cierre -> 200 OK y registra auditoría
        r_del_ok = cliente.delete(f"/api/cierre-diario/{cierre_id}", headers=h_dir)
        assert r_del_ok.status_code == 200, r_del_ok.text
        assert r_del_ok.json()["ok"] is True

        with TestingSessionLocal() as bd:
            audit = (
                bd.query(AuditLog)
                .filter(
                    AuditLog.accion == "ELIMINAR_CIERRE_DIARIO",
                    AuditLog.entidad_id == f"CIERRE-{cierre_id}",
                )
                .first()
            )
            assert audit is not None
    finally:
        app.dependency_overrides.pop(obtener_bd, None)
        engine.dispose()
