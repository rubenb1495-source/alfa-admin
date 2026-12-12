"""Tests de reglas de comisiones Alfa: Asesores 1%/8%, Encargados 5%/8%, Jonas Hurtado 5%/8% + 2% Liderazgo y baja de Manuel Gonzalez."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from io import BytesIO
import uuid

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_logistica import Tercero, TipoTercero
from app.modelos_finanzas import EstadoVenta, OrigenVenta, Venta
from app.seguridad import crear_token_acceso, generar_hash_clave


def test_reglas_comisiones_liderazgo_y_excel_alfa() -> None:
    with TestClient(app) as client:
        bd = SesionLocal()
        try:
            admin = bd.query(Usuario).filter(Usuario.rol == RolUsuario.DIRECCION.value).first()
            suc = bd.query(Sucursal).first()
            cli = bd.query(Tercero).first()
            assert admin is not None and suc is not None
            if cli is None:
                cli = Tercero(nombre="Cliente Test Comisiones", tipo=TipoTercero.CLIENTE.value, documento="V-12345678", telefono="04140000000")
                bd.add(cli)
                bd.commit()
                bd.refresh(cli)

            h = {"Authorization": f"Bearer {crear_token_acceso(admin)}"}
            suf = uuid.uuid4().hex[:6]

            # 1. Crear Asesor General por API (debe quedar 1% pasillo / 8% leads por defecto)
            r_as = client.post(
                "/api/usuarios",
                headers=h,
                json={
                    "nombre": f"Asesor General {suf}",
                    "rol": "ASESORA",
                    "tiene_acceso": False,
                    "sucursal_id": suc.id,
                },
            )
            assert r_as.status_code == 201, r_as.text
            as_data = r_as.json()
            assert float(as_data["comision_pasillo_pct"]) == 1.0
            assert float(as_data["comision_leads_pct"]) == 8.0
            asesor_id = as_data["id"]

            # 2. Crear Encargados Michell Bizamon y Miguel Arevalo (deben quedar 5% pasillo / 8% leads)
            r_mb = client.post(
                "/api/usuarios",
                headers=h,
                json={
                    "nombre": f"Michell Bizamon {suf}",
                    "rol": "ENCARGADO_TIENDA",
                    "tiene_acceso": False,
                    "sucursal_id": suc.id,
                },
            )
            r_ma = client.post(
                "/api/usuarios",
                headers=h,
                json={
                    "nombre": f"Miguel Arevalo {suf}",
                    "rol": "ENCARGADO_TIENDA",
                    "tiene_acceso": False,
                    "sucursal_id": suc.id,
                },
            )
            assert r_mb.status_code == 201 and r_ma.status_code == 201
            assert float(r_mb.json()["comision_pasillo_pct"]) == 5.0
            assert float(r_mb.json()["comision_leads_pct"]) == 8.0
            assert float(r_ma.json()["comision_pasillo_pct"]) == 5.0
            assert float(r_ma.json()["comision_leads_pct"]) == 8.0
            mb_id = r_mb.json()["id"]
            ma_id = r_ma.json()["id"]

            # 3. Crear Jonas Hurtado (LIDER_VENTAS: 5% pasillo / 8% leads + 2% liderazgo)
            r_jh = client.post(
                "/api/usuarios",
                headers=h,
                json={
                    "nombre": f"Jonas Hurtado {suf}",
                    "rol": "LIDER_VENTAS",
                    "tiene_acceso": False,
                    "sucursal_id": suc.id,
                    "comision_pasillo_pct": 5,
                    "comision_leads_pct": 8,
                    "comision_liderazgo_pct": 0.02,
                },
            )
            assert r_jh.status_code == 201, r_jh.text
            assert float(r_jh.json()["comision_liderazgo_pct"]) == 0.02
            jh_id = r_jh.json()["id"]

            # 4. Usuario Manuel Gonzalez desactivado: bloqueado en login y fuera de /api/usuarios/operativos
            mg = Usuario(
                nombre=f"Manuel Gonzalez {suf}",
                usuario=f"manuel_{suf}",
                correo=f"manuel_{suf}@alfa.test",
                clave_hash=generar_hash_clave("Clave123456"),
                rol=RolUsuario.ENCARGADO_TIENDA.value,
                activo=False,
                tiene_acceso=False,
                sucursal_id=suc.id,
            )
            bd.add(mg)
            bd.commit()
            bd.refresh(mg)

            r_login_mg = client.post(
                "/api/auth/login",
                json={"correo": mg.correo, "clave": "Clave123456"},
            )
            assert r_login_mg.status_code in (401, 403)
            r_ops = client.get("/api/usuarios/operativos", headers=h)
            assert r_ops.status_code == 200
            assert all(u["id"] != mg.id for u in r_ops.json())

            # 5. Registrar ventas de prueba en una fecha aislada limpia (2033-05-15) para verificar cálculos exactos
            fecha_test = date(2033, 5, 15)
            bd.query(Venta).filter(Venta.fecha == fecha_test).delete()
            bd.commit()
            def _crear_venta(aid: int, origen: str, monto: str) -> None:
                v = Venta(
                    numero_venta=f"NV-COM-{uuid.uuid4().hex[:8].upper()}",
                    fecha=fecha_test,
                    sucursal_id=suc.id,
                    cliente_id=cli.id,
                    asesor_id=aid,
                    origen_venta=origen,
                    total_promo_usd=Decimal(monto),
                    total_regular_usd=Decimal(monto),
                    estado=EstadoVenta.CUADRADA.value,
                    creado_por_id=admin.id,
                )
                bd.add(v)

            # Asesor General: $100 pasillo ($1) + $100 lead ($8) = $9.00
            _crear_venta(asesor_id, OrigenVenta.PASILLO.value, "100.00")
            _crear_venta(asesor_id, OrigenVenta.LEAD.value, "100.00")
            # Michell Bizamon: $100 pasillo ($5) + $100 lead ($8) = $13.00
            _crear_venta(mb_id, OrigenVenta.PASILLO.value, "100.00")
            _crear_venta(mb_id, OrigenVenta.LEAD.value, "100.00")
            # Miguel Arevalo: $100 pasillo ($5) + $100 lead ($8) = $13.00
            _crear_venta(ma_id, OrigenVenta.PASILLO.value, "100.00")
            _crear_venta(ma_id, OrigenVenta.LEAD.value, "100.00")
            # Jonas Hurtado: $100 pasillo ($5) + $100 lead ($8) = $13.00 propia
            # + 2% sobre ventas de los demás asesores ($600 * 0.02 = $12.00) -> Total = $25.00 (SIN duplicar sobre sus $200 propios)
            _crear_venta(jh_id, OrigenVenta.PASILLO.value, "100.00")
            _crear_venta(jh_id, OrigenVenta.LEAD.value, "100.00")
            bd.commit()

            # Verificar Reporte Avanzado de Comisiones
            r_rep = client.get(
                f"/api/comisiones/reporte?fecha_inicio={fecha_test.isoformat()}&fecha_fin={fecha_test.isoformat()}",
                headers=h,
            )
            assert r_rep.status_code == 200, r_rep.text
            por_p = {p["personal_id"]: p for p in r_rep.json()["por_persona"]}

            assert por_p[asesor_id]["comision_pasillo_usd"] == 1.0
            assert por_p[asesor_id]["comision_lead_usd"] == 8.0
            assert por_p[asesor_id]["total_comision_usd"] == 9.0

            assert por_p[mb_id]["comision_pasillo_usd"] == 5.0
            assert por_p[mb_id]["comision_lead_usd"] == 8.0
            assert por_p[mb_id]["total_comision_usd"] == 13.0

            assert por_p[ma_id]["comision_pasillo_usd"] == 5.0
            assert por_p[ma_id]["comision_lead_usd"] == 8.0
            assert por_p[ma_id]["total_comision_usd"] == 13.0

            assert por_p[jh_id]["comision_pasillo_usd"] == 5.0
            assert por_p[jh_id]["comision_lead_usd"] == 8.0
            assert por_p[jh_id]["base_liderazgo_usd"] == 600.0
            assert por_p[jh_id]["comision_liderazgo_usd"] == 12.0
            assert por_p[jh_id]["total_comision_usd"] == 25.0

            # Verificar Pantalla de Ventas en Vivo + Excel (/api/ventas/reporte-excel)
            r_vivo = client.get(
                f"/api/ventas/dashboard-vivo?fecha_inicio={fecha_test.isoformat()}&fecha_fin={fecha_test.isoformat()}",
                headers=h,
            )
            assert r_vivo.status_code == 200, r_vivo.text
            as_vivo = {a["asesor_id"]: a for a in r_vivo.json()["asesores"]}
            assert as_vivo[jh_id]["comision_propia_usd"] == 13.0
            assert as_vivo[jh_id]["comision_liderazgo_usd"] == 12.0
            assert as_vivo[jh_id]["comision_usd"] == 25.0

            r_xls = client.get(
                f"/api/ventas/reporte-excel?fecha_inicio={fecha_test.isoformat()}&fecha_fin={fecha_test.isoformat()}",
                headers=h,
            )
            assert r_xls.status_code == 200
            wb = load_workbook(BytesIO(r_xls.content))
            ws2 = wb["Resumen_Asesores"]
            headers_ws2 = [cell.value for cell in ws2[1]]
            assert "Comisión Propia USD" in headers_ws2
            assert "Comisión Liderazgo USD" in headers_ws2
            assert "Total Comisiones USD" in headers_ws2

            # Verificar Balance General cuadrado en $0.00
            r_bal = client.get("/api/contabilidad/balance-general", headers=h)
            assert r_bal.status_code == 200
            bal = r_bal.json()
            varianza = abs(float(bal.get("diferencia_usd", bal.get("varianza_usd", 0)) or 0))
            assert varianza <= 0.01, f"Balance descuadrado: {bal}"

            # 6. Verificar DELETE /api/usuarios/{id}: borrado físico si no tiene historial + bloqueo auto-eliminación
            r_self = client.delete(f"/api/usuarios/{admin.id}", headers=h)
            assert r_self.status_code == 400
            r_del_mg = client.delete(f"/api/usuarios/{mg.id}", headers=h)
            assert r_del_mg.status_code == 200, r_del_mg.text
            assert r_del_mg.json()["ok"] is True
            assert r_del_mg.json()["modo"] in ("ELIMINADO_FISICO", "BAJA_DEFINITIVA")
        finally:
            bd.close()
