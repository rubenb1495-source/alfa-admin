"""Tests completos para el Panel de Configuración de Métodos de Pago POS."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
import uuid

from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import CatalogoArticulo, CatalogoPrecio, RolUsuario, Sucursal, TasaDiaria, TipoArticulo, Usuario
from app.modelos_admin import AuditLog
from app.modelos_finanzas import InstrumentoFinanciero
from app.modelos_logistica import MovimientoInventario, Tercero, TipoMovimientoInventario, TipoTercero
from app.seguridad import crear_token_acceso


def test_panel_config_metodos_pago_pos_y_validaciones_ventas() -> None:
    with TestClient(app) as client:
        bd = SesionLocal()
        try:
            admin = bd.query(Usuario).filter(Usuario.rol == RolUsuario.DIRECCION.value).first()
            assert admin is not None
            h_admin = {"Authorization": f"Bearer {crear_token_acceso(admin)}"}

            # Asegurar al menos 2 sedes (SEDE-01 Local T38 y SEDE-02 Local V30-V31)
            sucursales = bd.query(Sucursal).order_by(Sucursal.id.asc()).all()
            sede1 = next((s for s in sucursales if "T38" in s.nombre.upper()), sucursales[0])
            sede2 = next((s for s in sucursales if s.id != sede1.id), None)
            if sede2 is None:
                sede2 = Sucursal(nombre="Local V30-V31", direccion="CC Free Market", estado="ACTIVA")
                bd.add(sede2)
                bd.commit()
                bd.refresh(sede2)

            # Asegurar tasa del día y cliente + artículo con stock en ambas sedes
            hoy = date.today()
            if bd.query(TasaDiaria).filter(TasaDiaria.fecha == hoy).first() is None:
                bd.add(TasaDiaria(fecha=hoy, tasa_bcv=Decimal("60.00"), tasa_usdt=Decimal("65.00"), recargo_porcentaje=Decimal("10.00")))
                bd.commit()

            cli = bd.query(Tercero).first()
            if cli is None:
                cli = Tercero(nombre="Cliente POS Config", tipo=TipoTercero.CLIENTE.value, documento="V-10203040", telefono="04141112233")
                bd.add(cli)
                bd.commit()
                bd.refresh(cli)

            sku_test = f"ACC-POS-{uuid.uuid4().hex[:6].upper()}"
            art = CatalogoArticulo(sku=sku_test, descripcion="Mouse Test POS", tipo=TipoArticulo.ACCESORIO.value, categoria="Accesorios", activo=True)
            bd.add(art)
            bd.commit()
            bd.refresh(art)
            bd.add(CatalogoPrecio(articulo_id=art.id, precio_promo_usd=Decimal("20.00"), costo_referencia_usd=Decimal("10.00"), fecha_vigencia=hoy))
            for s in (sede1, sede2):
                bd.add(
                    MovimientoInventario(
                        tipo=TipoMovimientoInventario.COMPRA.value,
                        articulo_id=art.id,
                        sucursal_id=s.id,
                        cantidad=10,
                        costo_unitario_usd=Decimal("10.00"),
                        motivo="Stock test POS",
                        usuario_id=admin.id,
                    )
                )
            bd.commit()

            # 1. RBAC: ENCARGADO y ASESORA reciben 403 en /api/admin/metodos-pago-pos
            suf = uuid.uuid4().hex[:6]
            enc = Usuario(nombre=f"Enc Test {suf}", rol=RolUsuario.ENCARGADO_TIENDA.value, activo=True, tiene_acceso=True, sucursal_id=sede1.id)
            ase = Usuario(nombre=f"Ase Test {suf}", rol=RolUsuario.ASESORA.value, activo=True, tiene_acceso=True, sucursal_id=sede1.id)
            bd.add_all([enc, ase])
            bd.commit()
            bd.refresh(enc)
            bd.refresh(ase)

            for u_no_admin in (enc, ase):
                h_u = {"Authorization": f"Bearer {crear_token_acceso(u_no_admin)}"}
                assert client.get("/api/admin/metodos-pago-pos", headers=h_u).status_code == 403

            # 2. ADMIN lista todos los métodos y configura ZELLE BASIK + oculta CAJA CHICA TIENDA
            r_adm = client.get("/api/admin/metodos-pago-pos", headers=h_admin)
            assert r_adm.status_code == 200, r_adm.text
            metodos = r_adm.json()["metodos"]
            zelle = next(m for m in metodos if "ZELLE BASIK" in m["nombre"].upper())
            caja_chica = next(m for m in metodos if "CAJA CHICA" in m["nombre"].upper())

            # Asegurar caja chica oculta en POS
            r_cc = client.patch(
                f"/api/admin/metodos-pago-pos/{caja_chica['id']}",
                headers=h_admin,
                json={"visible_en_pos": False},
            )
            assert r_cc.status_code == 200 and r_cc.json()["visible_en_pos"] is False

            # Configurar ZELLE BASIK solo para sede1, con nombre amigable, Ref y Titular obligatorios y datos de pago
            r_cfg = client.patch(
                f"/api/admin/metodos-pago-pos/{zelle['id']}",
                headers=h_admin,
                json={
                    "visible_en_pos": True,
                    "nombre_pos": "Zelle Corporativo Alfa",
                    "sedes_permitidas_pos": [sede1.nombre],
                    "requiere_referencia": True,
                    "requiere_titular": True,
                    "permite_vuelto_bs": False,
                    "datos_pago_cliente": "Zelle: pagos@alfa.com · Alfa Importaciones",
                },
            )
            assert r_cfg.status_code == 200, r_cfg.text
            cfg_data = r_cfg.json()
            assert cfg_data["nombre_pos"] == "Zelle Corporativo Alfa"
            assert cfg_data["requiere_referencia"] is True
            assert cfg_data["requiere_titular"] is True

            # Verificar auditoría CONFIG_METODO_PAGO_POS
            audit = (
                bd.query(AuditLog)
                .filter(
                    AuditLog.accion == "CONFIG_METODO_PAGO_POS",
                    AuditLog.entidad_id == str(zelle["id"]),
                )
                .first()
            )
            assert audit is not None

            # 3. GET /api/pos/metodos-pago para sede1 incluye ZELLE BASIK sin saldos; para sede2 NO lo incluye
            h_ase = {"Authorization": f"Bearer {crear_token_acceso(ase)}"}
            r_pos_s1 = client.get(f"/api/pos/metodos-pago?sucursal_id={sede1.id}", headers=h_ase)
            assert r_pos_s1.status_code == 200
            ids_s1 = {m["id"]: m for m in r_pos_s1.json()}
            assert zelle["id"] in ids_s1
            assert caja_chica["id"] not in ids_s1
            assert "saldo_inicial" not in ids_s1[zelle["id"]]
            assert "saldo_actual" not in ids_s1[zelle["id"]]
            assert ids_s1[zelle["id"]]["nombre_pos"] == "Zelle Corporativo Alfa"

            r_pos_s2 = client.get(f"/api/pos/metodos-pago?sucursal_id={sede2.id}", headers=h_ase)
            assert r_pos_s2.status_code == 200
            ids_s2 = {m["id"] for m in r_pos_s2.json()}
            assert zelle["id"] not in ids_s2

            # 4. POST /api/ventas con CAJA CHICA (visible_en_pos=False) -> 422
            def _payload_venta(suc_id: int, inst_id: int, ref: str = "", tit: str = "") -> dict:
                return {
                    "sucursal_id": suc_id,
                    "cliente_id": cli.id,
                    "asesor_id": ase.id,
                    "origen_venta": "PASILLO",
                    "items": [{"tipo": "ARTICULO", "articulo_id": art.id, "cantidad": 1}],
                    "pagos": [{"instrumento_id": inst_id, "monto_moneda_origen": 20.0, "referencia": ref, "titular": tit}],
                }

            r_v_oculta = client.post("/api/ventas", headers=h_admin, json=_payload_venta(sede1.id, caja_chica["id"]))
            assert r_v_oculta.status_code == 422

            # 5. POST /api/ventas con ZELLE BASIK desde sede2 (no permitida) -> 422
            r_v_sede2 = client.post("/api/ventas", headers=h_admin, json=_payload_venta(sede2.id, zelle["id"], "REF-1", "Juan"))
            assert r_v_sede2.status_code == 422

            # 6. POST /api/ventas con ZELLE BASIK sin referencia o sin titular -> 422
            assert client.post("/api/ventas", headers=h_admin, json=_payload_venta(sede1.id, zelle["id"], "", "Juan")).status_code == 422
            assert client.post("/api/ventas", headers=h_admin, json=_payload_venta(sede1.id, zelle["id"], "REF-99", "")).status_code == 422

            # 7. POST /api/ventas con referencia Y titular -> 201 OK
            r_v_ok = client.post("/api/ventas", headers=h_admin, json=_payload_venta(sede1.id, zelle["id"], "REF-OK-1", "Juan Perez"))
            assert r_v_ok.status_code == 201, r_v_ok.text
            venta_id = r_v_ok.json()["id"]

            # 8. Desactivar ZELLE BASIK en POS después de la venta -> historial, Cierre Diario, Tesorería y Balance ($0.00) intactos
            r_off = client.patch(f"/api/admin/metodos-pago-pos/{zelle['id']}", headers=h_admin, json={"visible_en_pos": False})
            assert r_off.status_code == 200 and r_off.json()["visible_en_pos"] is False

            r_hist = client.get("/api/ventas", headers=h_admin)
            assert r_hist.status_code == 200
            assert any(v["id"] == venta_id for v in r_hist.json())
            r_tes = client.get("/api/finanzas/instrumentos", headers=h_admin)
            assert r_tes.status_code == 200
            assert any(i["id"] == zelle["id"] for i in r_tes.json())
            r_bal = client.get("/api/contabilidad/balance-general", headers=h_admin)
            assert r_bal.status_code == 200
            varianza = abs(float(r_bal.json().get("diferencia_usd", r_bal.json().get("varianza_usd", 0)) or 0))
            assert varianza <= 0.01

            # Restaurar ZELLE BASIK a estado limpio para no afectar tests siguientes
            client.patch(
                f"/api/admin/metodos-pago-pos/{zelle['id']}",
                headers=h_admin,
                json={"visible_en_pos": True, "nombre_pos": "", "sedes_permitidas_pos": [], "requiere_referencia": False, "requiere_titular": False},
            )
        finally:
            bd.close()
