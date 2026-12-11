"""Tests de blindaje anti-sobrescritura de modelo/marca y 2 modos de etiqueta (recepcion y final) en Alfa."""
from __future__ import annotations

import uuid
from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_admin import AuditLog
from app.modelos_logistica import Equipo
from app.seguridad import crear_token_acceso


def _headers_direccion(bd) -> dict[str, str]:
    u = bd.query(Usuario).filter(Usuario.rol == RolUsuario.DIRECCION.value).first()
    assert u is not None
    return {"Authorization": f"Bearer {crear_token_acceso(u)}"}


def test_blindaje_modelo_y_dos_modos_etiqueta_alfa() -> None:
    with TestClient(app) as client:
        bd = SesionLocal()
        try:
            headers = _headers_direccion(bd)
            suc = bd.query(Sucursal).first()
            assert suc is not None

            serial_unico = f"SN-T495-{uuid.uuid4().hex[:8].upper()}"
            eq = Equipo(
                serial=serial_unico,
                marca="Lenovo",
                modelo="Lenovo ThinkPad T495",
                procesador="Ryzen 5 Pro 3500U",
                ram_detectada="",
                disco_detectado="",
                ubicacion_id=suc.id,
                estado="POR_PREPARAR",
            )
            bd.add(eq)
            bd.commit()
            bd.refresh(eq)

            # 1. Sin confirmar_cambio_modelo, intentar cambiar modelo mientras se actualiza RAM/SSD NO altera el modelo real
            r_prot = client.patch(
                f"/api/inventario/equipos/{eq.id}/ficha-tecnica",
                headers=headers,
                json={
                    "marca": "HP",
                    "modelo": "HP EliteBook 840 G5",
                    "ram": "16GB DDR4",
                    "almacenamiento": "512GB NVMe",
                },
            )
            assert r_prot.status_code == 200, r_prot.text
            bd.expire_all()
            eq_ref = bd.query(Equipo).filter(Equipo.id == eq.id).first()
            assert eq_ref is not None
            assert eq_ref.marca == "Lenovo"
            assert eq_ref.modelo == "Lenovo ThinkPad T495"
            assert eq_ref.ram_detectada == "16GB DDR4"
            assert eq_ref.disco_detectado == "512GB NVMe"

            # 2. Con confirmar_cambio_modelo=True, permite corregir el modelo y deja auditoría CAMBIO_MODELO_EQUIPO
            r_conf = client.patch(
                f"/api/inventario/equipos/{eq.id}/ficha-tecnica",
                headers=headers,
                json={
                    "modelo": "Lenovo ThinkPad T495s",
                    "confirmar_cambio_modelo": True,
                },
            )
            assert r_conf.status_code == 200, r_conf.text
            bd.expire_all()
            eq_ref2 = bd.query(Equipo).filter(Equipo.id == eq.id).first()
            assert eq_ref2 is not None
            assert eq_ref2.modelo == "Lenovo ThinkPad T495s"
            audit = (
                bd.query(AuditLog)
                .filter(
                    AuditLog.accion == "CAMBIO_MODELO_EQUIPO",
                    AuditLog.entidad_id == str(eq.id),
                )
                .first()
            )
            assert audit is not None

            # 3. Diagnóstico de modelos solo para DIRECCION
            r_diag = client.get("/api/inventario/equipos/diagnostico-modelos", headers=headers)
            assert r_diag.status_code == 200, r_diag.text
            assert "total_eventos_cambio_modelo" in r_diag.json()

            # 4. Etiqueta de Recepción 50x30mm y Etiqueta Final 50x30mm + Carta
            r_rec = client.get(
                f"/api/inventario/equipos/{eq.id}/etiqueta-pdf?formato=termica&tipo=recepcion",
                headers=headers,
            )
            assert r_rec.status_code == 200
            assert r_rec.content.startswith(b"%PDF")
            assert r_rec.headers.get("x-etiqueta-tipo") == "recepcion"
            v1 = int(r_rec.headers.get("x-etiqueta-version") or "0")

            r_fin = client.get(
                f"/api/inventario/equipos/{eq.id}/etiqueta-pdf?formato=termica&tipo=final",
                headers=headers,
            )
            assert r_fin.status_code == 200
            assert r_fin.content.startswith(b"%PDF")
            assert r_fin.headers.get("x-etiqueta-tipo") == "final"
            v2 = int(r_fin.headers.get("x-etiqueta-version") or "0")
            assert v2 == v1 + 1

            r_carta = client.get(
                f"/api/inventario/equipos/{eq.id}/etiqueta-pdf?formato=carta&tipo=final",
                headers=headers,
            )
            assert r_carta.status_code == 200
            assert r_carta.content.startswith(b"%PDF")
        finally:
            bd.close()
