from __future__ import annotations

import io
import json
import secrets
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from openpyxl import load_workbook
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.base_datos import obtener_bd
from app.modelos import (
    CatalogoArticulo,
    CatalogoPrecio,
    Sucursal,
    TasaDiaria,
    TipoArticulo,
    Usuario,
)
from app.modelos_admin import (
    ActivoFijo,
    AuditLog,
    ConciliacionBancaria,
    ContratoPoliza,
    FacturaGastoFiscal,
    Nomina,
    NominaDetalle,
    ObligacionLegal,
    RetencionFiscal,
)
from app.modelos_contabilidad import (
    AsientoContable,
    AsientoDetalle,
    EquipoComponenteInstalado,
    PrestamoFinanciamiento,
    PrestamoPago,
)
from app.modelos_finanzas import (
    CierreDiario,
    CierreMensual,
    CuentaPorCobrar,
    CuentaPorPagar,
    EstadoCuentaPorCobrar,
    EstadoVenta,
    EstadoVerificacionPago,
    ExtractoBancario,
    InstrumentoFinanciero,
    LiquidacionComision,
    MonedaInstrumento,
    MovimientoTesoreria,
    NotaCredito,
    Pago,
    TipoCuentaPorCobrar,
    TipoMovimientoPago,
    Venta,
    VentaCasheaFinanzas,
    VentaDetalle,
    VueltoPagoMovil,
)
from app.modelos_logistica import (
    AjusteInventario,
    Compra,
    CompraComponente,
    CompraInternacionalLote,
    Equipo,
    GuiaImportacion,
    HistorialEstadoEquipo,
    LoteTransito,
    LoteTransitoItem,
    MovimientoInventario,
    Tercero,
    TipoMovimientoInventario,
    TipoTercero,
    Traslado,
    TrasladoDetalle,
    guias_compras,
)
from app.modelos_operaciones import (
    Cotizacion,
    CotizacionDetalle,
    DevolucionGarantia,
)
from app.modelos_taller import (
    CasoPostventa,
    OrdenRecepcionTecnica,
    Preparacion,
    PreparacionComponente,
    RepuestoSolicitado,
)
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import generar_hash_clave, requerir_admin, verificar_clave
from app.servicios.apertura_plantillas import (
    PLANTILLAS_APERTURA_META,
    generar_plantilla_oficial_apertura,
    generar_zip_plantillas_apertura,
)
from app.servicios.contabilidad import crear_asiento_contable

enrutador = APIRouter(prefix="/api/apertura", tags=["Apertura 01/12/2026"])

FRASE_CONFIRMACION_RESET = "REINICIAR ALFA DESDE CERO"
FECHA_CORTE_APERTURA = date(2026, 12, 1)
FECHA_APERTURA_OFICIAL = "2026-12-01"


def _q2(val: Decimal | float | int) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _normalizar_texto(val: Any) -> str:
    txt = str(val or "").strip()
    sin_tildes = "".join(
        ch for ch in unicodedata.normalize("NFKD", txt) if not unicodedata.combining(ch)
    )
    return " ".join(sin_tildes.lower().split())


def _parse_dec(val: Any, default: Decimal | None = None) -> Decimal | None:
    if val is None:
        return default
    if isinstance(val, Decimal):
        return val
    if isinstance(val, (int, float)):
        return Decimal(str(val))
    txt = str(val).strip().replace("$", "").replace(",", "")
    if not txt:
        return default
    try:
        return Decimal(txt)
    except InvalidOperation:
        return None


def _parse_bool(val: Any, default: bool = False) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    txt = _normalizar_texto(val)
    if txt in ("si", "s", "yes", "y", "true", "1"):
        return True
    if txt in ("no", "n", "false", "0"):
        return False
    return default


def _parse_date(val: Any, default: date | None = None) -> date | None:
    if val is None:
        return default
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    txt = str(val).strip()
    if not txt:
        return default
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(txt[:10], fmt).date()
        except ValueError:
            continue
    return default


def _es_fila_instrucciones(valores: list[Any]) -> bool:
    """Detecta la fila 2 de instrucciones de las planillas oficiales para ignorarla."""
    texto_fila = " ".join(_normalizar_texto(v) for v in valores[:6])
    raw_fila = " ".join(str(v or "") for v in valores[:6])
    if " | " in raw_fila:
        return True
    pistas = (
        "obligatorio",
        "opcional",
        "exacto",
        "aaaa-mm-dd",
        "si / no",
        "ej.",
        "nombre completo",
        "numero positivo",
        "porcentaje",
    )
    return any(p in texto_fila for p in pistas)


def _leer_hoja_dict(ws: Any) -> list[tuple[int, dict[str, Any]]]:
    filas = list(ws.iter_rows(values_only=True))
    if not filas:
        return []
    encabezados = [str(c or "").strip().lower() for c in filas[0]]
    salida: list[tuple[int, dict[str, Any]]] = []
    for idx, fila in enumerate(filas[1:], start=2):
        vals = list(fila)
        if all(v is None or str(v).strip() == "" for v in vals):
            continue
        if idx == 2 and _es_fila_instrucciones(vals):
            continue
        registro: dict[str, Any] = {}
        for pos, col in enumerate(encabezados):
            if col:
                registro[col] = vals[pos] if pos < len(vals) else None
        salida.append((idx, registro))
    return salida


def _resolver_sucursal(bd: Session, texto: str) -> Sucursal | None:
    norm = _normalizar_texto(texto)
    if not norm:
        return None
    sucursales = bd.query(Sucursal).all()
    for s in sucursales:
        if _normalizar_texto(s.nombre) == norm:
            return s
    for s in sucursales:
        sn = _normalizar_texto(s.nombre)
        if norm in sn or sn in norm:
            return s
    # Mapeo flexible por alias comunes de Alfa
    if "t38" in norm:
        return next((s for s in sucursales if "t38" in _normalizar_texto(s.nombre)), None)
    if "v30" in norm or "v31" in norm:
        return next((s for s in sucursales if "v30" in _normalizar_texto(s.nombre)), None)
    if "guaparo" in norm or "almacen" in norm:
        return next(
            (s for s in sucursales if "guaparo" in _normalizar_texto(s.nombre) or "almacen" in _normalizar_texto(s.nombre)),
            None,
        )
    return None


@enrutador.get("/estado")
def estado_apertura(
    _usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve contadores operativos actuales y estado de las 6 planillas oficiales de apertura."""
    insts = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.activo.is_(True))
        .order_by(InstrumentoFinanciero.id.asc())
        .all()
    )
    tasa = bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()
    tasa_bcv = Decimal(tasa.tasa_bcv) if tasa and tasa.tasa_bcv else Decimal("1")

    saldos_lista = []
    total_usd = Decimal("0")
    for i in insts:
        s = Decimal(i.saldo_inicial or 0)
        s_usd = _q2(s / tasa_bcv) if (i.moneda == MonedaInstrumento.BS.value and tasa_bcv > 0) else _q2(s)
        total_usd += s_usd
        saldos_lista.append(
            {
                "id": i.id,
                "nombre": i.nombre,
                "moneda": i.moneda,
                "saldo_inicial": float(_q2(s)),
                "saldo_inicial_usd": float(s_usd),
            }
        )

    conteos = {
        "ventas": bd.query(Venta).count(),
        "pagos": bd.query(Pago).count(),
        "equipos": bd.query(Equipo).count(),
        "compras": bd.query(Compra).count(),
        "traslados": bd.query(Traslado).count(),
        "asientos_contables": bd.query(AsientoContable).count(),
        "cierres_diarios": bd.query(CierreDiario).count(),
        "cashea_registros": bd.query(VentaCasheaFinanzas).count(),
        "ordenes_recepcion": bd.query(OrdenRecepcionTecnica).count(),
    }

    origenes_asiento = {
        a[0]
        for a in bd.query(AsientoContable.origen_tipo).distinct().all()
        if a[0]
    }
    acciones_auditoria = {
        a[0]
        for a in bd.query(AuditLog.accion)
        .filter(AuditLog.modulo == "APERTURA")
        .distinct()
        .all()
        if a[0]
    }

    pasos = [
        {
            "tipo": "saldos_cajas_bancos",
            "paso": 1,
            "titulo": PLANTILLAS_APERTURA_META["saldos_cajas_bancos"]["titulo"],
            "archivo": PLANTILLAS_APERTURA_META["saldos_cajas_bancos"]["archivo"],
            "cargado": "APERTURA_CAJAS_BANCOS" in origenes_asiento
            or "APERTURA_SALDOS" in origenes_asiento
            or "IMP_SALDOS_CAJAS_BANCOS" in acciones_auditoria
            or total_usd > Decimal("0"),
        },
        {
            "tipo": "inventario_equipos",
            "paso": 2,
            "titulo": PLANTILLAS_APERTURA_META["inventario_equipos"]["titulo"],
            "archivo": PLANTILLAS_APERTURA_META["inventario_equipos"]["archivo"],
            "cargado": "APERTURA_INV_EQUIPOS" in origenes_asiento or conteos["equipos"] > 0,
        },
        {
            "tipo": "inventario_componentes",
            "paso": 3,
            "titulo": PLANTILLAS_APERTURA_META["inventario_componentes"]["titulo"],
            "archivo": PLANTILLAS_APERTURA_META["inventario_componentes"]["archivo"],
            "cargado": "APERTURA_INV_COMPONENTES" in origenes_asiento
            or bd.query(MovimientoInventario).filter(MovimientoInventario.articulo_id.isnot(None)).count() > 0,
        },
        {
            "tipo": "cxc_cashea",
            "paso": 4,
            "titulo": PLANTILLAS_APERTURA_META["cxc_cashea"]["titulo"],
            "archivo": PLANTILLAS_APERTURA_META["cxc_cashea"]["archivo"],
            "cargado": "APERTURA_CXC_CASHEA" in origenes_asiento or bd.query(CuentaPorCobrar).count() > 0,
        },
        {
            "tipo": "cxp_prestamos",
            "paso": 5,
            "titulo": PLANTILLAS_APERTURA_META["cxp_prestamos"]["titulo"],
            "archivo": PLANTILLAS_APERTURA_META["cxp_prestamos"]["archivo"],
            "cargado": "APERTURA_CXP_PRESTAMOS" in origenes_asiento
            or bd.query(CuentaPorPagar).count() > 0
            or bd.query(PrestamoFinanciamiento).count() > 0,
        },
        {
            "tipo": "personal_nomina_socios",
            "paso": 6,
            "titulo": PLANTILLAS_APERTURA_META["personal_nomina_socios"]["titulo"],
            "archivo": PLANTILLAS_APERTURA_META["personal_nomina_socios"]["archivo"],
            "cargado": "IMP_PERSONAL_NOMINA_SOCIOS" in acciones_auditoria
            or "COMPOSICION_SOCIOS_APERTURA" in acciones_auditoria,
        },
    ]

    return {
        "en_cero": all(v == 0 for v in conteos.values()),
        "fecha_apertura": FECHA_APERTURA_OFICIAL,
        "tasa_bcv_apertura": float(tasa_bcv) if tasa else None,
        "conteos": conteos,
        "frase_confirmacion_requerida": FRASE_CONFIRMACION_RESET,
        "total_saldos_iniciales_usd": float(_q2(total_usd)),
        "instrumentos": saldos_lista,
        "pasos": pasos,
    }


@enrutador.get("/plantillas-zip")
def descargar_plantillas_apertura_zip(
    _usuario: Usuario = Depends(requerir_admin),
) -> StreamingResponse:
    """Genera un .zip en memoria con las 6 planillas oficiales de carga inicial para Alfa."""
    contenido = generar_zip_plantillas_apertura()
    buf = io.BytesIO(contenido)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="alfa_apertura_01_12_2026_planillas.zip"'},
    )


@enrutador.get("/plantillas/{tipo}")
def descargar_plantilla_individual(
    tipo: str,
    _usuario: Usuario = Depends(requerir_admin),
) -> Response:
    """Descarga una de las 6 planillas oficiales de apertura en formato .xlsx."""
    if tipo not in PLANTILLAS_APERTURA_META:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Tipo de plantilla inválido: {tipo}.",
        )
    contenido = generar_plantilla_oficial_apertura(tipo)
    nombre = PLANTILLAS_APERTURA_META[tipo]["archivo"]
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )


def _validar_planilla(tipo: str, contenido: bytes, bd: Session) -> dict[str, Any]:
    if tipo not in PLANTILLAS_APERTURA_META:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Tipo de importación inválido: {tipo}.",
        )
    try:
        wb = load_workbook(io.BytesIO(contenido), data_only=True)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No se pudo leer el archivo .xlsx: {exc}",
        ) from exc

    filas_out: list[dict[str, Any]] = []
    errores_globales: list[str] = []

    if tipo == "saldos_cajas_bancos":
        ws = wb.active
        for nro, d in _leer_hoja_dict(ws):
            errs: list[str] = []
            suc_txt = str(d.get("sucursal") or "").strip()
            inst_txt = str(d.get("instrumento_o_cuenta") or d.get("instrumento") or "").strip()
            moneda = str(d.get("moneda") or "USD").strip().upper()
            saldo = _parse_dec(d.get("saldo_inicial"))
            tasa = _parse_dec(d.get("tasa_bcv_apertura"))
            if not inst_txt:
                errs.append("Falta instrumento_o_cuenta")
            if moneda not in ("USD", "BS"):
                errs.append("moneda debe ser USD o BS")
            if saldo is None or saldo < 0:
                errs.append("saldo_inicial debe ser un número >= 0")
            if moneda == "BS" and (tasa is None or tasa <= 0):
                errs.append("tasa_bcv_apertura obligatoria (> 0) para cuentas en BS")
            equiv_usd = Decimal("0.00")
            if saldo is not None and saldo >= 0:
                if moneda == "BS" and tasa and tasa > 0:
                    equiv_usd = _q2(saldo / tasa)
                else:
                    equiv_usd = _q2(saldo)
            filas_out.append(
                {
                    "fila": nro,
                    "valida": len(errs) == 0,
                    "errores": errs,
                    "resumen": f"{inst_txt} ({moneda}) · {suc_txt or 'Administración'}",
                    "monto_usd": float(equiv_usd),
                    "datos": {
                        "sucursal": suc_txt,
                        "instrumento_o_cuenta": inst_txt,
                        "tipo": str(d.get("tipo") or "OTRO").strip().upper(),
                        "moneda": moneda,
                        "saldo_inicial": float(saldo or 0),
                        "tasa_bcv_apertura": float(tasa or 0),
                        "equiv_usd": float(equiv_usd),
                        "observaciones": str(d.get("observaciones") or d.get("nota") or "").strip(),
                    },
                }
            )

    elif tipo == "inventario_equipos":
        ws = wb.active
        seriales_archivo: set[str] = set()
        seriales_bd = {r[0].upper() for r in bd.query(Equipo.serial).all() if r[0]}
        for nro, d in _leer_hoja_dict(ws):
            errs = []
            suc_txt = str(d.get("sucursal") or "").strip()
            suc = _resolver_sucursal(bd, suc_txt)
            sn = str(d.get("serial") or "").strip().upper()
            modelo = " ".join(
                p for p in (str(d.get("marca") or "").strip(), str(d.get("modelo") or "").strip()) if p
            )
            estado = str(d.get("estado_actual") or d.get("estado") or "LISTO").strip().upper()
            costo = _parse_dec(d.get("costo_acumulado_usd") if d.get("costo_acumulado_usd") is not None else d.get("costo_compra_usd"), Decimal("0"))
            promo = _parse_dec(d.get("precio_promo_usd"), Decimal("0"))
            es_consig = _parse_bool(d.get("es_consignacion"), False)
            if suc is None:
                errs.append(f"Sucursal no reconocida: '{suc_txt}'")
            if len(sn) < 2:
                errs.append("Serial obligatorio")
            elif sn in seriales_archivo:
                errs.append(f"Serial duplicado en el archivo: {sn}")
            elif sn in seriales_bd:
                errs.append(f"Serial ya existe en inventario: {sn}")
            seriales_archivo.add(sn)
            if estado not in ("LISTO", "POR_PREPARAR", "HOSPITAL"):
                errs.append("estado_actual debe ser LISTO, POR_PREPARAR o HOSPITAL")
            if costo is None or costo < 0:
                errs.append("costo_acumulado_usd inválido")
            config = str(d.get("configuracion") or "").strip() or " / ".join(
                p
                for p in (
                    str(d.get("procesador") or "").strip(),
                    str(d.get("ram") or "").strip(),
                    str(d.get("almacenamiento") or "").strip(),
                    str(d.get("pantalla") or "").strip(),
                )
                if p
            )
            filas_out.append(
                {
                    "fila": nro,
                    "valida": len(errs) == 0,
                    "errores": errs,
                    "resumen": f"{sn} · {modelo or 'Equipo'} ({estado}){' [CONSIGNACIÓN]' if es_consig else ''}",
                    "monto_usd": 0.0 if es_consig else float(_q2(costo or 0)),
                    "datos": {
                        "sucursal_id": suc.id if suc else None,
                        "serial": sn,
                        "modelo": modelo or "Equipo",
                        "configuracion": config,
                        "estado_actual": estado,
                        "condicion_fisica": str(d.get("condicion_fisica") or "BUENO").strip().upper(),
                        "incluye_cargador": _parse_bool(d.get("incluye_cargador"), True),
                        "costo_acumulado_usd": float(_q2(costo or 0)),
                        "precio_promo_usd": float(_q2(promo or 0)),
                        "es_consignacion": es_consig,
                        "proveedor_consignacion": str(d.get("proveedor_consignacion") or "").strip(),
                        "observaciones": str(d.get("observaciones") or "").strip(),
                    },
                }
            )

    elif tipo == "inventario_componentes":
        from app.utils.sku import generar_sku_desde_descripcion

        ws = wb.active
        skus_generados_preview: set[str] = set()
        for nro, d in _leer_hoja_dict(ws):
            errs = []
            suc_txt = str(d.get("sucursal") or "").strip()
            suc = _resolver_sucursal(bd, suc_txt)
            sku_raw = str(d.get("sku") or "").strip().upper()
            nombre = str(d.get("nombre") or d.get("descripcion") or "").strip()
            categoria = str(d.get("categoria") or "REPUESTO").strip().upper()
            cant_dec = _parse_dec(d.get("cantidad_inicial") if d.get("cantidad_inicial") is not None else d.get("cantidad"))
            costo = _parse_dec(d.get("costo_unitario_usd"), Decimal("0"))
            precio = _parse_dec(d.get("precio_venta_usd") if d.get("precio_venta_usd") is not None else d.get("precio_promo_usd"), Decimal("0"))
            if suc is None:
                errs.append(f"Sucursal no reconocida: '{suc_txt}'")
            if not nombre:
                errs.append("Nombre obligatorio")
            sku_auto = False
            if sku_raw:
                sku = sku_raw
            elif nombre:
                sku = generar_sku_desde_descripcion(
                    bd,
                    nombre,
                    categoria=categoria,
                    reservados=skus_generados_preview,
                )
                sku_auto = True
            else:
                sku = ""
            if sku:
                skus_generados_preview.add(sku.upper())
            if cant_dec is None or int(cant_dec) <= 0:
                errs.append("cantidad_inicial debe ser entero > 0")
            if costo is None or costo < 0:
                errs.append("costo_unitario_usd inválido")
            cant = int(cant_dec) if cant_dec and cant_dec > 0 else 0
            total_linea = _q2((costo or Decimal("0")) * cant)
            etiqueta_auto = " [SKU auto]" if sku_auto else ""
            filas_out.append(
                {
                    "fila": nro,
                    "valida": len(errs) == 0,
                    "errores": errs,
                    "resumen": f"{sku}{etiqueta_auto} — {nombre} (x{cant})",
                    "monto_usd": float(total_linea),
                    "datos": {
                        "sucursal_id": suc.id if suc else None,
                        "sku": sku,
                        "sku_generado_auto": sku_auto,
                        "nombre": nombre,
                        "categoria": categoria,
                        "cantidad_inicial": cant,
                        "costo_unitario_usd": float(_q2(costo or 0)),
                        "precio_venta_usd": float(_q2(precio or 0)),
                        "observaciones": str(d.get("observaciones") or "").strip(),
                    },
                }
            )

    elif tipo == "cxc_cashea":
        ws = wb.active
        for nro, d in _leer_hoja_dict(ws):
            errs = []
            tipo_cxc = str(d.get("tipo") or "").strip().upper()
            suc_txt = str(d.get("sucursal") or "").strip()
            suc = _resolver_sucursal(bd, suc_txt)
            cli_nom = str(d.get("cliente_nombre") or d.get("cliente") or "").strip()
            orden_cashea = str(d.get("cashea_numero_orden") or "").strip().upper()
            monto = _parse_dec(d.get("monto_financiado_usd") if d.get("monto_financiado_usd") is not None else d.get("monto_pendiente_usd"))
            neto = _parse_dec(d.get("neto_esperado_usd"), monto)
            if tipo_cxc not in ("CASHEA_PENDIENTE", "CLIENTE_CXC"):
                errs.append("tipo debe ser CASHEA_PENDIENTE o CLIENTE_CXC")
            if suc is None:
                errs.append(f"Sucursal no reconocida: '{suc_txt}'")
            if not cli_nom:
                errs.append("cliente_nombre obligatorio")
            if tipo_cxc == "CASHEA_PENDIENTE" and not orden_cashea:
                errs.append("cashea_numero_orden obligatorio para CASHEA_PENDIENTE")
            if monto is None or monto <= 0:
                errs.append("monto_financiado_usd debe ser > 0")
            fecha_vta = _parse_date(d.get("fecha_venta_original"), FECHA_CORTE_APERTURA) or FECHA_CORTE_APERTURA
            fecha_vto = _parse_date(d.get("fecha_vencimiento"))
            filas_out.append(
                {
                    "fila": nro,
                    "valida": len(errs) == 0,
                    "errores": errs,
                    "resumen": f"{tipo_cxc} · {cli_nom} ({orden_cashea or d.get('nro_nota_anterior') or 'Saldo'})",
                    "monto_usd": float(_q2(monto or 0)),
                    "datos": {
                        "tipo": tipo_cxc,
                        "sucursal_id": suc.id if suc else None,
                        "cliente_nombre": cli_nom,
                        "cliente_documento": str(d.get("cliente_documento") or "").strip(),
                        "nro_nota_anterior": str(d.get("nro_nota_anterior") or "").strip(),
                        "cashea_numero_orden": orden_cashea,
                        "fecha_venta_original": fecha_vta.isoformat(),
                        "monto_financiado_usd": float(_q2(monto or 0)),
                        "neto_esperado_usd": float(_q2(neto or monto or 0)),
                        "fecha_vencimiento": fecha_vto.isoformat() if fecha_vto else None,
                        "observaciones": str(d.get("observaciones") or "").strip(),
                    },
                }
            )

    elif tipo == "cxp_prestamos":
        ws_cxp = wb["CxP_Proveedores"] if "CxP_Proveedores" in wb.sheetnames else wb.worksheets[0]
        for nro, d in _leer_hoja_dict(ws_cxp):
            errs = []
            prov = str(d.get("proveedor") or "").strip()
            monto = _parse_dec(d.get("monto_pendiente_usd"))
            fecha_vto = _parse_date(d.get("fecha_vencimiento"), date(2026, 12, 31)) or date(2026, 12, 31)
            if not prov:
                errs.append("proveedor obligatorio")
            if monto is None or monto <= 0:
                errs.append("monto_pendiente_usd debe ser > 0")
            filas_out.append(
                {
                    "fila": nro,
                    "hoja": "CxP_Proveedores",
                    "valida": len(errs) == 0,
                    "errores": errs,
                    "resumen": f"CxP · {prov} ({d.get('documento_o_factura') or 'S/N'})",
                    "monto_usd": float(_q2(monto or 0)),
                    "datos": {
                        "subtipo": "CXP",
                        "proveedor": prov,
                        "documento_o_factura": str(d.get("documento_o_factura") or "").strip(),
                        "concepto": str(d.get("concepto") or "Saldo inicial apertura").strip(),
                        "fecha_vencimiento": fecha_vto.isoformat(),
                        "monto_pendiente_usd": float(_q2(monto or 0)),
                        "observaciones": str(d.get("observaciones") or "").strip(),
                    },
                }
            )
        if "Prestamos_Activos" in wb.sheetnames:
            ws_pr = wb["Prestamos_Activos"]
            for nro, d in _leer_hoja_dict(ws_pr):
                errs = []
                acreedor = str(d.get("acreedor") or "").strip()
                cap = _parse_dec(d.get("capital_pendiente_usd"))
                tasa = _parse_dec(d.get("tasa_interes_anual_pct"), Decimal("0"))
                cuotas = _parse_dec(d.get("cuotas_restantes"))
                if not acreedor:
                    errs.append("acreedor obligatorio")
                if cap is None or cap <= 0:
                    errs.append("capital_pendiente_usd debe ser > 0")
                if cuotas is None or int(cuotas) < 1:
                    errs.append("cuotas_restantes debe ser >= 1")
                prox_venc = _parse_date(d.get("proximo_vencimiento"), date(2027, 1, 1)) or date(2027, 1, 1)
                filas_out.append(
                    {
                        "fila": nro,
                        "hoja": "Prestamos_Activos",
                        "valida": len(errs) == 0,
                        "errores": errs,
                        "resumen": f"Préstamo · {acreedor} ({int(cuotas or 0)} cuotas)",
                        "monto_usd": float(_q2(cap or 0)),
                        "datos": {
                            "subtipo": "PRESTAMO",
                            "acreedor": acreedor,
                            "capital_pendiente_usd": float(_q2(cap or 0)),
                            "tasa_interes_anual_pct": float(tasa or 0),
                            "cuotas_restantes": int(cuotas or 1),
                            "proximo_vencimiento": prox_venc.isoformat(),
                            "observaciones": str(d.get("observaciones") or "").strip(),
                        },
                    }
                )

    elif tipo == "personal_nomina_socios":
        ws_per = wb["Personal"] if "Personal" in wb.sheetnames else wb.worksheets[0]
        roles_validos = {
            "ASESORA",
            "LIDER_COMERCIAL",
            "LIDER",
            "LIDER_VENTAS",
            "ENCARGADO_TIENDA",
            "TECNICO",
            "ADMINISTRACION",
            "DIRECCION",
            "DIRECTOR",
            "LOGISTICA",
            "OTRO",
        }
        for nro, d in _leer_hoja_dict(ws_per):
            errs = []
            nom = str(d.get("nombre") or "").strip()
            rol = str(d.get("rol") or "ASESORA").strip().upper()
            if rol == "LIDER_COMERCIAL":
                rol = "LIDER"
            suc_txt = str(d.get("sucursal") or "").strip()
            suc = _resolver_sucursal(bd, suc_txt) if suc_txt else None
            sueldo = _parse_dec(d.get("sueldo_base_usd") if d.get("sueldo_base_usd") is not None else d.get("salario_base_usd"), Decimal("0"))
            if not nom:
                errs.append("nombre obligatorio")
            if rol not in roles_validos:
                errs.append(f"rol inválido: {rol}")
            if suc_txt and suc is None:
                errs.append(f"Sucursal no reconocida: '{suc_txt}'")
            filas_out.append(
                {
                    "fila": nro,
                    "hoja": "Personal",
                    "valida": len(errs) == 0,
                    "errores": errs,
                    "resumen": f"Personal · {nom} ({rol})",
                    "monto_usd": float(_q2(sueldo or 0)),
                    "datos": {
                        "subtipo": "PERSONAL",
                        "nombre": nom,
                        "username": str(d.get("username") or d.get("usuario") or "").strip().lower(),
                        "rol": rol,
                        "categoria_nomina": str(d.get("categoria_nomina") or "ASESOR").strip().upper(),
                        "sucursal_id": suc.id if suc else None,
                        "telefono": str(d.get("telefono") or "").strip(),
                        "email_opcional": str(d.get("email_opcional") or "").strip().lower(),
                        "tiene_acceso_sistema": _parse_bool(d.get("tiene_acceso_sistema"), False),
                        "sueldo_base_usd": float(_q2(sueldo or 0)),
                    },
                }
            )
        if "Socios" in wb.sheetnames:
            ws_soc = wb["Socios"]
            suma_pct = Decimal("0.00")
            for nro, d in _leer_hoja_dict(ws_soc):
                errs = []
                nom = str(d.get("nombre_socio") or "").strip()
                pct = _parse_dec(d.get("porcentaje_participacion"))
                activo = _parse_bool(d.get("activo"), True)
                if not nom:
                    errs.append("nombre_socio obligatorio")
                if pct is None or pct <= 0 or pct > 100:
                    errs.append("porcentaje_participacion debe estar entre 0 y 100")
                elif activo:
                    suma_pct += _q2(pct)
                filas_out.append(
                    {
                        "fila": nro,
                        "hoja": "Socios",
                        "valida": len(errs) == 0,
                        "errores": errs,
                        "resumen": f"Socio · {nom} ({float(pct or 0):.2f}%)",
                        "monto_usd": 0.0,
                        "datos": {
                            "subtipo": "SOCIO",
                            "nombre_socio": nom,
                            "porcentaje_participacion": float(_q2(pct or 0)),
                            "activo": activo,
                        },
                    }
                )
            if any(f["datos"]["subtipo"] == "SOCIO" and f["datos"]["activo"] for f in filas_out):
                if abs(suma_pct - Decimal("100.00")) > Decimal("0.02"):
                    errores_globales.append(
                        f"La suma de porcentajes de socios activos debe ser exactamente 100.00% (actual: {suma_pct}%)."
                    )

    validas = sum(1 for f in filas_out if f["valida"])
    con_errores = len(filas_out) - validas + len(errores_globales)
    total_monto = round(sum(float(f["monto_usd"]) for f in filas_out if f["valida"]), 2)
    return {
        "tipo": tipo,
        "total_filas": len(filas_out),
        "validas": validas,
        "con_errores": con_errores,
        "errores_globales": errores_globales,
        "total_monto_usd": total_monto,
        "filas": filas_out,
    }


@enrutador.post("/importar/{tipo}/preview")
async def preview_importar_apertura(
    tipo: str,
    archivo: UploadFile = File(...),
    _usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    contenido = await archivo.read()
    return _validar_planilla(tipo, contenido, bd)


@enrutador.post("/importar/{tipo}/confirmar", status_code=status.HTTP_201_CREATED)
async def confirmar_importar_apertura(
    tipo: str,
    archivo: UploadFile = File(...),
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    contenido = await archivo.read()
    prev = _validar_planilla(tipo, contenido, bd)
    if prev["con_errores"] > 0 or prev["validas"] == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "No se puede confirmar la carga: existen errores de validación o el archivo está vacío. "
                + "; ".join(prev["errores_globales"])
            ).strip(),
        )

    filas_validas = [f["datos"] for f in prev["filas"] if f["valida"]]
    total_asiento = Decimal("0.00")

    try:
        if tipo == "saldos_cajas_bancos":
            tasa_encontrada: Decimal | None = None
            for d in filas_validas:
                if d["tasa_bcv_apertura"] > 0:
                    tasa_encontrada = Decimal(str(d["tasa_bcv_apertura"]))
                    break
            if tasa_encontrada is not None and tasa_encontrada > 0:
                tasa_row = bd.query(TasaDiaria).filter(TasaDiaria.fecha == FECHA_CORTE_APERTURA).first()
                if tasa_row is None:
                    bd.add(
                        TasaDiaria(
                            fecha=FECHA_CORTE_APERTURA,
                            tasa_bcv=tasa_encontrada,
                            tasa_usdt=tasa_encontrada,
                            recargo_porcentaje=Decimal("0.00"),
                            publicado_por_id=usuario_actual.id,
                            nota="Tasa BCV fijada desde planilla de apertura",
                        )
                    )
                else:
                    tasa_row.tasa_bcv = tasa_encontrada
                    tasa_row.tasa_usdt = tasa_encontrada
                bd.flush()

            for d in filas_validas:
                nombre_inst = d["instrumento_o_cuenta"]
                inst = (
                    bd.query(InstrumentoFinanciero)
                    .filter(func.lower(InstrumentoFinanciero.nombre) == nombre_inst.lower())
                    .first()
                )
                if inst is None:
                    suc_inst = _resolver_sucursal(bd, d["sucursal"]) if d["sucursal"] else None
                    inst = InstrumentoFinanciero(
                        nombre=nombre_inst,
                        moneda=MonedaInstrumento.BS.value if d["moneda"] == "BS" else MonedaInstrumento.USD.value,
                        tipo_precio="REGULAR" if d["moneda"] == "BS" else "PROMO",
                        tipo_instrumento=d["tipo"] or "OTRO",
                        sucursal_id=suc_inst.id if suc_inst else None,
                        requiere_verificacion=False,
                        liquida_en_bs=(d["moneda"] == "BS"),
                        saldo_inicial=_q2(d["saldo_inicial"]),
                        activo=True,
                    )
                    bd.add(inst)
                    bd.flush()
                else:
                    inst.saldo_inicial = _q2((inst.saldo_inicial or Decimal("0")) + Decimal(str(d["saldo_inicial"])))

                monto_orig = _q2(d["saldo_inicial"])
                equiv_usd = _q2(d["equiv_usd"])
                if monto_orig > 0:
                    tasa_uso = Decimal(str(d["tasa_bcv_apertura"] or tasa_encontrada or 1))
                    bd.add(
                        Pago(
                            venta_id=None,
                            instrumento_id=inst.id,
                            fecha=FECHA_CORTE_APERTURA,
                            tipo_movimiento=TipoMovimientoPago.INGRESO.value,
                            tipo_documento="APERTURA",
                            monto_moneda_origen=monto_orig,
                            moneda=inst.moneda,
                            tasa_bcv_dia=tasa_uso,
                            tasa_usdt_dia=tasa_uso,
                            usd_nominal=equiv_usd,
                            usd_real=equiv_usd,
                            cubre_promo_usd=equiv_usd,
                            referencia=f"APERTURA-{FECHA_APERTURA_OFICIAL}",
                            estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
                            verificado_por_id=usuario_actual.id,
                            origen_tipo="APERTURA_CAJAS_BANCOS",
                            nota=d["observaciones"] or f"Saldo inicial apertura {FECHA_APERTURA_OFICIAL}",
                        )
                    )
                    total_asiento += equiv_usd

            if total_asiento > 0:
                crear_asiento_contable(
                    bd=bd,
                    usuario=usuario_actual,
                    fecha_op=FECHA_CORTE_APERTURA,
                    descripcion="Asiento de Apertura · Saldos iniciales de Cajas y Bancos al 01/12/2026",
                    origen_tipo="APERTURA_CAJAS_BANCOS",
                    origen_id=FECHA_APERTURA_OFICIAL,
                    lineas=[
                        {"cuenta_codigo": "1.1.01", "debe_usd": total_asiento, "haber_usd": Decimal("0"), "nota": "Saldos iniciales Cajas/Bancos"},
                        {"cuenta_codigo": "3.1.01", "debe_usd": Decimal("0"), "haber_usd": total_asiento, "nota": "Capital inicial de apertura"},
                    ],
                )

        elif tipo == "inventario_equipos":
            total_listos = Decimal("0.00")
            total_prep = Decimal("0.00")
            for d in filas_validas:
                costo = _q2(d["costo_acumulado_usd"])
                eq = Equipo(
                    serial=d["serial"],
                    modelo=d["modelo"],
                    configuracion=d["configuracion"],
                    ubicacion_id=d["sucursal_id"],
                    estado=d["estado_actual"],
                    grado_estetico=d["condicion_fisica"],
                    costo_compra_usd=costo,
                    costo_flete_usd=Decimal("0.00"),
                    costo_taller_usd=Decimal("0.00"),
                    primer_costo_usd=costo,
                    costo_final_usd=costo,
                    precio_promo_usd=_q2(d["precio_promo_usd"]),
                    es_consignacion=bool(d["es_consignacion"]),
                    consignante_nombre=d["proveedor_consignacion"],
                    fecha_recepcion=FECHA_CORTE_APERTURA,
                    nota=d["observaciones"],
                )
                bd.add(eq)
                bd.flush()
                bd.add(
                    MovimientoInventario(
                        tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                        articulo_id=None,
                        equipo_id=eq.id,
                        sucursal_id=d["sucursal_id"],
                        cantidad=1,
                        costo_unitario_usd=costo,
                        documento_ref=f"APERTURA-{FECHA_APERTURA_OFICIAL}",
                        motivo="Inventario inicial de apertura 01/12/2026",
                        usuario_id=usuario_actual.id,
                    )
                )
                if not d["es_consignacion"] and costo > 0:
                    if d["estado_actual"] == "LISTO":
                        total_listos += costo
                    else:
                        total_prep += costo

            total_asiento = _q2(total_listos + total_prep)
            if total_asiento > 0:
                lineas = []
                if total_listos > 0:
                    lineas.append({"cuenta_codigo": "1.1.03", "debe_usd": total_listos, "haber_usd": Decimal("0"), "nota": "Equipos LISTOS de apertura"})
                if total_prep > 0:
                    lineas.append({"cuenta_codigo": "1.1.04", "debe_usd": total_prep, "haber_usd": Decimal("0"), "nota": "Equipos en preparación/hospital de apertura"})
                lineas.append({"cuenta_codigo": "3.1.01", "debe_usd": Decimal("0"), "haber_usd": total_asiento, "nota": "Capital inicial inventario equipos"})
                crear_asiento_contable(
                    bd=bd,
                    usuario=usuario_actual,
                    fecha_op=FECHA_CORTE_APERTURA,
                    descripcion="Asiento de Apertura · Inventario inicial de equipos propios al 01/12/2026",
                    origen_tipo="APERTURA_INV_EQUIPOS",
                    origen_id=FECHA_APERTURA_OFICIAL,
                    lineas=lineas,
                )

        elif tipo == "inventario_componentes":
            from app.utils.sku import generar_sku_desde_descripcion

            for d in filas_validas:
                sku_final = str(d.get("sku") or "").strip().upper()
                if not sku_final:
                    sku_final = generar_sku_desde_descripcion(
                        bd,
                        d["nombre"],
                        categoria=d.get("categoria"),
                    )
                art = (
                    bd.query(CatalogoArticulo)
                    .filter(func.upper(CatalogoArticulo.sku) == sku_final.upper())
                    .first()
                )
                tipo_art = (
                    TipoArticulo.ACCESORIO.value
                    if d["categoria"] == "ACCESORIO"
                    else TipoArticulo.COMPONENTE.value
                )
                if art is None:
                    art = CatalogoArticulo(
                        sku=sku_final,
                        descripcion=d["nombre"],
                        tipo=tipo_art,
                        categoria=d["categoria"],
                        activo=True,
                    )
                    bd.add(art)
                    bd.flush()
                    bd.add(
                        CatalogoPrecio(
                            articulo_id=art.id,
                            fecha_vigencia=FECHA_CORTE_APERTURA,
                            costo_referencia_usd=_q2(d["costo_unitario_usd"]),
                            precio_promo_usd=_q2(d["precio_venta_usd"]),
                            creado_por_id=usuario_actual.id,
                        )
                    )
                costo_u = _q2(d["costo_unitario_usd"])
                cant = int(d["cantidad_inicial"])
                bd.add(
                    MovimientoInventario(
                        tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                        articulo_id=art.id,
                        equipo_id=None,
                        sucursal_id=d["sucursal_id"],
                        cantidad=cant,
                        costo_unitario_usd=costo_u,
                        documento_ref=f"APERTURA-{FECHA_APERTURA_OFICIAL}",
                        motivo=d["observaciones"] or "Stock inicial de componentes 01/12/2026",
                        usuario_id=usuario_actual.id,
                    )
                )
                total_asiento += _q2(costo_u * cant)

            if total_asiento > 0:
                crear_asiento_contable(
                    bd=bd,
                    usuario=usuario_actual,
                    fecha_op=FECHA_CORTE_APERTURA,
                    descripcion="Asiento de Apertura · Inventario inicial de componentes y accesorios al 01/12/2026",
                    origen_tipo="APERTURA_INV_COMPONENTES",
                    origen_id=FECHA_APERTURA_OFICIAL,
                    lineas=[
                        {"cuenta_codigo": "1.1.05", "debe_usd": total_asiento, "haber_usd": Decimal("0"), "nota": "Componentes y accesorios de apertura"},
                        {"cuenta_codigo": "3.1.01", "debe_usd": Decimal("0"), "haber_usd": total_asiento, "nota": "Capital inicial inventario componentes"},
                    ],
                )

        elif tipo == "cxc_cashea":
            seq_vta = bd.query(Venta).count()
            for d in filas_validas:
                cli = (
                    bd.query(Tercero)
                    .filter(func.lower(Tercero.nombre) == d["cliente_nombre"].lower())
                    .first()
                )
                if cli is None:
                    cli = Tercero(
                        nombre=d["cliente_nombre"],
                        tipo=TipoTercero.CLIENTE.value,
                        rif_cedula=d["cliente_documento"],
                        activo=True,
                    )
                    bd.add(cli)
                    bd.flush()

                monto = _q2(d["monto_financiado_usd"])
                neto = _q2(d["neto_esperado_usd"])
                es_cashea = d["tipo"] == "CASHEA_PENDIENTE"
                seq_vta += 1
                num_vta = f"AP-CXC-{seq_vta:04d}-{secrets.token_hex(2).upper()}"
                fecha_orig = _parse_date(d["fecha_venta_original"], FECHA_CORTE_APERTURA) or FECHA_CORTE_APERTURA

                vta = Venta(
                    numero_venta=num_vta,
                    sucursal_id=d["sucursal_id"],
                    fecha=fecha_orig,
                    cliente_id=cli.id,
                    total_promo_usd=monto,
                    total_regular_usd=monto,
                    es_cashea=es_cashea,
                    numero_orden_cashea=d["cashea_numero_orden"] if es_cashea else None,
                    cashea_financiado_usd=monto if es_cashea else Decimal("0.00"),
                    cashea_neto_por_cobrar_usd=neto if es_cashea else Decimal("0.00"),
                    estado=EstadoVenta.CUADRADA.value,
                    nota=f"Saldo inicial apertura ({d['nro_nota_anterior'] or 'S/N'}). {d['observaciones']}".strip(),
                    creado_por_id=usuario_actual.id,
                )
                bd.add(vta)
                bd.flush()

                cxc = CuentaPorCobrar(
                    venta_id=vta.id,
                    tipo=TipoCuentaPorCobrar.CASHEA.value if es_cashea else TipoCuentaPorCobrar.CLIENTE.value,
                    cliente_id=cli.id,
                    monto_original_usd=monto,
                    saldo_pendiente_usd=monto,
                    estado=EstadoCuentaPorCobrar.PENDIENTE.value,
                )
                bd.add(cxc)
                bd.flush()

                if es_cashea:
                    bd.add(
                        VentaCasheaFinanzas(
                            venta_id=vta.id,
                            cxc_id=cxc.id,
                            sucursal_id=d["sucursal_id"],
                            cliente_id=cli.id,
                            fecha_venta=fecha_orig,
                            numero_nota=d["nro_nota_anterior"] or num_vta,
                            numero_orden_cashea=d["cashea_numero_orden"],
                            total_precio_regular_usd=monto,
                            monto_financiado_usd=monto,
                            cashea_neto_por_cobrar_usd=neto,
                            estado="PENDIENTE",
                        )
                    )
                total_asiento += monto

            if total_asiento > 0:
                crear_asiento_contable(
                    bd=bd,
                    usuario=usuario_actual,
                    fecha_op=FECHA_CORTE_APERTURA,
                    descripcion="Asiento de Apertura · Saldos iniciales CxC y Cashea por cobrar al 01/12/2026",
                    origen_tipo="APERTURA_CXC_CASHEA",
                    origen_id=FECHA_APERTURA_OFICIAL,
                    lineas=[
                        {"cuenta_codigo": "1.1.02", "debe_usd": total_asiento, "haber_usd": Decimal("0"), "nota": "CxC Clientes y Cashea de apertura"},
                        {"cuenta_codigo": "3.1.01", "debe_usd": Decimal("0"), "haber_usd": total_asiento, "nota": "Capital inicial CxC y Cashea"},
                    ],
                )

        elif tipo == "cxp_prestamos":
            total_cxp = Decimal("0.00")
            total_prest = Decimal("0.00")
            seq_pr = bd.query(PrestamoFinanciamiento).count()
            for d in filas_validas:
                if d["subtipo"] == "CXP":
                    monto = _q2(d["monto_pendiente_usd"])
                    fecha_vto = _parse_date(d["fecha_vencimiento"], date(2026, 12, 31)) or date(2026, 12, 31)
                    bd.add(
                        CuentaPorPagar(
                            proveedor_nombre=d["proveedor"],
                            concepto=f"{d['concepto']} {d['observaciones']}".strip() or "Saldo inicial apertura",
                            referencia=d["documento_o_factura"],
                            fecha_vencimiento=fecha_vto,
                            monto_original_usd=monto,
                            monto_pendiente_usd=monto,
                            estado="PENDIENTE",
                            origen_tipo="APERTURA_CXP",
                        )
                    )
                    total_cxp += monto
                else:
                    cap = _q2(d["capital_pendiente_usd"])
                    seq_pr += 1
                    tasa_anual = Decimal(str(d["tasa_interes_anual_pct"] or 0))
                    tasa_mensual = _q2(tasa_anual / Decimal("12")) if tasa_anual > 0 else Decimal("0.00")
                    prox_venc = _parse_date(d["proximo_vencimiento"], date(2027, 1, 1)) or date(2027, 1, 1)
                    bd.add(
                        PrestamoFinanciamiento(
                            codigo=f"PR-AP-{seq_pr:04d}-{secrets.token_hex(2).upper()}",
                            acreedor=d["acreedor"],
                            concepto=d["observaciones"] or f"Préstamo inicial apertura ({d['cuotas_restantes']} cuotas)",
                            fecha_desembolso=FECHA_CORTE_APERTURA,
                            fecha_vencimiento=prox_venc,
                            capital_original_usd=cap,
                            saldo_capital_usd=cap,
                            tasa_interes_mensual_pct=tasa_mensual,
                            estado="ACTIVO",
                            creado_por_id=usuario_actual.id,
                        )
                    )
                    total_prest += cap

            total_asiento = _q2(total_cxp + total_prest)
            if total_asiento > 0:
                lineas = [{"cuenta_codigo": "3.1.01", "debe_usd": total_asiento, "haber_usd": Decimal("0"), "nota": "Contrapartida pasivos iniciales"}]
                if total_cxp > 0:
                    lineas.append({"cuenta_codigo": "2.1.01", "debe_usd": Decimal("0"), "haber_usd": total_cxp, "nota": "CxP Proveedores de apertura"})
                if total_prest > 0:
                    lineas.append({"cuenta_codigo": "2.2.01", "debe_usd": Decimal("0"), "haber_usd": total_prest, "nota": "Préstamos iniciales de apertura"})
                crear_asiento_contable(
                    bd=bd,
                    usuario=usuario_actual,
                    fecha_op=FECHA_CORTE_APERTURA,
                    descripcion="Asiento de Apertura · Saldos iniciales CxP Proveedores y Préstamos al 01/12/2026",
                    origen_tipo="APERTURA_CXP_PRESTAMOS",
                    origen_id=FECHA_APERTURA_OFICIAL,
                    lineas=lineas,
                )

        elif tipo == "personal_nomina_socios":
            socios_registrados: list[dict[str, Any]] = []
            for d in filas_validas:
                if d["subtipo"] == "PERSONAL":
                    u = (
                        bd.query(Usuario)
                        .filter(func.lower(Usuario.nombre) == d["nombre"].lower())
                        .first()
                    )
                    if u is None:
                        tiene_acc = bool(d["tiene_acceso_sistema"])
                        uname = d["username"] or d["nombre"].lower().replace(" ", ".")
                        if tiene_acc:
                            dup = bd.query(Usuario).filter(func.lower(Usuario.usuario) == uname).first()
                            if dup is not None:
                                uname = f"{uname}.{secrets.token_hex(2)}"
                        u = Usuario(
                            nombre=d["nombre"],
                            usuario=uname if tiene_acc else None,
                            correo=d["email_opcional"] or None,
                            clave_hash=generar_hash_clave("Alfa2026!") if tiene_acc else None,
                            rol=d["rol"],
                            cargo=d["categoria_nomina"],
                            sucursal_id=d["sucursal_id"],
                            telefono=d["telefono"],
                            salario_base_usd=_q2(d["sueldo_base_usd"]),
                            fecha_ingreso=FECHA_CORTE_APERTURA,
                            tiene_acceso=tiene_acc,
                            activo=True,
                        )
                        bd.add(u)
                        bd.flush()
                    else:
                        u.cargo = d["categoria_nomina"]
                        u.salario_base_usd = _q2(d["sueldo_base_usd"])
                        if d["sucursal_id"]:
                            u.sucursal_id = d["sucursal_id"]
                        if d["telefono"]:
                            u.telefono = d["telefono"]
                else:
                    socios_registrados.append(
                        {
                            "nombre_socio": d["nombre_socio"],
                            "porcentaje_participacion": d["porcentaje_participacion"],
                            "activo": d["activo"],
                        }
                    )

            if socios_registrados:
                bd.add(
                    AuditLog(
                        usuario_id=usuario_actual.id,
                        usuario_nombre=usuario_actual.nombre,
                        rol=usuario_actual.rol,
                        modulo="APERTURA",
                        accion="COMPOSICION_SOCIOS_APERTURA",
                        entidad_id=FECHA_APERTURA_OFICIAL,
                        datos_anteriores_json="{}",
                        datos_nuevos_json=json.dumps({"socios": socios_registrados}, ensure_ascii=False),
                    )
                )

        bd.add(
            AuditLog(
                usuario_id=usuario_actual.id,
                usuario_nombre=usuario_actual.nombre,
                rol=usuario_actual.rol,
                modulo="APERTURA",
                accion=f"IMP_{tipo.upper()}"[:30],
                entidad_id=FECHA_APERTURA_OFICIAL,
                datos_anteriores_json="{}",
                datos_nuevos_json=json.dumps(
                    {
                        "tipo": tipo,
                        "filas_importadas": len(filas_validas),
                        "monto_asiento_usd": float(_q2(total_asiento)),
                    },
                    ensure_ascii=False,
                ),
            )
        )
        bd.commit()
    except HTTPException:
        bd.rollback()
        raise
    except Exception as exc:
        bd.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Error atómico al confirmar la carga de apertura '{tipo}': {exc}",
        ) from exc

    return {
        "estado": "CONFIRMADO",
        "tipo": tipo,
        "filas_importadas": len(filas_validas),
        "monto_asiento_usd": float(_q2(total_asiento)),
        "fecha_contable": FECHA_APERTURA_OFICIAL,
    }


class ResetCeroEntrada(BaseModel):
    password: str = Field(min_length=1)
    frase_confirmacion: str = Field(min_length=1)


@enrutador.post("/reset-cero")
def ejecutar_reset_en_cero(
    datos: ResetCeroEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Limpia toda la data transaccional para arranque en cero, preservando catálogo, cuentas, sucursales y usuarios."""
    if not usuario_actual.clave_hash or not verificar_clave(datos.password, usuario_actual.clave_hash):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Contraseña de administrador incorrecta.")
    if datos.frase_confirmacion.strip().upper() != FRASE_CONFIRMACION_RESET:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Frase de confirmación inválida. Escribe exactamente: {FRASE_CONFIRMACION_RESET}",
        )

    from app.rutas.recuperacion_clave import SolicitudRecuperacionClave

    eliminados: dict[str, int] = {}
    modelos_orden = [
        ("solicitudes_recuperacion_clave", SolicitudRecuperacionClave),
        ("vueltos_pago_movil", VueltoPagoMovil),
        ("venta_cashea_finanzas", VentaCasheaFinanzas),
        ("cuentas_por_cobrar", CuentaPorCobrar),
        ("cuentas_por_pagar", CuentaPorPagar),
        ("notas_credito", NotaCredito),
        ("devoluciones_garantia", DevolucionGarantia),
        ("ventas_detalle", VentaDetalle),
        ("pagos", Pago),
        ("liquidaciones_comisiones", LiquidacionComision),
        ("ventas", Venta),
        ("cotizaciones_detalle", CotizacionDetalle),
        ("cotizaciones", Cotizacion),
        ("traslados_detalle", TrasladoDetalle),
        ("traslados", Traslado),
        ("ajustes_inventario", AjusteInventario),
        ("preparaciones_componentes", PreparacionComponente),
        ("preparaciones", Preparacion),
        ("repuestos_solicitados", RepuestoSolicitado),
        ("ordenes_recepcion_tecnica", OrdenRecepcionTecnica),
        ("casos_postventa", CasoPostventa),
        ("equipo_componentes_instalados", EquipoComponenteInstalado),
        ("historial_estados_equipo", HistorialEstadoEquipo),
        ("movimientos_inventario", MovimientoInventario),
        ("equipos", Equipo),
        ("compras_internacionales_lotes", CompraInternacionalLote),
        ("lotes_transito_items", LoteTransitoItem),
        ("lotes_transito", LoteTransito),
        ("compras_componentes", CompraComponente),
        ("compras", Compra),
        ("guias_importacion", GuiaImportacion),
        ("prestamos_pagos", PrestamoPago),
        ("prestamos_financiamientos", PrestamoFinanciamiento),
        ("nomina_detalles", NominaDetalle),
        ("nominas", Nomina),
        ("retenciones_fiscales", RetencionFiscal),
        ("facturas_gastos_fiscales", FacturaGastoFiscal),
        ("obligaciones_legales", ObligacionLegal),
        ("conciliaciones_bancarias", ConciliacionBancaria),
        ("extractos_bancarios", ExtractoBancario),
        ("movimientos_tesoreria", MovimientoTesoreria),
        ("activos_fijos", ActivoFijo),
        ("contratos_polizas", ContratoPoliza),
        ("cierres_diarios", CierreDiario),
        ("cierres_mensuales", CierreMensual),
        ("asientos_detalle", AsientoDetalle),
        ("asientos_contables", AsientoContable),
    ]

    bd.execute(guias_compras.delete())
    for etiqueta, modelo in modelos_orden:
        eliminados[etiqueta] = bd.query(modelo).delete(synchronize_session=False)

    for inst in bd.query(InstrumentoFinanciero).all():
        inst.saldo_inicial = Decimal("0")

    bd.add(
        AuditLog(
            usuario_id=usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            rol=usuario_actual.rol,
            modulo="APERTURA",
            accion="RESET_APERTURA_CERO",
            entidad_id="SISTEMA",
            datos_anteriores_json="{}",
            datos_nuevos_json=json.dumps({"total_eliminados": sum(eliminados.values())}, ensure_ascii=False),
        )
    )
    bd.commit()

    return {
        "mensaje": "Sistema reiniciado en cero correctamente. Listo para carga inicial de apertura.",
        "total_registros_eliminados": sum(eliminados.values()),
        "detalle": eliminados,
    }


class SaldoInicialItem(BaseModel):
    instrumento_id: int
    saldo_inicial: Decimal = Field(ge=Decimal("0"))


class CargaSaldosInicialesEntrada(BaseModel):
    fecha_apertura: date | None = None
    saldos: list[SaldoInicialItem] = Field(min_length=1)


@enrutador.post("/cargar-saldos-iniciales")
def cargar_saldos_iniciales_apertura(
    datos: CargaSaldosInicialesEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Actualiza saldos iniciales de cajas/bancos y genera el asiento de apertura cuadrado (1.1.01 vs 3.1.01)."""
    fecha_op = datos.fecha_apertura or obtener_fecha_hoy()
    tasa = bd.query(TasaDiaria).filter(TasaDiaria.fecha == fecha_op).first() or bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()
    tasa_bcv = Decimal(tasa.tasa_bcv) if tasa and tasa.tasa_bcv else Decimal("1")

    total_usd = Decimal("0")
    actualizados = 0
    for item in datos.saldos:
        inst = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == item.instrumento_id).first()
        if inst is None:
            continue
        inst.saldo_inicial = _q2(item.saldo_inicial)
        actualizados += 1
        s_usd = _q2(inst.saldo_inicial / tasa_bcv) if (inst.moneda == MonedaInstrumento.BS.value and tasa_bcv > 0) else inst.saldo_inicial
        total_usd += s_usd

    asiento_id = None
    if total_usd > Decimal("0"):
        asiento = crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=fecha_op,
            descripcion=f"Asiento de Apertura · Saldos Iniciales de Cajas y Bancos ({actualizados} cuentas)",
            origen_tipo="APERTURA_SALDOS",
            origen_id=fecha_op.isoformat(),
            lineas=[
                {"cuenta_codigo": "1.1.01", "debe_usd": total_usd, "haber_usd": 0, "nota": "Disponibilidad inicial en cajas y bancos"},
                {"cuenta_codigo": "3.1.01", "debe_usd": 0, "haber_usd": total_usd, "nota": "Capital inicial de apertura"},
            ],
        )
        asiento_id = asiento.id

    bd.commit()
    return {
        "mensaje": f"Saldos iniciales guardados para {actualizados} cuentas.",
        "cuentas_actualizadas": actualizados,
        "total_usd": float(_q2(total_usd)),
        "asiento_id": asiento_id,
    }
