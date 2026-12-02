"""
Módulo de Inventario de Activos Fijos por Tienda y Almacén (Alfa Importaciones).
- Usa dinámicamente las sedes y almacenes registrados en la tabla `sucursales`.
- RBAC estricto: DIRECCION y ADMINISTRACION con control total; 403 Forbidden para roles operativos.
- Contabilidad automática en Balance General (1.2.01 Propiedad, Planta y Equipo):
  * Apertura / Existente (es_apertura_inicial=True): Debe 1.2.01 / Haber 3.1.01 (sin tocar cajas ni P&L).
  * Compra Nueva (es_apertura_inicial=False): Debe 1.2.01 / Haber 1.1.01 (instrumento líquido) o 2.1.01 (CxP).
  * Desincorporación / Baja: Debe 7.3.02 / Haber 1.2.01 con motivo obligatorio.
- Plantilla Excel oficial con desplegables dinámicos, Importación Masiva en 2 Pasos,
  Traslados con Comprobante PDF, Reporte Excel y Acta PDF por Sede/Almacén.
"""
from __future__ import annotations

import io
import json
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.configuracion import configuracion
from app.modelos import EstadoSucursal, Sucursal, TasaDiaria, Usuario
from app.modelos_admin import ActivoFijo, ActivoFijoMovimiento, AuditLog, FacturaGastoFiscal
from app.modelos_finanzas import (
    EstadoVerificacionPago,
    InstrumentoFinanciero,
    MonedaInstrumento,
    Pago,
    TipoDocumentoPago,
    TipoMovimientoPago,
)
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import requerir_admin
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.servicios.contabilidad import crear_asiento_contable
from app.servicios.instrumentos import exigir_instrumento_liquido

enrutador = APIRouter(prefix="/api/activos-fijos", tags=["Inventario de Activos Fijos"])

CATEGORIAS_ACTIVO = [
    "MOBILIARIO_EQUIPO",
    "COMPUTACION_OFICINA",
    "HERRAMIENTAS_TALLER",
    "AIRE_REFRIGERACION",
    "SEGURIDAD_CAMARAS",
    "TV_SENALIZACION",
    "VEHICULOS",
    "OTROS",
]

ESTADOS_ACTIVO = [
    "OPERATIVO",
    "EN_MANTENIMIENTO",
    "DANADO",
    "DESINCORPORADO",
]

COLUMNAS_PLANTILLA = [
    "sucursal_o_almacen",
    "ubicacion_interna",
    "codigo_activo (opcional)",
    "categoria",
    "descripcion",
    "marca",
    "modelo",
    "serial",
    "cantidad",
    "costo_unitario_usd",
    "estado",
    "fecha_adquisicion",
    "responsable",
    "observaciones",
]


def _q2(v: Decimal | float | int | str) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(v: Decimal | float | int | str) -> float:
    return float(_q2(v))


def _ahora_caracas() -> datetime:
    return datetime.now(ZoneInfo(configuracion.ZONA_HORARIA))


def _tasa_bcv_hoy(bd: Session) -> Decimal:
    t = bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()
    return Decimal(t.tasa_bcv) if (t and t.tasa_bcv and t.tasa_bcv > 0) else Decimal("1")


def _siguiente_codigo_af(bd: Session, usados_en_lote: set[str] | None = None) -> str:
    existentes = {r[0].upper() for r in bd.query(ActivoFijo.codigo_activo).all() if r[0]}
    if usados_en_lote:
        existentes |= usados_en_lote
    n = 1
    while True:
        cand = f"AF-{n:04d}"
        if cand not in existentes:
            if usados_en_lote is not None:
                usados_en_lote.add(cand)
            return cand
        n += 1


def _serializar_activo(af: ActivoFijo) -> dict[str, Any]:
    cant = int(af.cantidad or 1)
    c_unit = Decimal(af.costo_unitario_usd or 0)
    v_tot = Decimal(af.valor_total_usd or 0)
    if v_tot == Decimal("0") and Decimal(af.costo_usd or 0) > Decimal("0"):
        v_tot = Decimal(af.costo_usd)
    if c_unit == Decimal("0") and v_tot > Decimal("0") and cant > 0:
        c_unit = _q2(v_tot / Decimal(cant))
    return {
        "id": af.id,
        "codigo_activo": af.codigo_activo,
        "sucursal_id": af.sucursal_id,
        "sucursal": af.sucursal.nombre if af.sucursal else "Sin asignar",
        "ubicacion_interna": af.ubicacion_interna or "",
        "categoria": af.categoria or "OTROS",
        "descripcion": af.descripcion,
        "marca": af.marca or "",
        "modelo": af.modelo or "",
        "serial": af.serial or "",
        "cantidad": cant,
        "costo_unitario_usd": _r2(c_unit),
        "valor_total_usd": _r2(v_tot),
        "estado": af.estado or "OPERATIVO",
        "fecha_adquisicion": af.fecha_compra.isoformat() if af.fecha_compra else None,
        "responsable": af.responsable or "",
        "es_apertura_inicial": bool(getattr(af, "es_apertura_inicial", True)),
        "observaciones": af.observaciones or "",
        "creado_en": af.creado_en.isoformat() if af.creado_en else None,
        "actualizado_en": af.actualizado_en.isoformat() if af.actualizado_en else None,
    }


def _normalizar_fecha(val: Any) -> date:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val or "").strip()
    if not s:
        return obtener_fecha_hoy()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return obtener_fecha_hoy()


# =============================================================================
# ESQUEMAS DE ENTRADA
# =============================================================================


class ActivoFijoCrearEntrada(BaseModel):
    codigo_activo: str = Field(default="", max_length=40)
    sucursal_id: int
    ubicacion_interna: str = Field(default="", max_length=120)
    categoria: str = Field(default="MOBILIARIO_EQUIPO", max_length=80)
    descripcion: str = Field(min_length=2, max_length=255)
    marca: str = Field(default="", max_length=100)
    modelo: str = Field(default="", max_length=120)
    serial: str = Field(default="", max_length=120)
    cantidad: int = Field(default=1, ge=1)
    costo_unitario_usd: Decimal = Field(ge=Decimal("0"))
    estado: str = Field(default="OPERATIVO", max_length=25)
    fecha_adquisicion: date | None = None
    responsable: str = Field(default="", max_length=150)
    es_apertura_inicial: bool = True
    forma_pago: str = Field(default="CONTADO", max_length=20)  # CONTADO | CXP (solo si es_apertura_inicial=False)
    instrumento_pago_id: int | None = None
    proveedor_nombre: str = Field(default="", max_length=160)
    referencia_pago: str = Field(default="", max_length=120)
    observaciones: str = Field(default="", max_length=500)


class ActivoFijoActualizarEntrada(BaseModel):
    sucursal_id: int | None = None
    ubicacion_interna: str | None = Field(default=None, max_length=120)
    categoria: str | None = Field(default=None, max_length=80)
    descripcion: str | None = Field(default=None, min_length=2, max_length=255)
    marca: str | None = Field(default=None, max_length=100)
    modelo: str | None = Field(default=None, max_length=120)
    serial: str | None = Field(default=None, max_length=120)
    cantidad: int | None = Field(default=None, ge=1)
    costo_unitario_usd: Decimal | None = Field(default=None, ge=Decimal("0"))
    estado: str | None = Field(default=None, max_length=25)
    fecha_adquisicion: date | None = None
    responsable: str | None = Field(default=None, max_length=150)
    observaciones: str | None = Field(default=None, max_length=500)
    motivo_cambio: str = Field(default="", max_length=300)


class ActivoFijoTrasladarEntrada(BaseModel):
    sucursal_destino_id: int
    ubicacion_interna: str | None = Field(default=None, max_length=120)
    responsable: str | None = Field(default=None, max_length=150)
    motivo: str = Field(min_length=3, max_length=300)


class FilaImportarActivoEntrada(BaseModel):
    sucursal_id: int
    ubicacion_interna: str = ""
    codigo_activo: str = ""
    categoria: str = "MOBILIARIO_EQUIPO"
    descripcion: str
    marca: str = ""
    modelo: str = ""
    serial: str = ""
    cantidad: int = 1
    costo_unitario_usd: Decimal = Decimal("0")
    estado: str = "OPERATIVO"
    fecha_adquisicion: date | None = None
    responsable: str = ""
    observaciones: str = ""


class ConfirmarImportacionActivosEntrada(BaseModel):
    filas: list[FilaImportarActivoEntrada] = Field(min_length=1)


# =============================================================================
# 1. LISTAR + RESUMEN POR SEDE/ALMACÉN
# =============================================================================


@enrutador.get("")
def listar_activos_fijos(
    sucursal_id: int | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    categoria: str | None = Query(default=None),
    estado: str | None = Query(default=None),
    q: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    sucursales_activas = (
        bd.query(Sucursal)
        .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
        .order_by(Sucursal.id.asc())
        .all()
    )

    consulta = bd.query(ActivoFijo).options(joinedload(ActivoFijo.sucursal))
    if sucursal_id is not None:
        consulta = consulta.filter(ActivoFijo.sucursal_id == sucursal_id)
    elif sucursal and sucursal.strip():
        s_match = next(
            (s for s in sucursales_activas if s.nombre.strip().lower() == sucursal.strip().lower()),
            None,
        )
        if s_match:
            consulta = consulta.filter(ActivoFijo.sucursal_id == s_match.id)
    if categoria and categoria.strip():
        consulta = consulta.filter(ActivoFijo.categoria == categoria.strip().upper())
    if estado and estado.strip():
        consulta = consulta.filter(ActivoFijo.estado == estado.strip().upper())
    if q and q.strip():
        patron = f"%{q.strip()}%"
        consulta = consulta.filter(
            or_(
                ActivoFijo.codigo_activo.ilike(patron),
                ActivoFijo.descripcion.ilike(patron),
                ActivoFijo.serial.ilike(patron),
                ActivoFijo.marca.ilike(patron),
                ActivoFijo.modelo.ilike(patron),
                ActivoFijo.responsable.ilike(patron),
            )
        )

    items = consulta.order_by(ActivoFijo.id.desc()).all()

    # Resumen global por sede/almacén (activos no desincorporados)
    todos_activos = (
        bd.query(ActivoFijo)
        .options(joinedload(ActivoFijo.sucursal))
        .filter(ActivoFijo.estado != "DESINCORPORADO")
        .all()
    )
    mapa_sede: dict[int, dict[str, Any]] = {
        s.id: {
            "sucursal_id": s.id,
            "sucursal": s.nombre,
            "cantidad_registros": 0,
            "cantidad_unidades": 0,
            "valor_total_usd": Decimal("0"),
        }
        for s in sucursales_activas
    }
    total_unidades_global = 0
    total_valor_global = Decimal("0")
    for af in todos_activos:
        cant = int(af.cantidad or 1)
        val = Decimal(af.valor_total_usd or af.costo_usd or 0)
        total_unidades_global += cant
        total_valor_global += val
        if af.sucursal_id in mapa_sede:
            mapa_sede[af.sucursal_id]["cantidad_registros"] += 1
            mapa_sede[af.sucursal_id]["cantidad_unidades"] += cant
            mapa_sede[af.sucursal_id]["valor_total_usd"] += val

    resumen_sedes = [
        {
            "sucursal_id": v["sucursal_id"],
            "sucursal": v["sucursal"],
            "cantidad_registros": v["cantidad_registros"],
            "cantidad_unidades": v["cantidad_unidades"],
            "valor_total_usd": _r2(v["valor_total_usd"]),
        }
        for v in mapa_sede.values()
    ]

    return {
        "totales": {
            "cantidad_registros": len(todos_activos),
            "cantidad_unidades": total_unidades_global,
            "valor_total_usd": _r2(total_valor_global),
        },
        "resumen_por_sede": resumen_sedes,
        "sucursales": [{"id": s.id, "nombre": s.nombre} for s in sucursales_activas],
        "categorias": CATEGORIAS_ACTIVO,
        "estados": ESTADOS_ACTIVO,
        "items": [_serializar_activo(a) for a in items],
    }


# =============================================================================
# 2. REGISTRO INDIVIDUAL + CONTABILIDAD AUTOMÁTICA
# =============================================================================


@enrutador.post("", status_code=status.HTTP_201_CREATED)
def crear_activo_fijo(
    datos: ActivoFijoCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_contabilidad(bd)

    suc = bd.query(Sucursal).filter(Sucursal.id == datos.sucursal_id).first()
    if suc is None:
        raise HTTPException(status_code=404, detail="Sucursal o almacén no encontrado.")

    cat_norm = datos.categoria.strip().upper()
    if cat_norm not in CATEGORIAS_ACTIVO:
        raise HTTPException(status_code=400, detail=f"Categoría '{cat_norm}' inválida.")
    est_norm = datos.estado.strip().upper()
    if est_norm not in ESTADOS_ACTIVO:
        raise HTTPException(status_code=400, detail=f"Estado '{est_norm}' inválido.")

    cod = datos.codigo_activo.strip().upper()
    if cod:
        if bd.query(ActivoFijo).filter(func.upper(ActivoFijo.codigo_activo) == cod).first():
            raise HTTPException(status_code=409, detail=f"El código de activo '{cod}' ya existe.")
    else:
        cod = _siguiente_codigo_af(bd)

    fecha_op = datos.fecha_adquisicion or obtener_fecha_hoy()
    c_unit = _q2(datos.costo_unitario_usd)
    val_total = _q2(c_unit * Decimal(datos.cantidad))

    activo = ActivoFijo(
        codigo_activo=cod,
        sucursal_id=suc.id,
        ubicacion_interna=datos.ubicacion_interna.strip(),
        categoria=cat_norm,
        descripcion=datos.descripcion.strip(),
        marca=datos.marca.strip(),
        modelo=datos.modelo.strip(),
        serial=datos.serial.strip(),
        cantidad=datos.cantidad,
        costo_unitario_usd=c_unit,
        valor_total_usd=val_total,
        costo_usd=val_total,
        fecha_compra=fecha_op,
        vida_util_meses=60,
        estado=est_norm,
        responsable=datos.responsable.strip(),
        es_apertura_inicial=datos.es_apertura_inicial,
        observaciones=datos.observaciones.strip(),
        actualizado_en=_ahora_caracas(),
    )
    bd.add(activo)
    bd.flush()

    # Historial de movimiento ALTA
    bd.add(
        ActivoFijoMovimiento(
            activo_id=activo.id,
            tipo_movimiento="ALTA",
            sucursal_origen="",
            sucursal_destino=suc.nombre,
            usuario_id=usuario_actual.id,
            motivo="Carga inicial / Apertura" if datos.es_apertura_inicial else "Compra nueva de activo fijo",
            fecha=_ahora_caracas(),
        )
    )

    # Asiento contable automático (partida doble)
    if val_total > Decimal("0"):
        if datos.es_apertura_inicial:
            crear_asiento_contable(
                bd=bd,
                usuario=usuario_actual,
                fecha_op=fecha_op,
                descripcion=f"Apertura Activo Fijo {cod} · {activo.descripcion} ({suc.nombre})",
                origen_tipo="ACTIVO_FIJO_APERTURA",
                origen_id=activo.id,
                lineas=[
                    {"cuenta_codigo": "1.2.01", "debe_usd": val_total, "haber_usd": Decimal("0"), "nota": f"Alta apertura {cod}"},
                    {"cuenta_codigo": "3.1.01", "debe_usd": Decimal("0"), "haber_usd": val_total, "nota": f"Capital inicial activo {cod}"},
                ],
            )
        else:
            forma = (datos.forma_pago or "CONTADO").strip().upper()
            tasa = _tasa_bcv_hoy(bd)
            if forma == "CONTADO":
                if not datos.instrumento_pago_id:
                    raise HTTPException(
                        status_code=400,
                        detail="Para compra nueva al contado debes seleccionar la caja o banco de salida.",
                    )
                inst = (
                    bd.query(InstrumentoFinanciero)
                    .filter(InstrumentoFinanciero.id == datos.instrumento_pago_id, InstrumentoFinanciero.activo.is_(True))
                    .first()
                )
                if inst is None:
                    raise HTTPException(status_code=404, detail="Instrumento de pago no encontrado.")
                exigir_instrumento_liquido(inst, "compra de activos fijos")

                monto_orig = _q2(val_total * tasa) if inst.moneda == MonedaInstrumento.BS.value else val_total
                bd.add(
                    Pago(
                        instrumento_id=inst.id,
                        fecha=fecha_op,
                        tipo_movimiento=TipoMovimientoPago.EGRESO.value,
                        tipo_documento=TipoDocumentoPago.GASTO.value,
                        monto_moneda_origen=monto_orig,
                        moneda=inst.moneda,
                        tasa_bcv_dia=tasa,
                        tasa_usdt_dia=tasa,
                        usd_nominal=val_total,
                        usd_real=val_total,
                        cubre_promo_usd=val_total,
                        referencia=datos.referencia_pago.strip() or f"COMPRA-{cod}",
                        estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
                        verificado_por_id=usuario_actual.id,
                        anulado=False,
                        categoria="Compra Activo Fijo",
                        origen_tipo="ACTIVO_FIJO_COMPRA",
                        origen_id=activo.id,
                        nota=f"Compra Activo Fijo {cod} · {activo.descripcion}",
                    )
                )
                cta_haber = "1.1.01"
                nota_haber = f"Pago compra activo {cod} ({inst.nombre})"
            else:
                monto_bs = _q2(val_total * tasa)
                bd.add(
                    FacturaGastoFiscal(
                        rif_proveedor="J-00000000-0",
                        razon_social=(datos.proveedor_nombre.strip() or "Proveedor Activos Fijos")[:180],
                        numero_factura=(datos.referencia_pago.strip() or f"AF-{cod}")[:60],
                        numero_control="",
                        fecha_emision=fecha_op,
                        categoria="COMPRA_ACTIVO_FIJO",
                        base_imponible_bs=Decimal("0"),
                        monto_exento_bs=monto_bs,
                        alicuota_iva=Decimal("0"),
                        monto_iva_bs=Decimal("0"),
                        igtf_bs=Decimal("0"),
                        monto_total_bs=monto_bs,
                        tasa_bcv_fecha=tasa,
                        monto_total_usd=val_total,
                        monto_pagado_usd=Decimal("0"),
                        estado="PENDIENTE",
                        observaciones=f"CxP compra activo fijo {cod} · {activo.descripcion}"[:255],
                        registrado_por_id=usuario_actual.id,
                    )
                )
                cta_haber = "2.1.01"
                nota_haber = f"CxP compra activo {cod}"

            crear_asiento_contable(
                bd=bd,
                usuario=usuario_actual,
                fecha_op=fecha_op,
                descripcion=f"Compra Activo Fijo {cod} · {activo.descripcion} ({suc.nombre})",
                origen_tipo="ACTIVO_FIJO_COMPRA",
                origen_id=activo.id,
                lineas=[
                    {"cuenta_codigo": "1.2.01", "debe_usd": val_total, "haber_usd": Decimal("0"), "nota": f"Compra activo {cod}"},
                    {"cuenta_codigo": cta_haber, "debe_usd": Decimal("0"), "haber_usd": val_total, "nota": nota_haber},
                ],
            )

    bd.add(
        AuditLog(
            usuario_id=usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            rol=usuario_actual.rol,
            modulo="ACTIVOS_FIJOS",
            accion="CREAR",
            entidad_id=str(activo.id),
            datos_anteriores_json="{}",
            datos_nuevos_json=json.dumps({"codigo": cod, "sucursal": suc.nombre, "valor_total_usd": float(val_total)}, ensure_ascii=False),
        )
    )
    bd.commit()
    bd.refresh(activo)
    activo.sucursal = suc
    return _serializar_activo(activo)


# =============================================================================
# 3. EDICIÓN Y DESINCORPORACIÓN / BAJA
# =============================================================================


@enrutador.patch("/{activo_id}")
def actualizar_activo_fijo(
    activo_id: int,
    datos: ActivoFijoActualizarEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_contabilidad(bd)
    activo = (
        bd.query(ActivoFijo)
        .options(joinedload(ActivoFijo.sucursal))
        .filter(ActivoFijo.id == activo_id)
        .first()
    )
    if activo is None:
        raise HTTPException(status_code=404, detail="Activo fijo no encontrado.")

    estado_anterior = activo.estado
    suc_anterior = activo.sucursal.nombre if activo.sucursal else ""

    if datos.sucursal_id is not None and datos.sucursal_id != activo.sucursal_id:
        suc_n = bd.query(Sucursal).filter(Sucursal.id == datos.sucursal_id).first()
        if suc_n is None:
            raise HTTPException(status_code=404, detail="Sucursal destino no encontrada.")
        activo.sucursal_id = suc_n.id
        activo.sucursal = suc_n

    if datos.ubicacion_interna is not None:
        activo.ubicacion_interna = datos.ubicacion_interna.strip()
    if datos.categoria is not None:
        cat_u = datos.categoria.strip().upper()
        if cat_u not in CATEGORIAS_ACTIVO:
            raise HTTPException(status_code=400, detail=f"Categoría '{cat_u}' inválida.")
        activo.categoria = cat_u
    if datos.descripcion is not None:
        activo.descripcion = datos.descripcion.strip()
    if datos.marca is not None:
        activo.marca = datos.marca.strip()
    if datos.modelo is not None:
        activo.modelo = datos.modelo.strip()
    if datos.serial is not None:
        activo.serial = datos.serial.strip()
    if datos.responsable is not None:
        activo.responsable = datos.responsable.strip()
    if datos.observaciones is not None:
        activo.observaciones = datos.observaciones.strip()
    if datos.fecha_adquisicion is not None:
        activo.fecha_compra = datos.fecha_adquisicion

    if datos.cantidad is not None or datos.costo_unitario_usd is not None:
        nueva_cant = datos.cantidad if datos.cantidad is not None else int(activo.cantidad or 1)
        nuevo_cu = _q2(datos.costo_unitario_usd) if datos.costo_unitario_usd is not None else _q2(activo.costo_unitario_usd)
        nuevo_tot = _q2(nuevo_cu * Decimal(nueva_cant))
        activo.cantidad = nueva_cant
        activo.costo_unitario_usd = nuevo_cu
        activo.valor_total_usd = nuevo_tot
        activo.costo_usd = nuevo_tot

    if datos.estado is not None:
        est_u = datos.estado.strip().upper()
        if est_u not in ESTADOS_ACTIVO:
            raise HTTPException(status_code=400, detail=f"Estado '{est_u}' inválido.")
        if est_u == "DESINCORPORADO" and estado_anterior != "DESINCORPORADO":
            if not datos.motivo_cambio.strip():
                raise HTTPException(
                    status_code=400,
                    detail="Para desincorporar / dar de baja un activo fijo debes indicar el motivo obligatorio.",
                )
            activo.estado = "DESINCORPORADO"
            bd.add(
                ActivoFijoMovimiento(
                    activo_id=activo.id,
                    tipo_movimiento="DESINCORPORACION",
                    sucursal_origen=suc_anterior,
                    sucursal_destino="",
                    usuario_id=usuario_actual.id,
                    motivo=datos.motivo_cambio.strip(),
                    fecha=_ahora_caracas(),
                )
            )
            val_baja = _q2(activo.valor_total_usd or activo.costo_usd or 0)
            if val_baja > Decimal("0"):
                crear_asiento_contable(
                    bd=bd,
                    usuario=usuario_actual,
                    fecha_op=obtener_fecha_hoy(),
                    descripcion=f"Baja / Desincorporación Activo {activo.codigo_activo} ({datos.motivo_cambio.strip()[:80]})",
                    origen_tipo="ACTIVO_FIJO_BAJA",
                    origen_id=activo.id,
                    lineas=[
                        {"cuenta_codigo": "7.3.02", "debe_usd": val_baja, "haber_usd": Decimal("0"), "nota": f"Baja activo {activo.codigo_activo}"},
                        {"cuenta_codigo": "1.2.01", "debe_usd": Decimal("0"), "haber_usd": val_baja, "nota": f"Desincorporación {activo.codigo_activo}"},
                    ],
                )
        elif est_u != estado_anterior:
            activo.estado = est_u
            bd.add(
                ActivoFijoMovimiento(
                    activo_id=activo.id,
                    tipo_movimiento="CAMBIO_ESTADO",
                    sucursal_origen=suc_anterior,
                    sucursal_destino=activo.sucursal.nombre if activo.sucursal else "",
                    usuario_id=usuario_actual.id,
                    motivo=datos.motivo_cambio.strip() or f"Cambio de estado {estado_anterior} -> {est_u}",
                    fecha=_ahora_caracas(),
                )
            )

    activo.actualizado_en = _ahora_caracas()
    bd.commit()
    bd.refresh(activo)
    return _serializar_activo(activo)


# =============================================================================
# 4. TRASLADO ENTRE SEDES/ALMACENES + COMPROBANTE PDF
# =============================================================================


@enrutador.post("/{activo_id}/trasladar")
def trasladar_activo_fijo(
    activo_id: int,
    datos: ActivoFijoTrasladarEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    activo = (
        bd.query(ActivoFijo)
        .options(joinedload(ActivoFijo.sucursal))
        .filter(ActivoFijo.id == activo_id)
        .first()
    )
    if activo is None:
        raise HTTPException(status_code=404, detail="Activo fijo no encontrado.")
    if activo.estado == "DESINCORPORADO":
        raise HTTPException(status_code=400, detail="No se puede trasladar un activo desincorporado.")

    destino = bd.query(Sucursal).filter(Sucursal.id == datos.sucursal_destino_id).first()
    if destino is None:
        raise HTTPException(status_code=404, detail="Sucursal o almacén destino no encontrado.")

    origen_nom = activo.sucursal.nombre if activo.sucursal else "Sin asignar"
    if activo.sucursal_id == destino.id:
        raise HTTPException(status_code=400, detail="El activo ya se encuentra en esa sede/almacén.")

    activo.sucursal_id = destino.id
    activo.sucursal = destino
    if datos.ubicacion_interna is not None:
        activo.ubicacion_interna = datos.ubicacion_interna.strip()
    if datos.responsable is not None:
        activo.responsable = datos.responsable.strip()
    activo.actualizado_en = _ahora_caracas()

    mov = ActivoFijoMovimiento(
        activo_id=activo.id,
        tipo_movimiento="TRASLADO",
        sucursal_origen=origen_nom,
        sucursal_destino=destino.nombre,
        usuario_id=usuario_actual.id,
        motivo=datos.motivo.strip(),
        fecha=_ahora_caracas(),
    )
    bd.add(mov)
    bd.flush()
    bd.commit()

    return {
        "mensaje": f"Activo {activo.codigo_activo} trasladado de {origen_nom} a {destino.nombre}.",
        "movimiento_id": mov.id,
        "activo": _serializar_activo(activo),
    }


@enrutador.get("/movimientos/{mov_id}/pdf")
def descargar_pdf_traslado_activo(
    mov_id: int,
    _usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> Response:
    mov = (
        bd.query(ActivoFijoMovimiento)
        .options(joinedload(ActivoFijoMovimiento.activo), joinedload(ActivoFijoMovimiento.usuario))
        .filter(ActivoFijoMovimiento.id == mov_id)
        .first()
    )
    if mov is None or mov.activo is None:
        raise HTTPException(status_code=404, detail="Movimiento de activo fijo no encontrado.")

    af = mov.activo
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    ancho, alto = letter

    # Membrete Alfa
    c.setFillColor(colors.HexColor("#001D3D"))
    c.rect(0, alto - 78, ancho, 78, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(40, alto - 34, "ALFA IMPORTACIONES, C.A. · RIF J-50793794-1")
    c.setFont("Helvetica", 10)
    c.drawString(40, alto - 52, f"COMPROBANTE DE TRASLADO DE ACTIVO FIJO · MOV #{mov.id}")
    c.drawRightString(ancho - 40, alto - 52, f"Fecha: {_ahora_caracas().strftime('%d/%m/%Y %I:%M %p')}")

    y = alto - 115
    c.setFillColor(colors.HexColor("#000814"))
    filas = [
        ("Código Activo:", af.codigo_activo),
        ("Descripción:", f"{af.descripcion} ({af.marca} {af.modelo})".strip()),
        ("Serial / Cantidad:", f"{af.serial or 'N/A'} · Cantidad: {af.cantidad}"),
        ("Categoría / Valor Total:", f"{af.categoria} · ${_r2(af.valor_total_usd or af.costo_usd):,.2f} USD"),
        ("Sede / Almacén Origen:", mov.sucursal_origen or "—"),
        ("Sede / Almacén Destino:", mov.sucursal_destino or "—"),
        ("Ubicación / Responsable:", f"{af.ubicacion_interna or '—'} · {af.responsable or '—'}"),
        ("Motivo del Traslado:", mov.motivo or "—"),
        ("Registrado por:", mov.usuario.nombre if mov.usuario else "Administración"),
    ]
    for etq, val in filas:
        c.setFont("Helvetica-Bold", 10)
        c.drawString(45, y, etq)
        c.setFont("Helvetica", 10)
        c.drawString(200, y, str(val)[:75])
        y -= 22

    # Firmas Entrega y Recepción
    y_firma = 150
    c.setStrokeColor(colors.HexColor("#003566"))
    c.line(55, y_firma, 255, y_firma)
    c.line(345, y_firma, 545, y_firma)
    c.setFont("Helvetica-Bold", 9)
    c.drawCentredString(155, y_firma - 14, "ENTREGADO POR (SEDE ORIGEN)")
    c.drawCentredString(445, y_firma - 14, "RECIBIDO CONFORME (SEDE DESTINO)")
    c.setFont("Helvetica", 8)
    c.drawCentredString(155, y_firma - 28, mov.sucursal_origen or "Origen")
    c.drawCentredString(445, y_firma - 28, mov.sucursal_destino or "Destino")

    c.showPage()
    c.save()
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="traslado_activo_{af.codigo_activo}_{mov.id}.pdf"'},
    )


# =============================================================================
# 5. PLANTILLA EXCEL OFICIAL + IMPORTACIÓN MASIVA EN 2 PASOS
# =============================================================================


@enrutador.get("/plantilla-excel")
def descargar_plantilla_activos_excel(
    _usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> Response:
    sucursales = (
        bd.query(Sucursal)
        .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
        .order_by(Sucursal.id.asc())
        .all()
    )
    nombres_sedes = [s.nombre for s in sucursales]

    wb = Workbook()
    ws = wb.active
    ws.title = "Activos_Fijos"

    ws_ref = wb.create_sheet("Catalogos_Validos")
    ws_ref.cell(row=1, column=1, value="Sedes_y_Almacenes")
    ws_ref.cell(row=1, column=2, value="Categorias")
    ws_ref.cell(row=1, column=3, value="Estados")
    for idx, nom in enumerate(nombres_sedes, start=2):
        ws_ref.cell(row=idx, column=1, value=nom)
    for idx, cat in enumerate(CATEGORIAS_ACTIVO, start=2):
        ws_ref.cell(row=idx, column=2, value=cat)
    for idx, est in enumerate(ESTADOS_ACTIVO, start=2):
        ws_ref.cell(row=idx, column=3, value=est)

    fill_hdr = PatternFill("solid", fgColor="003566")
    font_hdr = Font(bold=True, color="FFFFFF", size=10)
    for col_idx, col_name in enumerate(COLUMNAS_PLANTILLA, start=1):
        cell = ws.cell(row=1, column=col_idx, value=col_name)
        cell.fill = fill_hdr
        cell.font = font_hdr
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[cell.column_letter].width = max(18, len(col_name) + 4)

    # Fila de ejemplo orientativa
    ejemplo = [
        nombres_sedes[0] if nombres_sedes else "Tienda Principal",
        "Vitrina Principal",
        "",
        "MOBILIARIO_EQUIPO",
        "Vitrina exhibidora de vidrio templado",
        "Genérica",
        "200x80cm",
        "",
        1,
        350.00,
        "OPERATIVO",
        obtener_fecha_hoy().isoformat(),
        "Encargado de Tienda",
        "Inventario inicial",
    ]
    for col_idx, val in enumerate(ejemplo, start=1):
        ws.cell(row=2, column=col_idx, value=val)

    # Validaciones desplegables dinámicas (filas 2..500)
    if nombres_sedes:
        dv_sede = DataValidation(
            type="list",
            formula1=f"=Catalogos_Validos!$A$2:$A${len(nombres_sedes) + 1}",
            allow_blank=False,
        )
        ws.add_data_validation(dv_sede)
        dv_sede.add("A2:A500")

    dv_cat = DataValidation(
        type="list",
        formula1=f"=Catalogos_Validos!$B$2:$B${len(CATEGORIAS_ACTIVO) + 1}",
        allow_blank=False,
    )
    ws.add_data_validation(dv_cat)
    dv_cat.add("D2:D500")

    dv_est = DataValidation(
        type="list",
        formula1=f"=Catalogos_Validos!$C$2:$C${len(ESTADOS_ACTIVO) + 1}",
        allow_blank=False,
    )
    ws.add_data_validation(dv_est)
    dv_est.add("K2:K500")

    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Plantilla_Activos_Fijos.xlsx"'},
    )


@enrutador.post("/importar/preview")
async def preview_importacion_activos(
    archivo: UploadFile = File(...),
    _usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    contenido = await archivo.read()
    try:
        wb = load_workbook(io.BytesIO(contenido), data_only=True)
    except Exception:
        raise HTTPException(status_code=400, detail="El archivo no es un Excel (.xlsx) válido.")

    ws = wb.active
    encabezados = [str(c.value or "").strip().lower() for c in ws[1]]
    idx_map = {h: i for i, h in enumerate(encabezados) if h}

    sucursales = (
        bd.query(Sucursal)
        .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
        .all()
    )
    sede_por_nombre = {s.nombre.strip().lower(): s for s in sucursales}
    codigos_existentes = {r[0].upper() for r in bd.query(ActivoFijo.codigo_activo).all() if r[0]}
    codigos_archivo: set[str] = set()

    def _celda(row: tuple[Any, ...], *nombres: str) -> Any:
        for nom in nombres:
            i = idx_map.get(nom)
            if i is not None and i < len(row):
                return row[i]
        return None

    filas_out: list[dict[str, Any]] = []
    validas = 0
    con_error = 0
    valor_total_valido = Decimal("0")

    for num_fila, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if not any(v is not None and str(v).strip() != "" for v in row):
            continue
        errores: list[str] = []

        sede_raw = str(_celda(row, "sucursal_o_almacen", "sucursal", "sede") or "").strip()
        suc_obj = sede_por_nombre.get(sede_raw.lower())
        if suc_obj is None:
            errores.append(f"Sede/almacén '{sede_raw}' no existe en sucursales activas.")

        desc = str(_celda(row, "descripcion") or "").strip()
        if len(desc) < 2:
            errores.append("La descripción es obligatoria (mínimo 2 caracteres).")

        cat = str(_celda(row, "categoria") or "MOBILIARIO_EQUIPO").strip().upper()
        if cat not in CATEGORIAS_ACTIVO:
            errores.append(f"Categoría '{cat}' inválida.")

        est = str(_celda(row, "estado") or "OPERATIVO").strip().upper()
        if est not in ESTADOS_ACTIVO:
            errores.append(f"Estado '{est}' inválido.")

        cod = str(_celda(row, "codigo_activo (opcional)", "codigo_activo", "codigo") or "").strip().upper()
        if cod:
            if cod in codigos_existentes or cod in codigos_archivo:
                errores.append(f"Código '{cod}' duplicado.")
            codigos_archivo.add(cod)

        try:
            cant = int(float(str(_celda(row, "cantidad") or 1).replace(",", ".")))
            if cant < 1:
                raise ValueError
        except Exception:
            cant = 1
            errores.append("Cantidad inválida (debe ser entero >= 1).")

        try:
            cu = _q2(str(_celda(row, "costo_unitario_usd", "costo_usd") or 0).replace(",", "."))
            if cu < Decimal("0"):
                raise ValueError
        except Exception:
            cu = Decimal("0")
            errores.append("Costo unitario USD inválido.")

        val_tot = _q2(cu * Decimal(cant))
        fecha_adq = _normalizar_fecha(_celda(row, "fecha_adquisicion", "fecha_compra"))

        es_valida = len(errores) == 0
        if es_valida:
            validas += 1
            valor_total_valido += val_tot
        else:
            con_error += 1

        filas_out.append(
            {
                "fila": num_fila,
                "valida": es_valida,
                "errores": errores,
                "sucursal_id": suc_obj.id if suc_obj else None,
                "sucursal_nombre": suc_obj.nombre if suc_obj else sede_raw,
                "ubicacion_interna": str(_celda(row, "ubicacion_interna") or "").strip(),
                "codigo_activo": cod,
                "categoria": cat,
                "descripcion": desc,
                "marca": str(_celda(row, "marca") or "").strip(),
                "modelo": str(_celda(row, "modelo") or "").strip(),
                "serial": str(_celda(row, "serial") or "").strip(),
                "cantidad": cant,
                "costo_unitario_usd": _r2(cu),
                "valor_total_usd": _r2(val_tot),
                "estado": est,
                "fecha_adquisicion": fecha_adq.isoformat(),
                "responsable": str(_celda(row, "responsable") or "").strip(),
                "observaciones": str(_celda(row, "observaciones") or "").strip(),
            }
        )

    return {
        "nombre_archivo": archivo.filename or "activos_fijos.xlsx",
        "total_filas": len(filas_out),
        "filas_validas": validas,
        "filas_con_error": con_error,
        "puede_confirmar": validas > 0 and con_error == 0,
        "valor_total_usd": _r2(valor_total_valido),
        "filas": filas_out,
    }


@enrutador.post("/importar/confirmar", status_code=status.HTTP_201_CREATED)
def confirmar_importacion_activos(
    datos: ConfirmarImportacionActivosEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_contabilidad(bd)
    usados: set[str] = set()
    sucs = {s.id: s for s in bd.query(Sucursal).all()}

    total_valor = Decimal("0")
    creados: list[dict[str, Any]] = []
    fecha_hoy = obtener_fecha_hoy()
    ahora = _ahora_caracas()

    for idx, f in enumerate(datos.filas, start=1):
        suc = sucs.get(f.sucursal_id)
        if suc is None:
            raise HTTPException(status_code=400, detail=f"Fila #{idx}: sucursal_id {f.sucursal_id} no existe.")
        cat = f.categoria.strip().upper()
        if cat not in CATEGORIAS_ACTIVO:
            raise HTTPException(status_code=400, detail=f"Fila #{idx}: categoría '{cat}' inválida.")
        est = f.estado.strip().upper()
        if est not in ESTADOS_ACTIVO:
            raise HTTPException(status_code=400, detail=f"Fila #{idx}: estado '{est}' inválido.")

        cod = f.codigo_activo.strip().upper()
        if cod:
            if cod in usados or bd.query(ActivoFijo).filter(func.upper(ActivoFijo.codigo_activo) == cod).first():
                raise HTTPException(status_code=409, detail=f"Fila #{idx}: código '{cod}' duplicado.")
            usados.add(cod)
        else:
            cod = _siguiente_codigo_af(bd, usados)

        cu = _q2(f.costo_unitario_usd)
        vt = _q2(cu * Decimal(f.cantidad))
        f_adq = f.fecha_adquisicion or fecha_hoy

        af = ActivoFijo(
            codigo_activo=cod,
            sucursal_id=suc.id,
            ubicacion_interna=f.ubicacion_interna.strip(),
            categoria=cat,
            descripcion=f.descripcion.strip(),
            marca=f.marca.strip(),
            modelo=f.modelo.strip(),
            serial=f.serial.strip(),
            cantidad=f.cantidad,
            costo_unitario_usd=cu,
            valor_total_usd=vt,
            costo_usd=vt,
            fecha_compra=f_adq,
            vida_util_meses=60,
            estado=est,
            responsable=f.responsable.strip(),
            es_apertura_inicial=True,
            observaciones=f.observaciones.strip(),
            actualizado_en=ahora,
        )
        bd.add(af)
        bd.flush()
        bd.add(
            ActivoFijoMovimiento(
                activo_id=af.id,
                tipo_movimiento="ALTA",
                sucursal_origen="",
                sucursal_destino=suc.nombre,
                usuario_id=usuario_actual.id,
                motivo="Carga masiva inicial de activos fijos",
                fecha=ahora,
            )
        )
        if est != "DESINCORPORADO":
            total_valor += vt
        creados.append({"id": af.id, "codigo_activo": cod, "valor_total_usd": _r2(vt)})

    asiento_id: int | None = None
    if total_valor > Decimal("0"):
        asiento = crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=fecha_hoy,
            descripcion=f"Carga Masiva Apertura Activos Fijos ({len(creados)} registros)",
            origen_tipo="ACTIVO_FIJO_IMPORT",
            origen_id=creados[0]["id"],
            lineas=[
                {"cuenta_codigo": "1.2.01", "debe_usd": total_valor, "haber_usd": Decimal("0"), "nota": f"Apertura masiva {len(creados)} activos fijos"},
                {"cuenta_codigo": "3.1.01", "debe_usd": Decimal("0"), "haber_usd": total_valor, "nota": "Capital inicial / Saldos de apertura activos fijos"},
            ],
        )
        asiento_id = asiento.id

    bd.add(
        AuditLog(
            usuario_id=usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            rol=usuario_actual.rol,
            modulo="ACTIVOS_FIJOS",
            accion="IMPORTAR_MASIVO",
            entidad_id=str(len(creados)),
            datos_anteriores_json="{}",
            datos_nuevos_json=json.dumps({"cantidad": len(creados), "valor_total_usd": float(total_valor)}, ensure_ascii=False),
        )
    )
    bd.commit()
    return {
        "mensaje": f"Se importaron {len(creados)} activos fijos por ${_r2(total_valor):,.2f} USD.",
        "cantidad_creados": len(creados),
        "valor_total_usd": _r2(total_valor),
        "asiento_id": asiento_id,
        "activos": creados,
    }


# =============================================================================
# 6. REPORTES: EXCEL FILTRADO Y ACTA PDF POR SEDE/ALMACÉN
# =============================================================================


@enrutador.get("/reporte-excel")
def exportar_reporte_activos_excel(
    sucursal_id: int | None = Query(default=None),
    categoria: str | None = Query(default=None),
    estado: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> Response:
    q = bd.query(ActivoFijo).options(joinedload(ActivoFijo.sucursal))
    if sucursal_id is not None:
        q = q.filter(ActivoFijo.sucursal_id == sucursal_id)
    if categoria:
        q = q.filter(ActivoFijo.categoria == categoria.strip().upper())
    if estado:
        q = q.filter(ActivoFijo.estado == estado.strip().upper())
    filas = q.order_by(ActivoFijo.sucursal_id.asc(), ActivoFijo.codigo_activo.asc()).all()

    wb = Workbook()
    ws = wb.active
    ws.title = "Inventario_Activos_Fijos"
    headers = [
        "Código", "Sede / Almacén", "Ubicación Interna", "Categoría", "Descripción",
        "Marca", "Modelo", "Serial", "Cantidad", "Costo Unit. USD", "Valor Total USD",
        "Estado", "Fecha Adquisición", "Responsable", "Observaciones",
    ]
    fill_h = PatternFill("solid", fgColor="003566")
    font_h = Font(bold=True, color="FFFFFF", size=10)
    for idx, h in enumerate(headers, start=1):
        c = ws.cell(row=1, column=idx, value=h)
        c.fill = fill_h
        c.font = font_h
        ws.column_dimensions[c.column_letter].width = 18

    for r_idx, af in enumerate(filas, start=2):
        s = _serializar_activo(af)
        vals = [
            s["codigo_activo"], s["sucursal"], s["ubicacion_interna"], s["categoria"], s["descripcion"],
            s["marca"], s["modelo"], s["serial"], s["cantidad"], s["costo_unitario_usd"], s["valor_total_usd"],
            s["estado"], s["fecha_adquisicion"], s["responsable"], s["observaciones"],
        ]
        for c_idx, v in enumerate(vals, start=1):
            ws.cell(row=r_idx, column=c_idx, value=v)

    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Reporte_Activos_Fijos_Alfa.xlsx"'},
    )


@enrutador.get("/acta-pdf")
def generar_acta_inventario_pdf(
    sucursal_id: int | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> Response:
    q = bd.query(ActivoFijo).options(joinedload(ActivoFijo.sucursal)).filter(ActivoFijo.estado != "DESINCORPORADO")
    titulo_sede = "CONSOLIDADO GENERAL (TODAS LAS SEDES Y ALMACENES)"

    if sucursal_id is not None:
        s_obj = bd.query(Sucursal).filter(Sucursal.id == sucursal_id).first()
        if s_obj:
            q = q.filter(ActivoFijo.sucursal_id == s_obj.id)
            titulo_sede = s_obj.nombre.upper()
    elif sucursal and sucursal.strip():
        s_obj = bd.query(Sucursal).filter(func.lower(Sucursal.nombre) == sucursal.strip().lower()).first()
        if s_obj:
            q = q.filter(ActivoFijo.sucursal_id == s_obj.id)
            titulo_sede = s_obj.nombre.upper()

    activos = q.order_by(ActivoFijo.codigo_activo.asc()).all()

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    ancho, alto = letter

    def _cabecera() -> float:
        c.setFillColor(colors.HexColor("#001D3D"))
        c.rect(0, alto - 76, ancho, 76, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 14)
        c.drawString(36, alto - 30, "ALFA IMPORTACIONES, C.A. · RIF J-50793794-1")
        c.setFont("Helvetica-Bold", 10)
        c.drawString(36, alto - 48, f"ACTA DE INVENTARIO DE ACTIVOS FIJOS — {titulo_sede[:55]}")
        c.setFont("Helvetica", 8.5)
        c.drawString(36, alto - 64, f"Fecha emisión (America/Caracas): {_ahora_caracas().strftime('%d/%m/%Y %I:%M %p')}")

        y_hdr = alto - 100
        c.setFillColor(colors.HexColor("#EDF3FA"))
        c.rect(36, y_hdr - 4, ancho - 72, 18, fill=1, stroke=0)
        c.setFillColor(colors.HexColor("#001D3D"))
        c.setFont("Helvetica-Bold", 7.5)
        c.drawString(40, y_hdr, "CÓDIGO")
        c.drawString(95, y_hdr, "SEDE / UBICACIÓN")
        c.drawString(205, y_hdr, "DESCRIPCIÓN / MARCA")
        c.drawString(385, y_hdr, "CANT.")
        c.drawString(420, y_hdr, "ESTADO")
        c.drawRightString(ancho - 40, y_hdr, "VALOR USD")
        return y_hdr - 18

    y = _cabecera()
    total_unidades = 0
    total_valor = Decimal("0")

    for af in activos:
        if y < 120:
            c.showPage()
            y = _cabecera()
        s = _serializar_activo(af)
        total_unidades += s["cantidad"]
        total_valor += Decimal(str(s["valor_total_usd"]))

        c.setFillColor(colors.HexColor("#000814"))
        c.setFont("Helvetica-Bold", 7.5)
        c.drawString(40, y, s["codigo_activo"][:12])
        c.setFont("Helvetica", 7.5)
        c.drawString(95, y, f"{s['sucursal'][:14]} · {s['ubicacion_interna'][:10]}")
        c.drawString(205, y, f"{s['descripcion'][:32]} {s['marca'][:10]}".strip())
        c.drawString(392, y, str(s["cantidad"]))
        c.drawString(420, y, s["estado"][:14])
        c.drawRightString(ancho - 40, y, f"${s['valor_total_usd']:,.2f}")
        c.setStrokeColor(colors.HexColor("#E2E8F0"))
        c.line(36, y - 4, ancho - 36, y - 4)
        y -= 15

    # Totales
    y -= 10
    c.setFillColor(colors.HexColor("#003566"))
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(40, y, f"TOTAL ACTIVOS: {len(activos)} registros ({total_unidades} unidades)")
    c.drawRightString(ancho - 40, y, f"VALOR TOTAL: ${_r2(total_valor):,.2f} USD")

    # Bloque de firmas
    y_f = max(75, y - 70)
    c.setStrokeColor(colors.HexColor("#003566"))
    c.line(55, y_f, 255, y_f)
    c.line(345, y_f, 545, y_f)
    c.setFillColor(colors.HexColor("#001D3D"))
    c.setFont("Helvetica-Bold", 8.5)
    c.drawCentredString(155, y_f - 13, "ENCARGADO DE SEDE / ALMACÉN")
    c.drawCentredString(445, y_f - 13, "ADMINISTRACIÓN / DIRECCIÓN")

    c.showPage()
    c.save()
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="Acta_Activos_Fijos_Alfa.pdf"'},
    )
