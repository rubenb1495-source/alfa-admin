"""Endpoints extendidos portados de Tekio a Alfa Importaciones:
- Asignación masiva de precios de venta por modelo y especificaciones (antes de /{equipo_id})
- Etiquetas PDF 50x30mm horizontal (NIIMBOT B1) y Carta (individual, lote/modelo, compra y traslado)
- Ficha técnica de equipos con protección anti-NULL
- Escáner QR Móvil -> PC (sesión permanente por usuario + búsqueda por serial/QR)
- Gestión de equipos en compras (listar, agregar, quitar EN_TRANSITO)
- Reporte diario consolidado de equipos recibidos y preparados (JSON, Excel y PDF)
- Verificación de Integridad Mensual en vivo (Auditoría)
- Regularización de costos de preparación
"""
from __future__ import annotations

import io
import os
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from typing import Any, Literal
from urllib.parse import parse_qs, unquote, urlparse
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, Usuario
from app.modelos_finanzas import (
    CierreDiario,
    CuentaPorCobrar,
    EstadoVenta,
    InstrumentoFinanciero,
    MonedaInstrumento,
    Pago,
    TipoMovimientoPago,
    Venta,
    VentaDetalle,
)
from app.modelos_logistica import (
    Compra,
    Equipo,
    EstadoCompra,
    EstadoEquipo,
    MovimientoInventario,
    TipoMovimientoInventario,
    Traslado,
    TrasladoDetalle,
)
from app.modelos_operaciones import EscanerSesion
from app.rutas.administracion import registrar_auditoria as _registrar_auditoria_base
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import (
    ROLES_ADMINISTRATIVOS,
    obtener_usuario_actual,
    puede_ver_costos,
    requerir_roles,
)

enrutador = APIRouter(prefix="/api", tags=["Operaciones Extendidas (Etiquetas, QR, Precios Lote, Reportes e Integridad)"])


def _r2(valor: Decimal | float | int | None) -> Decimal:
    return Decimal(str(valor or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _estilo_encabezado_xlsx(ws, columnas: list[str], color_hex: str = "003566") -> None:
    ws.append(columnas)
    fill = PatternFill(start_color=color_hex, end_color=color_hex, fill_type="solid")
    font = Font(bold=True, color="FFFFFF", size=10)
    for cell in ws[1]:
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="center", vertical="center")


def _autoajustar_xlsx(ws) -> None:
    for col in ws.columns:
        max_len = 10
        col_letter = col[0].column_letter
        for cell in col:
            val = str(cell.value or "")
            if len(val) > max_len:
                max_len = min(len(val), 48)
        ws.column_dimensions[col_letter].width = max_len + 3


def _registrar_auditoria_ext(
    bd: Session,
    usuario: Usuario,
    modulo: str,
    accion: str,
    entidad_id: str,
    detalle_anterior: dict[str, Any] | None = None,
    detalle_nuevo: dict[str, Any] | None = None,
) -> None:
    _registrar_auditoria_base(
        bd,
        usuario,
        modulo,
        accion,
        entidad_id,
        detalle_anterior or {},
        detalle_nuevo or {},
    )

ROLES_PRECIO_MASIVO = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.LIDER,
    RolUsuario.LIDER_VENTAS,
    RolUsuario.LOGISTICA,
)


class PrecioMasivoEquiposEntrada(BaseModel):
    precio_promo_usd: Decimal = Field(ge=0)
    equipo_ids: list[int] | None = None
    modelo: str | None = Field(default=None, max_length=150)
    configuracion: str | None = Field(default=None, max_length=300)
    sucursal_id: int | None = None
    estado: str | None = None
    solo_sin_precio: bool = False
    motivo: str = Field(default="", max_length=300)


@enrutador.patch("/inventario/equipos/precio-masivo")
def actualizar_precio_masivo_equipos(
    datos: PrecioMasivoEquiposEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_PRECIO_MASIVO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Actualiza el precio_promo_usd en lote por grupo de modelo + especificaciones/características (excluye VENDIDO y CEMENTERIO)."""
    consulta = bd.query(Equipo).filter(
        Equipo.estado.notin_(
            [EstadoEquipo.VENDIDO.value, EstadoEquipo.CEMENTERIO.value]
        )
    )
    if datos.equipo_ids:
        consulta = consulta.filter(Equipo.id.in_(datos.equipo_ids))
    else:
        if not (datos.modelo and datos.modelo.strip()):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Debes indicar equipo_ids o un modelo para aplicar el precio masivo.",
            )
        consulta = consulta.filter(Equipo.modelo.ilike(datos.modelo.strip()))
        if datos.configuracion is not None and datos.configuracion.strip():
            consulta = consulta.filter(
                Equipo.configuracion.ilike(datos.configuracion.strip())
            )
        if datos.sucursal_id:
            consulta = consulta.filter(Equipo.ubicacion_id == datos.sucursal_id)
        if datos.estado:
            consulta = consulta.filter(Equipo.estado == datos.estado.strip().upper())

    if datos.solo_sin_precio:
        consulta = consulta.filter(
            (Equipo.precio_promo_usd.is_(None)) | (Equipo.precio_promo_usd <= 0)
        )

    equipos = consulta.all()
    if not equipos:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No se encontraron equipos elegibles para actualizar el precio.",
        )

    nuevo_precio = _r2(datos.precio_promo_usd)
    seriales_act: list[str] = []
    precios_previos: set[float] = set()
    for eq in equipos:
        precios_previos.add(float(eq.precio_promo_usd or 0))
        eq.precio_promo_usd = nuevo_precio
        seriales_act.append(eq.serial)

    modelo_ref = (datos.modelo or equipos[0].modelo or "LOTE").strip()
    _registrar_auditoria_ext(
        bd,
        usuario=usuario_actual,
        modulo="INVENTARIO",
        accion="PRECIO_MASIVO_POR_MODELO",
        entidad_id=modelo_ref[:60],
        detalle_anterior={"precios_previos_usd": sorted(precios_previos)[:10]},
        detalle_nuevo={
            "precio_nuevo_usd": float(nuevo_precio),
            "cantidad_actualizada": len(equipos),
            "solo_sin_precio": datos.solo_sin_precio,
            "motivo": datos.motivo.strip(),
            "seriales_muestra": seriales_act[:15],
        },
    )
    bd.commit()
    return {
        "ok": True,
        "actualizados": len(equipos),
        "precio_promo_usd": float(nuevo_precio),
        "modelo": modelo_ref,
        "seriales": seriales_act[:20],
    }


ROLES_FICHA_TECNICA = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.LOGISTICA,
    RolUsuario.TECNICO,
)
ROLES_ETIQUETA_PDF = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.LOGISTICA,
    RolUsuario.TECNICO,
    RolUsuario.ASESORA,
)
ESTADOS_PREPARACION_PERMITIDOS = frozenset(
    {
        EstadoEquipo.EN_TRANSITO.value,
        EstadoEquipo.PENDIENTE_REVISION.value,
        EstadoEquipo.POR_PREPARAR.value,
        EstadoEquipo.EN_PREPARACION.value,
        EstadoEquipo.LISTO.value,
        EstadoEquipo.HOSPITAL.value,
        EstadoEquipo.CEMENTERIO.value,
    }
)


def _normalizar_serial_cedula(valor: str) -> str:
    return re.sub(r"\s+", "", (valor or "").strip()).upper()


def _ahora_caracas_naive() -> datetime:
    return datetime.now(ZoneInfo("America/Caracas")).replace(tzinfo=None)


def _buscar_equipo_por_id_o_serial(bd: Session, id_o_serial: str) -> Equipo:
    crudo = (id_o_serial or "").strip()
    if not crudo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipo no encontrado.")
    eq: Equipo | None = None
    if crudo.isdigit():
        eq = (
            bd.query(Equipo)
            .options(joinedload(Equipo.compra), joinedload(Equipo.ubicacion))
            .filter(Equipo.id == int(crudo))
            .first()
        )
    if eq is None:
        sn = _normalizar_serial_cedula(crudo)
        eq = (
            bd.query(Equipo)
            .options(joinedload(Equipo.compra), joinedload(Equipo.ubicacion))
            .filter(Equipo.serial == sn)
            .first()
        )
    if eq is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No se encontró un equipo con ID o serial '{crudo}'.",
        )
    return eq


def _datos_etiqueta_desde_equipo(eq: Equipo) -> dict[str, Any]:
    fecha_txt = ""
    if eq.fecha_recepcion:
        fecha_txt = eq.fecha_recepcion.isoformat()
    elif eq.creado_en:
        fecha_txt = eq.creado_en.date().isoformat()
    return {
        "serial": eq.serial,
        "marca": eq.marca or "",
        "modelo": eq.modelo or "",
        "procesador": eq.procesador or "",
        "ram_detectada": eq.ram_detectada or "",
        "disco_detectado": eq.disco_detectado or "",
        "configuracion": eq.configuracion or "",
        "incluye_cargador": bool(eq.incluye_cargador),
        "estado": eq.estado,
        "serial_provisional": bool(eq.serial_provisional),
        "especificaciones_verificadas": bool(eq.especificaciones_verificadas),
        "version_etiqueta": int(eq.version_etiqueta or 1),
        "numero_compra": eq.compra.numero_compra if eq.compra else "",
        "fecha_recepcion": fecha_txt,
    }


class FichaTecnicaEquipoEntrada(BaseModel):
    serial: str | None = Field(default=None, max_length=100)
    marca: str | None = Field(default=None, max_length=80)
    modelo: str | None = Field(default=None, max_length=150)
    confirmar_cambio_modelo: bool = False
    procesador: str | None = Field(default=None, max_length=120)
    ram: str | None = Field(default=None, max_length=80)
    ram_detectada: str | None = Field(default=None, max_length=80)
    almacenamiento: str | None = Field(default=None, max_length=80)
    disco_detectado: str | None = Field(default=None, max_length=80)
    descripcion: str | None = Field(default=None, max_length=255)
    trae_cargador: bool | None = None
    incluye_cargador: bool | None = None
    estado_actual: str | None = Field(default=None, max_length=40)
    observaciones: str | None = Field(default=None, max_length=1000)
    especificaciones_verificadas: bool | None = None
    forzar_listo_provisional: bool = False


_MODELOS_GENERICOS_VACIOS: set[str] = {
    "",
    "equipo",
    "laptop",
    "pc",
    "sin modelo",
    "generico",
    "genérico",
    "n/a",
    "por verificar",
}


def _es_modelo_vacio_o_generico(valor: str | None) -> bool:
    return (valor or "").strip().lower() in _MODELOS_GENERICOS_VACIOS


@enrutador.get("/inventario/equipos/diagnostico-modelos")
def diagnosticar_modelos_alterados(
    buscar: str | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Diagnóstico de solo lectura (solo DIRECCION) para detectar equipos cuyo modelo actual
    difiere de compra_recepcion_unidades o que registraron cambios de modelo en auditoría."""
    from sqlalchemy import inspect as _sa_inspect, text as _sa_text
    from app.modelos_admin import AuditLog as AuditoriaSistema

    discrepancias: list[dict[str, Any]] = []
    revisados_cru = 0
    tiene_tabla_cru = False

    try:
        insp = _sa_inspect(bd.get_bind())
        if insp.has_table("compra_recepcion_unidades"):
            tiene_tabla_cru = True
            cols_cru = {c["name"] for c in insp.get_columns("compra_recepcion_unidades")}
            col_mod_esp = (
                "modelo_esperado"
                if "modelo_esperado" in cols_cru
                else ("modelo" if "modelo" in cols_cru else None)
            )
            if col_mod_esp:
                col_eq_id = "equipo_id" if "equipo_id" in cols_cru else "NULL"
                col_sn = "serial" if "serial" in cols_cru else "''"
                col_cmp = "compra_id" if "compra_id" in cols_cru else "NULL"
                filas_cru = bd.execute(
                    _sa_text(
                        f"SELECT {col_eq_id} AS eq_id, {col_sn} AS sn, {col_mod_esp} AS mod_esp, {col_cmp} AS cmp_id "
                        "FROM compra_recepcion_unidades"
                    )
                ).fetchall()
                for row in filas_cru:
                    mod_esp = str(row.mod_esp or "").strip()
                    if not mod_esp:
                        continue
                    revisados_cru += 1
                    eq: Equipo | None = None
                    if row.eq_id:
                        eq = bd.query(Equipo).filter(Equipo.id == int(row.eq_id)).first()
                    if eq is None and row.sn:
                        eq = bd.query(Equipo).filter(Equipo.serial == str(row.sn).strip().upper()).first()
                    if eq is None:
                        continue
                    mod_act = (eq.modelo or "").strip()
                    if mod_act.lower() != mod_esp.lower():
                        if buscar and buscar.strip():
                            q = buscar.strip().lower()
                            if q not in mod_esp.lower() and q not in mod_act.lower() and q not in (eq.serial or "").lower():
                                continue
                        discrepancias.append(
                            {
                                "equipo_id": eq.id,
                                "serial": eq.serial,
                                "compra_id": eq.compra_id or row.cmp_id,
                                "modelo_esperado": mod_esp,
                                "modelo_actual": mod_act,
                                "marca_actual": eq.marca or "",
                                "estado": eq.estado,
                                "sugerencia": f"Restaurar modelo a '{mod_esp}'",
                            }
                        )
    except Exception:
        pass

    eventos_cambio: list[dict[str, Any]] = []
    try:
        logs = (
            bd.query(AuditoriaSistema)
            .filter(
                AuditoriaSistema.accion.in_(
                    ["CAMBIO_MODELO_EQUIPO", "ACTUALIZAR_FICHA_TECNICA", "CORRECCION_SERIAL_Y_FICHA"]
                )
            )
            .order_by(AuditoriaSistema.id.desc())
            .limit(300)
            .all()
        )
        for lg in logs:
            det_ant = lg.detalle_anterior or {}
            det_nvo = lg.detalle_nuevo or {}
            if not isinstance(det_ant, dict) or not isinstance(det_nvo, dict):
                continue
            m_ant = str(det_ant.get("modelo_anterior") or det_ant.get("modelo") or "").strip()
            m_nvo = str(det_nvo.get("modelo_nuevo") or det_nvo.get("modelo") or "").strip()
            if m_ant and m_nvo and m_ant.lower() != m_nvo.lower():
                sn_ev = str(det_nvo.get("serial") or det_ant.get("serial") or "")
                if buscar and buscar.strip():
                    q = buscar.strip().lower()
                    if q not in m_ant.lower() and q not in m_nvo.lower() and q not in sn_ev.lower():
                        continue
                eventos_cambio.append(
                    {
                        "auditoria_id": lg.id,
                        "fecha": lg.fecha_hora.isoformat() if lg.fecha_hora else None,
                        "accion": lg.accion,
                        "equipo_id": lg.entidad_id,
                        "serial": sn_ev,
                        "modelo_anterior": m_ant,
                        "modelo_nuevo": m_nvo,
                        "usuario_id": lg.usuario_id,
                    }
                )
    except Exception:
        pass

    return {
        "tiene_tabla_compra_recepcion_unidades": tiene_tabla_cru,
        "revisados_compra_recepcion_unidades": revisados_cru,
        "total_discrepancias": len(discrepancias),
        "discrepancias": discrepancias,
        "total_eventos_cambio_modelo": len(eventos_cambio),
        "eventos_cambio_modelo": eventos_cambio[:100],
    }


@enrutador.post("/compras/{compra_id}/recepcion-confirmar", status_code=status.HTTP_201_CREATED)
def confirmar_recepcion_compra_directa(
    compra_id: int,
    datos: dict[str, Any],
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_FICHA_TECNICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Confirma recepción de compra usando el Serial como cédula única (con opción provisional y specs pendientes)."""
    from app.rutas.recepcion_compras import RecepcionCompraEntrada, _ejecutar_recepcion_compra_atomica

    payload = RecepcionCompraEntrada.model_validate(datos)
    return _ejecutar_recepcion_compra_atomica(
        bd,
        compra_id=compra_id,
        datos=payload,
        usuario_actual=usuario_actual,
        modo="RECEPCION_CONFIRMAR",
    )


@enrutador.patch("/inventario/equipos/{id_o_serial}/ficha-tecnica")
def actualizar_ficha_tecnica_equipo(
    id_o_serial: str,
    datos: FichaTecnicaEquipoEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_FICHA_TECNICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Completa o corrige la ficha técnica del equipo en preparación (incluyendo corrección/reemplazo de serial)."""
    equipo = _buscar_equipo_por_id_o_serial(bd, id_o_serial)

    estado_anterior = {
        "serial": equipo.serial,
        "serial_provisional": bool(equipo.serial_provisional),
        "marca": equipo.marca,
        "modelo": equipo.modelo,
        "procesador": equipo.procesador,
        "ram_detectada": equipo.ram_detectada,
        "disco_detectado": equipo.disco_detectado,
        "configuracion": equipo.configuracion,
        "incluye_cargador": bool(equipo.incluye_cargador),
        "estado": equipo.estado,
        "especificaciones_verificadas": bool(equipo.especificaciones_verificadas),
    }

    serial_anterior = equipo.serial
    serial_cambio = False

    if datos.serial is not None:
        serial_nuevo = _normalizar_serial_cedula(datos.serial)
        if not serial_nuevo:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El serial no puede quedar vacío.",
            )
        if serial_nuevo != equipo.serial:
            duplicado = (
                bd.query(Equipo)
                .filter(Equipo.serial == serial_nuevo, Equipo.id != equipo.id)
                .first()
            )
            if duplicado is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"El serial '{serial_nuevo}' ya está registrado en otro equipo (ID {duplicado.id}).",
                )
            equipo.serial = serial_nuevo
            serial_cambio = True
            if not serial_nuevo.startswith("PROV-"):
                equipo.serial_provisional = False

    marca_anterior = (equipo.marca or "").strip()
    modelo_anterior = (equipo.modelo or "").strip()
    modelo_o_marca_cambio = False

    if datos.marca is not None:
        marca_nueva = datos.marca.strip()
        if not marca_anterior:
            if marca_nueva:
                equipo.marca = marca_nueva
        elif marca_nueva and marca_nueva != marca_anterior and datos.confirmar_cambio_modelo:
            equipo.marca = marca_nueva
            modelo_o_marca_cambio = True
        # Si ya tenía marca y NO se envió confirmar_cambio_modelo=True, se conserva intacta

    if datos.modelo is not None and datos.modelo.strip():
        modelo_nuevo = datos.modelo.strip()
        if _es_modelo_vacio_o_generico(modelo_anterior):
            equipo.modelo = modelo_nuevo
        elif modelo_nuevo != modelo_anterior and datos.confirmar_cambio_modelo:
            equipo.modelo = modelo_nuevo
            modelo_o_marca_cambio = True
        # Si ya tenía modelo real (ej. Lenovo T495) y NO se envió confirmar_cambio_modelo=True, se conserva intacto
    if datos.procesador is not None:
        equipo.procesador = datos.procesador.strip()

    ram_val = datos.ram if datos.ram is not None else datos.ram_detectada
    if ram_val is not None:
        equipo.ram_detectada = ram_val.strip()

    disco_val = datos.almacenamiento if datos.almacenamiento is not None else datos.disco_detectado
    if disco_val is not None:
        equipo.disco_detectado = disco_val.strip()

    cargador_val = datos.trae_cargador if datos.trae_cargador is not None else datos.incluye_cargador
    if cargador_val is not None:
        equipo.incluye_cargador = bool(cargador_val)

    if datos.descripcion is not None:
        equipo.configuracion = datos.descripcion.strip()
    elif any(x is not None for x in (datos.procesador, ram_val, disco_val)):
        partes_cfg = [p for p in [equipo.procesador, equipo.ram_detectada, equipo.disco_detectado] if p]
        if partes_cfg:
            equipo.configuracion = " / ".join(partes_cfg)

    if datos.observaciones is not None:
        equipo.observaciones_llegada = datos.observaciones.strip()

    if datos.especificaciones_verificadas is not None:
        equipo.especificaciones_verificadas = bool(datos.especificaciones_verificadas)

    if datos.estado_actual is not None:
        nuevo_estado = datos.estado_actual.strip().upper()
        if nuevo_estado not in ESTADOS_PREPARACION_PERMITIDOS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Estado inválido. Usa POR_PREPARAR, EN_PREPARACION, LISTO, HOSPITAL o CEMENTERIO.",
            )
        if nuevo_estado == EstadoEquipo.LISTO.value and bool(equipo.serial_provisional):
            es_direccion = usuario_actual.rol == RolUsuario.DIRECCION.value
            if not (es_direccion and datos.forzar_listo_provisional):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No se puede pasar a LISTO un equipo con serial provisional. Reemplaza el serial por el real del BIOS o solicita confirmación explícita de Dirección.",
                )
        equipo.estado = nuevo_estado

    detalle_nuevo: dict[str, Any] = {
        "serial": equipo.serial,
        "serial_provisional": bool(equipo.serial_provisional),
        "marca": equipo.marca,
        "modelo": equipo.modelo,
        "procesador": equipo.procesador,
        "ram_detectada": equipo.ram_detectada,
        "disco_detectado": equipo.disco_detectado,
        "configuracion": equipo.configuracion,
        "incluye_cargador": bool(equipo.incluye_cargador),
        "estado": equipo.estado,
        "especificaciones_verificadas": bool(equipo.especificaciones_verificadas),
    }
    if serial_cambio:
        detalle_nuevo["serial_anterior"] = serial_anterior
        detalle_nuevo["serial_nuevo"] = equipo.serial

    if modelo_o_marca_cambio:
        _registrar_auditoria_ext(
            bd,
            usuario=usuario_actual,
            modulo="INVENTARIO_EQUIPOS",
            accion="CAMBIO_MODELO_EQUIPO",
            entidad_id=str(equipo.id),
            detalle_anterior={
                "serial": serial_anterior,
                "marca_anterior": marca_anterior,
                "modelo_anterior": modelo_anterior,
            },
            detalle_nuevo={
                "serial": equipo.serial,
                "marca_nueva": equipo.marca,
                "modelo_nuevo": equipo.modelo,
                "usuario_id": usuario_actual.id,
            },
        )

    _registrar_auditoria_ext(
        bd,
        usuario=usuario_actual,
        modulo="INVENTARIO_EQUIPOS",
        accion="CORRECCION_SERIAL_Y_FICHA" if serial_cambio else "ACTUALIZAR_FICHA_TECNICA",
        entidad_id=str(equipo.id),
        detalle_anterior=estado_anterior,
        detalle_nuevo=detalle_nuevo,
    )
    bd.commit()
    bd.refresh(equipo)

    from app.rutas.logistica import serializar_equipo

    return serializar_equipo(equipo, puede_ver_costos(usuario_actual.rol))


@enrutador.get("/inventario/equipos/etiquetas-lote-pdf")
def obtener_etiquetas_pdf_en_serie(
    formato: Literal["termica", "carta"] = Query(default="termica"),
    tipo: Literal["auto", "recepcion", "final"] = Query(default="auto"),
    ids: str = Query(default=""),
    modelo: str = Query(default=""),
    compra_id: int | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    estado: str = Query(default=""),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ETIQUETA_PDF)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Genera un PDF en serie (1 etiqueta por equipo con su serial único) filtrando por modelo, lote/compra o IDs."""
    from app.servicios.etiquetas_pdf import generar_etiquetas_pdf

    q = bd.query(Equipo).options(joinedload(Equipo.compra), joinedload(Equipo.ubicacion))

    ids_lista = [int(x.strip()) for x in (ids or "").split(",") if x.strip().isdigit()]
    if ids_lista:
        q = q.filter(Equipo.id.in_(ids_lista))
    else:
        if modelo.strip():
            q = q.filter(Equipo.modelo.ilike(f"%{modelo.strip()}%"))
        if compra_id is not None:
            q = q.filter(Equipo.compra_id == compra_id)
        if sucursal_id is not None:
            q = q.filter(Equipo.ubicacion_id == sucursal_id)
        if estado.strip():
            q = q.filter(Equipo.estado == estado.strip().upper())
        else:
            q = q.filter(Equipo.estado.notin_([EstadoEquipo.VENDIDO.value, EstadoEquipo.CEMENTERIO.value]))

    equipos = q.order_by(Equipo.modelo.asc(), Equipo.serial.asc()).limit(500).all()
    if not equipos:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No se encontraron equipos que coincidan con el modelo, lote o selección indicada.",
        )

    ahora = _ahora_caracas_naive()
    for eq in equipos:
        if eq.etiqueta_impresa_en is not None:
            eq.version_etiqueta = int(eq.version_etiqueta or 1) + 1
        elif not eq.version_etiqueta:
            eq.version_etiqueta = 1
        eq.etiqueta_impresa_en = ahora
    bd.commit()

    datos_lote = [_datos_etiqueta_desde_equipo(eq) for eq in equipos]
    pdf_bytes = generar_etiquetas_pdf(datos_lote, formato=formato, tipo=tipo)
    nombre_archivo = f"etiquetas-serie-{len(equipos)}uds-{tipo}-{formato}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{nombre_archivo}"',
            "X-Etiquetas-Total": str(len(equipos)),
            "X-Etiqueta-Tipo": tipo,
        },
    )


@enrutador.get("/inventario/equipos/{id_o_serial}/etiqueta-pdf")
def obtener_etiqueta_pdf_equipo(
    id_o_serial: str,
    formato: Literal["termica", "carta"] = Query(default="termica"),
    tipo: Literal["auto", "recepcion", "final"] = Query(default="auto"),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ETIQUETA_PDF)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Genera o reimprime la etiqueta PDF (QR + specs) del equipo por su serial (tipo: recepcion | final | auto)."""
    from app.servicios.etiquetas_pdf import generar_etiquetas_pdf

    equipo = _buscar_equipo_por_id_o_serial(bd, id_o_serial)
    if equipo.etiqueta_impresa_en is not None:
        equipo.version_etiqueta = int(equipo.version_etiqueta or 1) + 1
    elif not equipo.version_etiqueta:
        equipo.version_etiqueta = 1
    equipo.etiqueta_impresa_en = _ahora_caracas_naive()
    bd.commit()
    bd.refresh(equipo)

    pdf_bytes = generar_etiquetas_pdf(
        [_datos_etiqueta_desde_equipo(equipo)],
        formato=formato,
        tipo=tipo,
    )
    nombre_archivo = f"etiqueta-{equipo.serial}-{tipo}-v{equipo.version_etiqueta}-{formato}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{nombre_archivo}"',
            "X-Etiqueta-Version": str(equipo.version_etiqueta),
            "X-Etiqueta-Tipo": tipo,
        },
    )


@enrutador.get("/inventario/articulos/{id_o_sku}/etiqueta-pdf")
def obtener_etiqueta_pdf_articulo_sku(
    id_o_sku: str,
    formato: Literal["termica", "carta"] = Query(default="termica"),
    copias: int = Query(default=1, ge=1, le=100),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Genera etiqueta(s) PDF (Code128 + QR por SKU) para un componente o accesorio."""
    from app.servicios.etiquetas_pdf import generar_etiquetas_articulos_pdf

    clave = (id_o_sku or "").strip()
    art: CatalogoArticulo | None = None
    if clave.isdigit():
        art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == int(clave)).first()
    if art is None:
        art = (
            bd.query(CatalogoArticulo)
            .filter(func.upper(CatalogoArticulo.sku) == clave.upper())
            .first()
        )
    if art is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No se encontró el componente/accesorio '{clave}' en el catálogo.",
        )

    datos_art = {
        "sku": art.sku,
        "descripcion": art.descripcion,
        "tipo": art.tipo,
        "categoria": art.categoria or "General",
    }
    pdf_bytes = generar_etiquetas_articulos_pdf(
        [datos_art] * int(copias),
        formato=formato,
    )
    nombre_archivo = f"etiqueta-sku-{art.sku}-{formato}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{nombre_archivo}"'},
    )


@enrutador.get("/compras/{compra_id}/etiquetas-pdf")
def obtener_etiquetas_pdf_lote_compra(
    compra_id: int,
    formato: Literal["termica", "carta"] = Query(default="termica"),
    tipo: Literal["auto", "recepcion", "final"] = Query(default="recepcion"),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ETIQUETA_PDF)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Genera en lote el PDF de etiquetas (térmica o carta, tipo recepcion|final) para todos los equipos recibidos en la compra."""
    from app.servicios.etiquetas_pdf import generar_etiquetas_pdf

    compra = bd.query(Compra).filter(Compra.id == compra_id).first()
    if compra is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compra no encontrada.")

    equipos = (
        bd.query(Equipo)
        .options(joinedload(Equipo.compra))
        .filter(Equipo.compra_id == compra.id)
        .order_by(Equipo.id.asc())
        .all()
    )
    if not equipos:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Esta compra aún no tiene equipos recibidos para imprimir etiquetas.",
        )

    ahora = _ahora_caracas_naive()
    for eq in equipos:
        if eq.etiqueta_impresa_en is not None:
            eq.version_etiqueta = int(eq.version_etiqueta or 1) + 1
        elif not eq.version_etiqueta:
            eq.version_etiqueta = 1
        eq.etiqueta_impresa_en = ahora
    bd.commit()

    datos_lote = [_datos_etiqueta_desde_equipo(eq) for eq in equipos]
    pdf_bytes = generar_etiquetas_pdf(datos_lote, formato=formato, tipo=tipo)
    nombre_archivo = f"etiquetas-{compra.numero_compra}-{tipo}-{formato}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{nombre_archivo}"',
            "X-Etiqueta-Tipo": tipo,
        },
    )


@enrutador.get("/logistica/traslados/{traslado_id}/etiquetas-pdf")
def obtener_etiquetas_pdf_nota_traslado(
    traslado_id: int,
    formato: Literal["termica", "carta"] = Query(default="termica"),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ETIQUETA_PDF)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Genera en serie el PDF de etiquetas (40x30mm térmica o Carta 2x4) de todos los equipos serializados de una nota de traslado."""
    from app.modelos_logistica import Traslado, TrasladoDetalle
    from app.servicios.etiquetas_pdf import generar_etiquetas_pdf

    traslado = (
        bd.query(Traslado)
        .options(
            joinedload(Traslado.detalles)
            .joinedload(TrasladoDetalle.equipo)
            .joinedload(Equipo.compra)
        )
        .filter(Traslado.id == traslado_id)
        .first()
    )
    if traslado is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Nota de traslado no encontrada.",
        )

    vistos: set[int] = set()
    equipos: list[Equipo] = []
    for det in traslado.detalles or []:
        if det.equipo is not None and det.equipo.id not in vistos:
            vistos.add(det.equipo.id)
            equipos.append(det.equipo)

    if not equipos:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Esta nota de traslado no contiene equipos con serial para imprimir etiquetas (solo componentes o vacía).",
        )

    equipos.sort(key=lambda e: ((e.modelo or "").upper(), (e.serial or "").upper()))

    ahora = _ahora_caracas_naive()
    for eq in equipos:
        if eq.etiqueta_impresa_en is not None:
            eq.version_etiqueta = int(eq.version_etiqueta or 1) + 1
        elif not eq.version_etiqueta:
            eq.version_etiqueta = 1
        eq.etiqueta_impresa_en = ahora
    bd.commit()

    datos_lote = [_datos_etiqueta_desde_equipo(eq) for eq in equipos]
    pdf_bytes = generar_etiquetas_pdf(datos_lote, formato=formato)
    nombre_archivo = f"etiquetas-{traslado.numero_traslado}-{formato}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{nombre_archivo}"',
            "X-Etiquetas-Total": str(len(equipos)),
        },
    )


# ==============================================================================
# 12. ESCÁNER QR PARA VENTAS (VERIFICACIÓN DE ESTADO + PUENTE MÓVIL -> WINDOWS)
# ==============================================================================

ROLES_BUSCAR_SERIAL_POS = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.LIDER,
    RolUsuario.LIDER_VENTAS,
    RolUsuario.ENCARGADO_TIENDA,
    RolUsuario.ASESORA,
    RolUsuario.LOGISTICA,
    RolUsuario.TECNICO,
)


def _extraer_serial_de_entrada(entrada: str) -> str:
    """Extrae el serial o SKU limpio aunque venga desde una URL QR (?serial=... o ?sku=...) o texto con espacios."""
    texto = (entrada or "").strip()
    if not texto:
        return ""
    if "serial=" in texto.lower() or "sku=" in texto.lower():
        try:
            parsed = urlparse(texto)
            qs = parse_qs(parsed.query)
            for k, vals in qs.items():
                if k.lower() in ("serial", "sku") and vals and vals[0].strip():
                    return _normalizar_serial_cedula(vals[0])
        except Exception:
            pass
        m = re.search(r"(?:serial|sku)=([^&\s]+)", texto, flags=re.IGNORECASE)
        if m:
            return _normalizar_serial_cedula(m.group(1))
    return _normalizar_serial_cedula(texto)


def _construir_respuesta_serial_pos(bd: Session, serial_raw: str) -> dict[str, Any]:
    sn = _extraer_serial_de_entrada(serial_raw)
    if not sn:
        return {
            "encontrado": False,
            "tipo_item": "DESCONOCIDO",
            "serial": "",
            "sku": "",
            "listo_para_venta": False,
            "estado": "NO_ENCONTRADO",
            "motivo_bloqueo": "Código vacío o ilegible. Escanea nuevamente la etiqueta del equipo o componente.",
            "equipo": None,
            "articulo": None,
        }
    eq = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion), joinedload(Equipo.articulo))
        .filter(Equipo.serial == sn)
        .first()
    )
    if eq is None:
        # Si no es serial de equipo, buscar como SKU de Componente o Accesorio en el catálogo
        art = (
            bd.query(CatalogoArticulo)
            .filter(func.upper(CatalogoArticulo.sku) == sn)
            .first()
        )
        if art is not None:
            from app.rutas.tasas import obtener_fecha_hoy as _hoy_art
            from app.rutas.ventas import obtener_precio_y_costo_articulo as _precio_art

            stock_total = int(
                bd.query(func.coalesce(func.sum(MovimientoInventario.cantidad), 0))
                .filter(
                    MovimientoInventario.articulo_id == art.id,
                    MovimientoInventario.equipo_id.is_(None),
                )
                .scalar()
                or 0
            )
            precio_promo, _, _ = _precio_art(bd, art.id, _hoy_art())
            disponible = bool(art.activo) and stock_total > 0
            motivo_art = (
                ""
                if disponible
                else (
                    f"El {art.tipo.lower()} '{art.descripcion}' ({art.sku}) no tiene stock disponible en inventario."
                    if art.activo
                    else f"El artículo '{art.descripcion}' ({art.sku}) está inactivo en catálogo."
                )
            )
            return {
                "encontrado": True,
                "tipo_item": "ARTICULO",
                "serial": art.sku,
                "sku": art.sku,
                "listo_para_venta": disponible,
                "estado": "LISTO" if disponible else "SIN_STOCK",
                "motivo_bloqueo": motivo_art,
                "equipo": None,
                "articulo": {
                    "id": art.id,
                    "sku": art.sku,
                    "descripcion": art.descripcion,
                    "tipo": art.tipo,
                    "categoria": art.categoria or "General",
                    "precio_promo_usd": float(_r2(precio_promo)),
                    "stock_total": stock_total,
                },
            }

        return {
            "encontrado": False,
            "tipo_item": "DESCONOCIDO",
            "serial": sn,
            "sku": "",
            "listo_para_venta": False,
            "estado": "NO_ENCONTRADO",
            "motivo_bloqueo": f"El código '{sn}' no existe como serial de equipo ni como SKU de componente/accesorio.",
            "equipo": None,
            "articulo": None,
        }

    estado = (eq.estado or "").upper()
    es_provisional = bool(eq.serial_provisional)
    listo = estado == EstadoEquipo.LISTO.value and not es_provisional

    motivo_bloqueo = ""
    if es_provisional:
        motivo_bloqueo = (
            f"El equipo {eq.serial} tiene un SERIAL PROVISIONAL y no está listo para venta. "
            "Informa al técnico para que verifique el serial real en el BIOS y actualice su estatus a LISTO."
        )
    elif estado == EstadoEquipo.VENDIDO.value:
        motivo_bloqueo = f"El equipo {eq.serial} ya figura como VENDIDO en el sistema y no puede volver a facturarse."
    elif estado != EstadoEquipo.LISTO.value:
        motivo_bloqueo = (
            f"El equipo {eq.serial} se encuentra en estado '{estado}' y NO está listo para venta. "
            "Por favor informa al técnico para que verifique el equipo y cambie su estatus a LISTO."
        )

    return {
        "encontrado": True,
        "tipo_item": "EQUIPO",
        "serial": eq.serial,
        "sku": "",
        "listo_para_venta": listo,
        "estado": estado,
        "motivo_bloqueo": motivo_bloqueo,
        "articulo": None,
        "equipo": {
            "id": eq.id,
            "serial": eq.serial,
            "marca": eq.marca or "",
            "modelo": eq.modelo or "",
            "configuracion": eq.configuracion or "",
            "procesador": eq.procesador or "",
            "ram_detectada": eq.ram_detectada or "",
            "disco_detectado": eq.disco_detectado or "",
            "categoria": eq.categoria or "",
            "articulo_id": eq.articulo_id,
            "ubicacion_id": eq.ubicacion_id,
            "ubicacion": eq.ubicacion.nombre if eq.ubicacion else "",
            "estado": estado,
            "precio_promo_usd": float(_r2(eq.precio_promo_usd)),
            "serial_provisional": es_provisional,
            "especificaciones_verificadas": bool(eq.especificaciones_verificadas),
        },
    }


@enrutador.get("/ventas/buscar-serial/{serial_o_qr:path}")
def buscar_serial_para_venta_pos(
    serial_o_qr: str,
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Verifica el estado de un serial escaneado (pistola o QR) antes de cargarlo al carrito del POS."""
    return _construir_respuesta_serial_pos(bd, serial_o_qr)


def _obtener_o_crear_sesion_escaner(
    bd: Session,
    usuario_actual: Usuario,
    regenerar: bool = False,
) -> dict[str, Any]:
    from app.servicios.etiquetas_pdf import generar_qr_svg

    sesion: EscanerSesion | None = None
    if not regenerar:
        sesion = (
            bd.query(EscanerSesion)
            .filter(EscanerSesion.usuario_id == usuario_actual.id)
            .order_by(EscanerSesion.id.desc())
            .first()
        )
    if sesion is None:
        codigo = f"SCN-{secrets.token_hex(3).upper()}"
        while bd.query(EscanerSesion).filter(EscanerSesion.codigo == codigo).first() is not None:
            codigo = f"SCN-{secrets.token_hex(3).upper()}"
        sesion = EscanerSesion(
            codigo=codigo,
            usuario_id=usuario_actual.id,
            sucursal_id=usuario_actual.sucursal_id,
            ultimo_serial="",
            ultimo_evento_id=0,
            actualizado_en=_ahora_caracas_naive(),
        )
        bd.add(sesion)
        bd.commit()
        bd.refresh(sesion)

    frontend_url = (
        os.getenv("FRONTEND_URL")
        or "https://alfa-admin-web.vercel.app"
    ).rstrip("/")
    url_vincular = f"{frontend_url}/escaner?sesion={sesion.codigo}"
    qr_svg = generar_qr_svg(url_vincular, size_px=210)
    return {
        "codigo": sesion.codigo,
        "url_vincular": url_vincular,
        "qr_svg": qr_svg,
        "ultimo_evento_id": int(sesion.ultimo_evento_id or 0),
        "ultimo_serial": sesion.ultimo_serial or "",
    }


@enrutador.get("/ventas/escaner-sesion/mi-sesion")
def obtener_mi_sesion_escaner_permanente(
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve la sesión permanente de escáner móvil->Windows del usuario actual (la crea si no existe)."""
    return _obtener_o_crear_sesion_escaner(bd, usuario_actual, regenerar=False)


@enrutador.post("/ventas/escaner-sesion", status_code=status.HTTP_201_CREATED)
def crear_sesion_escaner_movil(
    regenerar: bool = Query(default=False),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve la sesión permanente del usuario o genera una nueva si regenerar=true."""
    return _obtener_o_crear_sesion_escaner(bd, usuario_actual, regenerar=regenerar)


class EscanerEnviarSerialEntrada(BaseModel):
    serial: str = Field(min_length=1, max_length=300)


@enrutador.post("/ventas/escaner-sesion/{codigo}/enviar")
def enviar_serial_desde_movil(
    codigo: str,
    datos: EscanerEnviarSerialEntrada,
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Recibe un serial escaneado desde el teléfono y lo entrega en vivo a la ventana de Windows vinculada."""
    cod_norm = (codigo or "").strip().upper()
    sesion = bd.query(EscanerSesion).filter(EscanerSesion.codigo == cod_norm).first()
    if sesion is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sesión de escáner no encontrada o expirada. Vuelve a escanear el QR de vinculación en la PC.",
        )

    res = _construir_respuesta_serial_pos(bd, datos.serial)
    sn = res["serial"] or _extraer_serial_de_entrada(datos.serial)
    sesion.ultimo_serial = sn
    sesion.ultimo_evento_id = int(sesion.ultimo_evento_id or 0) + 1
    sesion.actualizado_en = _ahora_caracas_naive()
    bd.commit()

    return {
        "ok": True,
        "codigo": sesion.codigo,
        "evento_id": sesion.ultimo_evento_id,
        **res,
    }


@enrutador.get("/ventas/escaner-sesion/{codigo}/estado")
def consultar_estado_sesion_escaner(
    codigo: str,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Consulta liviana usada por la PC Windows para recibir escaneos del móvil en tiempo real."""
    cod_norm = (codigo or "").strip().upper()
    sesion = bd.query(EscanerSesion).filter(EscanerSesion.codigo == cod_norm).first()
    if sesion is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sesión de escáner no encontrada.")
    if sesion.usuario_id != usuario_actual.id and usuario_actual.rol != RolUsuario.DIRECCION.value:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Esta sesión pertenece a otro usuario.")
    return {
        "codigo": sesion.codigo,
        "ultimo_evento_id": int(sesion.ultimo_evento_id or 0),
        "ultimo_serial": sesion.ultimo_serial or "",
        "actualizado_en": sesion.actualizado_en.isoformat() if sesion.actualizado_en else None,
    }


# ==============================================================================
# 13. GESTIÓN DE EQUIPOS DE UNA COMPRA (EDITAR PRECARGADOS + AGREGAR NO LISTADOS)
# ==============================================================================

class CompraAgregarEquipoEntrada(BaseModel):
    serial: str = Field(default="", max_length=100)
    generar_serial_provisional: bool = False
    marca: str = Field(default="", max_length=80)
    modelo: str = Field(min_length=1, max_length=150)
    procesador: str = Field(default="", max_length=120)
    ram: str = Field(default="", max_length=80)
    almacenamiento: str = Field(default="", max_length=80)
    descripcion: str = Field(default="", max_length=255)
    categoria: str = Field(default="Laptop", max_length=60)
    ubicacion_id: int | None = None
    estado_actual: str = Field(default="POR_PREPARAR", max_length=40)
    costo_compra_usd: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    precio_promo_usd: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    trae_cargador: bool = True
    observaciones: str = Field(default="", max_length=500)
    especificaciones_verificadas: bool = False


@enrutador.get("/compras/{compra_id}/equipos")
def listar_equipos_de_compra(
    compra_id: int,
    q: str = Query(default=""),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_FICHA_TECNICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Lista todos los equipos cargados en una compra (en tránsito o recibidos) para editar o agregar unidades."""
    from app.rutas.logistica import serializar_equipo

    compra = (
        bd.query(Compra)
        .options(joinedload(Compra.proveedor))
        .filter(Compra.id == compra_id)
        .first()
    )
    if compra is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compra no encontrada.")

    consulta = (
        bd.query(Equipo)
        .options(
            joinedload(Equipo.ubicacion),
            joinedload(Equipo.compra),
            joinedload(Equipo.guia),
            joinedload(Equipo.articulo),
        )
        .filter(Equipo.compra_id == compra.id)
        .order_by(Equipo.id.desc())
    )
    equipos = consulta.all()
    q_norm = (q or "").strip().lower()
    if q_norm:
        equipos = [
            e
            for e in equipos
            if q_norm
            in " ".join(
                [
                    e.serial or "",
                    e.marca or "",
                    e.modelo or "",
                    e.procesador or "",
                    e.ram_detectada or "",
                    e.disco_detectado or "",
                    e.configuracion or "",
                    e.estado or "",
                ]
            ).lower()
        ]

    ver_costos = puede_ver_costos(usuario_actual.rol)
    return {
        "compra": {
            "id": compra.id,
            "numero_compra": compra.numero_compra,
            "proveedor": compra.proveedor.nombre if compra.proveedor else "Sin proveedor",
            "fecha": compra.fecha.isoformat() if compra.fecha else "",
            "estado": compra.estado,
            "total_equipos": len(equipos),
            **({"monto_mercancia_usd": float(_r2(compra.monto_mercancia_usd))} if ver_costos else {}),
        },
        "equipos": [serializar_equipo(e, ver_costos) for e in equipos],
    }


@enrutador.post("/compras/{compra_id}/equipos", status_code=status.HTTP_201_CREATED)
def agregar_equipo_no_listado_a_compra(
    compra_id: int,
    datos: CompraAgregarEquipoEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_FICHA_TECNICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Agrega un equipo nuevo que llegó en una compra pero no estaba en la lista previamente cargada."""
    from app.modelos_logistica import MovimientoInventario, TipoMovimientoInventario
    from app.rutas.logistica import serializar_equipo

    compra = bd.query(Compra).filter(Compra.id == compra_id).first()
    if compra is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compra no encontrada.")

    hoy = obtener_fecha_hoy()
    es_prov = bool(datos.generar_serial_provisional)
    if es_prov and not datos.serial.strip():
        prefijo = f"PROV-{hoy.strftime('%Y%m')}-"
        exist_prov = (
            bd.query(Equipo.serial)
            .filter(Equipo.serial.like(f"{prefijo}%"))
            .all()
        )
        max_n = 0
        for (s_ex,) in exist_prov:
            try:
                max_n = max(max_n, int(str(s_ex).split("-")[-1]))
            except (TypeError, ValueError):
                pass
        sn = f"{prefijo}{max_n + 1:04d}"
    else:
        sn = _normalizar_serial_cedula(datos.serial)
        if len(sn) < 2:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Ingresa un serial válido o activa 'Sin serial legible (Provisional)'.",
            )
        if sn.startswith("PROV-"):
            es_prov = True

    if bd.query(Equipo).filter(Equipo.serial == sn).first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"El serial '{sn}' ya está registrado en el inventario.",
        )

    sucursal: Sucursal | None = None
    if datos.ubicacion_id:
        sucursal = bd.query(Sucursal).filter(Sucursal.id == datos.ubicacion_id).first()
    if sucursal is None:
        sucursal = bd.query(Sucursal).filter(Sucursal.estado == "ACTIVA").order_by(Sucursal.id.asc()).first()
    if sucursal is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No hay sucursales activas disponibles.")

    estado_dest = (datos.estado_actual or "POR_PREPARAR").strip().upper()
    if estado_dest not in ESTADOS_PREPARACION_PERMITIDOS:
        estado_dest = EstadoEquipo.POR_PREPARAR.value
    if es_prov and estado_dest == EstadoEquipo.LISTO.value:
        estado_dest = EstadoEquipo.POR_PREPARAR.value

    partes_cfg = [p for p in [datos.procesador.strip(), datos.ram.strip(), datos.almacenamiento.strip()] if p]
    config_final = datos.descripcion.strip() or " / ".join(partes_cfg)
    costo_c = _r2(datos.costo_compra_usd)

    nuevo_eq = Equipo(
        serial=sn,
        compra_id=compra.id,
        marca=datos.marca.strip(),
        modelo=datos.modelo.strip(),
        procesador=datos.procesador.strip(),
        ram_detectada=datos.ram.strip(),
        disco_detectado=datos.almacenamiento.strip(),
        configuracion=config_final,
        categoria=datos.categoria.strip() or "Laptop",
        ubicacion_id=sucursal.id,
        estado=estado_dest,
        costo_compra_usd=costo_c,
        costo_flete_usd=Decimal("0.00"),
        costo_taller_usd=Decimal("0.00"),
        primer_costo_usd=costo_c,
        comision_preparacion_usd=Decimal("0.00"),
        costo_final_usd=costo_c,
        precio_promo_usd=_r2(datos.precio_promo_usd),
        recibido_por_id=usuario_actual.id,
        fecha_recepcion=hoy if estado_dest != EstadoEquipo.EN_TRANSITO.value else None,
        incluye_cargador=bool(datos.trae_cargador),
        observaciones_llegada=datos.observaciones.strip(),
        serial_provisional=es_prov,
        especificaciones_verificadas=bool(datos.especificaciones_verificadas),
        version_etiqueta=1,
        nota=f"Equipo agregado a compra {compra.numero_compra} (no estaba en lista previa)",
    )
    bd.add(nuevo_eq)
    bd.flush()

    bd.add(
        MovimientoInventario(
            equipo_id=nuevo_eq.id,
            sucursal_id=sucursal.id,
            tipo=TipoMovimientoInventario.COMPRA.value,
            cantidad=1,
            costo_unitario_usd=costo_c,
            documento_ref=compra.numero_compra,
            motivo=f"Equipo agregado manualmente a compra {compra.numero_compra}",
            usuario_id=usuario_actual.id,
        )
    )
    _registrar_auditoria_ext(
        bd,
        usuario=usuario_actual,
        modulo="LOGISTICA_COMPRAS",
        accion="AGREGAR_EQUIPO_NO_LISTADO_COMPRA",
        entidad_id=compra.numero_compra,
        detalle_anterior={},
        detalle_nuevo={"equipo_id": nuevo_eq.id, "serial": sn, "modelo": nuevo_eq.modelo, "estado": estado_dest},
    )
    bd.commit()
    bd.refresh(nuevo_eq)
    return serializar_equipo(nuevo_eq, puede_ver_costos(usuario_actual.rol))


@enrutador.delete("/compras/{compra_id}/equipos/{equipo_id}")
def eliminar_equipo_en_transito_de_compra(
    compra_id: int,
    equipo_id: int,
    usuario_actual: Usuario = Depends(
        requerir_roles(RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION, RolUsuario.LOGISTICA)
    ),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Elimina un equipo precargado en EN_TRANSITO que finalmente no llegó en la compra física."""
    from app.modelos_logistica import MovimientoInventario

    eq = (
        bd.query(Equipo)
        .filter(Equipo.id == equipo_id, Equipo.compra_id == compra_id)
        .first()
    )
    if eq is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipo no encontrado en esta compra.")
    if eq.estado != EstadoEquipo.EN_TRANSITO.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Solo se pueden quitar equipos en estado EN_TRANSITO (este equipo está en '{eq.estado}').",
        )

    serial_elim = eq.serial
    modelo_elim = eq.modelo
    bd.query(MovimientoInventario).filter(MovimientoInventario.equipo_id == eq.id).delete()
    bd.delete(eq)
    _registrar_auditoria_ext(
        bd,
        usuario=usuario_actual,
        modulo="LOGISTICA_COMPRAS",
        accion="ELIMINAR_EQUIPO_TRANSITO_NO_RECIBIDO",
        entidad_id=str(compra_id),
        detalle_anterior={"equipo_id": equipo_id, "serial": serial_elim, "modelo": modelo_elim, "estado": "EN_TRANSITO"},
        detalle_nuevo={"eliminado": True},
    )
    bd.commit()
    return {"ok": True, "equipo_id": equipo_id, "serial": serial_elim}


# ==============================================================================
# 14. PRECIOS MASIVOS POR MODELO, ESPECIFICACIÓN Y CARACTERÍSTICAS
# ==============================================================================

ROLES_PRECIO_MASIVO = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.LIDER,
    RolUsuario.LIDER_VENTAS,
    RolUsuario.LOGISTICA,
)


def _clave_especificacion_equipo(eq: Equipo) -> tuple[str, str, str, str, str, str]:
    """Genera una clave normalizada por Marca + Modelo + Procesador + RAM + Disco + Configuración."""
    marca = (getattr(eq, "marca", None) or "").strip()
    modelo = (eq.modelo or "").strip()
    procesador = (getattr(eq, "procesador", None) or "").strip()
    ram = (getattr(eq, "ram_detectada", None) or "").strip()
    disco = (getattr(eq, "disco_detectado", None) or "").strip()
    config = (eq.configuracion or "").strip()
    return (
        marca.upper(),
        modelo.upper(),
        procesador.upper(),
        ram.upper(),
        disco.upper(),
        config.upper(),
    )


@enrutador.get("/inventario/equipos/grupos-precio")
def listar_grupos_precio_equipos(
    sucursal_id: int | None = Query(default=None),
    estado: str | None = Query(default=None),
    busqueda: str | None = Query(default=None),
    solo_sin_precio: bool = Query(default=False),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    """Agrupa los equipos activos (excl. VENDIDO y CEMENTERIO) por modelo y especificaciones para asignar precios en lote."""
    consulta = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion))
        .filter(
            Equipo.estado.notin_(
                [EstadoEquipo.VENDIDO.value, EstadoEquipo.CEMENTERIO.value]
            )
        )
    )
    if sucursal_id:
        consulta = consulta.filter(Equipo.ubicacion_id == sucursal_id)
    if estado:
        consulta = consulta.filter(Equipo.estado == estado.strip().upper())

    from app.utils.normalizador_specs import perfil_comercial_equipo

    equipos = consulta.order_by(Equipo.modelo.asc(), Equipo.serial.asc()).all()
    ver_costos = puede_ver_costos(usuario_actual.rol)
    texto_busq = (busqueda or "").strip().lower()

    grupos_map: dict[str, dict[str, Any]] = {}
    for eq in equipos:
        perfil = perfil_comercial_equipo(eq)
        clave_str = perfil["clave_str"]
        if texto_busq:
            blob = " ".join(
                [
                    perfil["marca"],
                    perfil["modelo"],
                    perfil["procesador"],
                    perfil["ram"],
                    perfil["almacenamiento"],
                    perfil["grafica"],
                    "tactil touch" if perfil["tactil"] else "",
                    perfil["caracteristicas"],
                    eq.configuracion or "",
                    eq.categoria or "",
                ]
            ).lower()
            if texto_busq not in blob:
                continue

        grp = grupos_map.get(clave_str)
        if grp is None:
            extras = [p for p in [perfil["grafica"], ("Pantalla Táctil" if perfil["tactil"] else "")] if p]
            grp = {
                "clave": clave_str,
                "marca": perfil["marca"],
                "modelo": perfil["modelo"],
                "procesador": perfil["procesador"],
                "ram": perfil["ram"],
                "almacenamiento": perfil["almacenamiento"],
                "configuracion": " · ".join(extras) if extras else perfil["caracteristicas"],
                "categoria": (eq.categoria or "").strip() or "Laptop",
                "cantidad": 0,
                "sin_precio": 0,
                "estados": {},
                "sucursales": {},
                "precios": [],
                "costos": [],
                "equipo_ids": [],
                "seriales_muestra": [],
            }
            grupos_map[clave_str] = grp

        precio_val = float(eq.precio_promo_usd or 0)
        grp["cantidad"] += 1
        if precio_val <= 0:
            grp["sin_precio"] += 1
        grp["estados"][eq.estado] = grp["estados"].get(eq.estado, 0) + 1
        nom_suc = eq.ubicacion.nombre if eq.ubicacion else "Sin sede"
        grp["sucursales"][nom_suc] = grp["sucursales"].get(nom_suc, 0) + 1
        grp["precios"].append(precio_val)
        grp["equipo_ids"].append(eq.id)
        if len(grp["seriales_muestra"]) < 5:
            grp["seriales_muestra"].append(eq.serial)
        if ver_costos:
            suma_costos = float(
                (eq.costo_compra_usd or 0)
                + (eq.costo_flete_usd or 0)
                + (eq.costo_taller_usd or 0)
            )
            costo_fin = float(getattr(eq, "costo_final_usd", 0) or 0)
            grp["costos"].append(max(suma_costos, costo_fin))

    resultado: list[dict[str, Any]] = []
    for grp in grupos_map.values():
        if solo_sin_precio and grp["sin_precio"] == 0:
            continue
        precios_pos = [p for p in grp["precios"] if p > 0]
        p_min = min(precios_pos) if precios_pos else 0.0
        p_max = max(precios_pos) if precios_pos else 0.0
        es_uniforme = (
            len(set(round(p, 2) for p in grp["precios"])) == 1
            and grp["precios"][0] > 0
        )
        item: dict[str, Any] = {
            "clave": grp["clave"],
            "marca": grp["marca"],
            "modelo": grp["modelo"],
            "procesador": grp["procesador"],
            "ram": grp["ram"],
            "almacenamiento": grp["almacenamiento"],
            "configuracion": grp["configuracion"],
            "categoria": grp["categoria"],
            "cantidad": grp["cantidad"],
            "sin_precio": grp["sin_precio"],
            "estados": grp["estados"],
            "sucursales": grp["sucursales"],
            "precio_min_usd": round(p_min, 2),
            "precio_max_usd": round(p_max, 2),
            "precio_uniforme_usd": round(grp["precios"][0], 2) if es_uniforme else None,
            "equipo_ids": grp["equipo_ids"],
            "seriales_muestra": grp["seriales_muestra"],
        }
        if ver_costos and grp["costos"]:
            item["costo_promedio_usd"] = round(
                sum(grp["costos"]) / len(grp["costos"]), 2
            )
        resultado.append(item)

    resultado.sort(
        key=lambda x: (
            0 if x["sin_precio"] > 0 else 1,
            x["modelo"].upper(),
            x["configuracion"].upper(),
        )
    )
    return resultado


# ==============================================================================
# 15. REPORTE DIARIO DE EQUIPOS RECIBIDOS Y PREPARADOS (JSON / EXCEL / PDF)
# ==============================================================================

ROLES_REPORTE_DIARIO_EQUIPOS = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.LIDER,
    RolUsuario.LIDER_VENTAS,
    RolUsuario.ENCARGADO_TIENDA,
    RolUsuario.LOGISTICA,
    RolUsuario.TECNICO,
)


def _specs_resumen_equipo(eq: Equipo) -> str:
    partes = [
        p
        for p in [
            (getattr(eq, "procesador", None) or "").strip(),
            (getattr(eq, "ram_detectada", None) or "").strip(),
            (getattr(eq, "disco_detectado", None) or "").strip(),
        ]
        if p
    ]
    if partes:
        return " / ".join(partes)
    return (eq.configuracion or "").strip() or "Por verificar"


def _construir_reporte_diario_equipos(
    bd: Session,
    fecha_obj: date,
    sucursal_id: int | None,
    usuario_actual: Usuario,
) -> dict[str, Any]:
    import json as _json
    import re as _re
    from datetime import timedelta, timezone
    from zoneinfo import ZoneInfo

    from app.modelos_admin import AuditLog as AuditoriaSistema
    from app.modelos_logistica import MovimientoInventario, TipoMovimientoInventario
    from app.modelos_taller import Preparacion

    tz_caracas = ZoneInfo("America/Caracas")
    inicio_dia_utc = datetime(
        fecha_obj.year, fecha_obj.month, fecha_obj.day, 0, 0, 0, tzinfo=tz_caracas
    ).astimezone(timezone.utc)
    fin_dia_utc = inicio_dia_utc + timedelta(days=1)

    ver_costos = puede_ver_costos(usuario_actual.rol)
    sucursal_nombre = "Todas las sucursales"
    if sucursal_id:
        suc = bd.query(Sucursal).filter(Sucursal.id == sucursal_id).first()
        if suc:
            sucursal_nombre = suc.nombre

    def _construir_item_recibido(
        eq: Equipo,
        via_recepcion: str,
        usuario_fallback: str = "—",
    ) -> dict[str, Any]:
        mod = (eq.modelo or "Sin modelo").strip()
        comp_txt = eq.compra.numero_compra if eq.compra else via_recepcion
        recib_nom = eq.recibido_por.nombre if eq.recibido_por else usuario_fallback
        suc_nom = eq.ubicacion.nombre if eq.ubicacion else "—"
        specs_txt = _specs_resumen_equipo(eq)
        item_r: dict[str, Any] = {
            "id": eq.id,
            "serial": eq.serial,
            "marca": (getattr(eq, "marca", None) or "").strip(),
            "modelo": mod,
            "especificaciones": specs_txt,
            "estado": eq.estado,
            "sucursal": suc_nom,
            "compra": comp_txt,
            "recibido_por": recib_nom,
            "verificado": bool(getattr(eq, "especificaciones_verificadas", False)),
            "precio_promo_usd": float(eq.precio_promo_usd or 0),
        }
        if ver_costos:
            item_r["costo_total_usd"] = round(
                float(
                    (eq.costo_compra_usd or 0)
                    + (eq.costo_flete_usd or 0)
                    + (eq.costo_taller_usd or 0)
                ),
                2,
            )
        return item_r

    # 1. Equipos recibidos en la fecha por fecha_recepcion (excluye EN_TRANSITO)
    q_rec = (
        bd.query(Equipo)
        .options(
            joinedload(Equipo.ubicacion),
            joinedload(Equipo.compra),
            joinedload(Equipo.recibido_por),
        )
        .filter(
            Equipo.fecha_recepcion == fecha_obj,
            Equipo.estado != EstadoEquipo.EN_TRANSITO.value,
        )
    )
    if sucursal_id:
        q_rec = q_rec.filter(Equipo.ubicacion_id == sucursal_id)
    equipos_recibidos = q_rec.order_by(Equipo.modelo.asc(), Equipo.serial.asc()).all()

    recibidos_map: dict[int, dict[str, Any]] = {}
    en_revision_map: dict[int, dict[str, Any]] = {}

    for eq in equipos_recibidos:
        item_r = _construir_item_recibido(eq, "Ingreso directo")
        recibidos_map[eq.id] = item_r
        if eq.estado == EstadoEquipo.PENDIENTE_REVISION.value:
            en_revision_map[eq.id] = {
                "equipo_id": eq.id,
                "serial": eq.serial,
                "marca": item_r["marca"],
                "modelo": item_r["modelo"],
                "especificaciones": item_r["especificaciones"],
                "estado_anterior": "RECEPCION",
                "estado_actual": eq.estado,
                "usuario": item_r["recibido_por"],
                "origen": "Recepción del día",
                "sucursal": item_r["sucursal"],
                "hora": "",
                "nota": item_r["compra"],
            }

    # 2. Equipos preparados en la fecha (tabla preparaciones)
    q_prep = (
        bd.query(Preparacion)
        .options(
            joinedload(Preparacion.equipo).joinedload(Equipo.ubicacion),
            joinedload(Preparacion.tecnico),
        )
        .filter(Preparacion.fecha == fecha_obj)
        .order_by(Preparacion.creado_en.asc())
    )
    preps_db = q_prep.all()

    preparados_map: dict[int, dict[str, Any]] = {}
    for pr in preps_db:
        eq = pr.equipo
        if eq is None:
            continue
        if sucursal_id and eq.ubicacion_id != sucursal_id:
            continue

        mod = (eq.modelo or "Sin modelo").strip()
        res_upper = (pr.resultado or "LISTO").strip().upper()
        tec_nom = pr.tecnico.nombre if pr.tecnico else "Sin técnico"
        hora_txt = ""
        if pr.creado_en:
            dt_c = (
                pr.creado_en.astimezone(tz_caracas)
                if pr.creado_en.tzinfo
                else pr.creado_en
            )
            hora_txt = dt_c.strftime("%H:%M")

        preparados_map[eq.id] = {
            "preparacion_id": pr.id,
            "equipo_id": eq.id,
            "serial": eq.serial,
            "marca": (getattr(eq, "marca", None) or "").strip(),
            "modelo": mod,
            "especificaciones": _specs_resumen_equipo(eq),
            "tecnico": tec_nom,
            "tipo": pr.tipo,
            "resultado": res_upper,
            "estado_actual": eq.estado,
            "sucursal": eq.ubicacion.nombre if eq.ubicacion else "—",
            "nota": (pr.nota or "").strip(),
            "hora": hora_txt,
            "origen": "Taller / Preparaciones",
        }

    # 2b. Carga Masiva de Preparación (28 columnas: fecha_revision_tecnica == fecha_obj)
    q_rev_masiva = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion))
        .filter(Equipo.fecha_revision_tecnica == fecha_obj)
    )
    if sucursal_id:
        q_rev_masiva = q_rev_masiva.filter(Equipo.ubicacion_id == sucursal_id)
    for eq in q_rev_masiva.all():
        if eq.id not in preparados_map:
            res_est = (
                eq.estado
                if eq.estado in ("LISTO", "HOSPITAL", "CEMENTERIO")
                else "LISTO"
            )
            preparados_map[eq.id] = {
                "preparacion_id": -1000000 - eq.id,
                "equipo_id": eq.id,
                "serial": eq.serial,
                "marca": (getattr(eq, "marca", None) or "").strip(),
                "modelo": (eq.modelo or "Sin modelo").strip(),
                "especificaciones": _specs_resumen_equipo(eq),
                "tecnico": (getattr(eq, "tecnico_revision", None) or "Carga masiva").strip(),
                "tipo": "CARGA_MASIVA",
                "resultado": res_est,
                "estado_actual": eq.estado,
                "sucursal": eq.ubicacion.nombre if eq.ubicacion else "—",
                "nota": (getattr(eq, "observaciones_tecnico", None) or "Carga masiva 28 cols").strip(),
                "hora": "",
                "origen": "Carga Masiva Taller",
            }

    # 3. Movimientos de Inventario del día (captura recepciones por compra, traslados, cambios desde EN_TRANSITO y cambios masivos por Excel/Inventario)
    movs_hoy = (
        bd.query(MovimientoInventario)
        .options(
            joinedload(MovimientoInventario.equipo).joinedload(Equipo.ubicacion),
            joinedload(MovimientoInventario.equipo).joinedload(Equipo.compra),
            joinedload(MovimientoInventario.equipo).joinedload(Equipo.recibido_por),
            joinedload(MovimientoInventario.usuario),
        )
        .filter(
            MovimientoInventario.equipo_id.isnot(None),
            MovimientoInventario.fecha >= inicio_dia_utc,
            MovimientoInventario.fecha < fin_dia_utc,
        )
        .order_by(MovimientoInventario.fecha.asc())
        .all()
    )

    patron_cambio = _re.compile(
        r"Cambio de estado\s+([A-Z_]+)\s*(?:->|→)\s*([A-Z_]+)",
        _re.IGNORECASE,
    )

    for mov in movs_hoy:
        eq = mov.equipo
        if eq is None:
            continue
        if sucursal_id and eq.ubicacion_id != sucursal_id:
            continue

        usr_nom = mov.usuario.nombre if mov.usuario else "Sistema"
        dt_c = mov.fecha.astimezone(tz_caracas) if mov.fecha and mov.fecha.tzinfo else mov.fecha
        hora_txt = dt_c.strftime("%H:%M") if dt_c else ""
        motivo_txt = (mov.motivo or "").strip()

        # 3a. Recepción de compra o entrada por traslado del día
        if mov.tipo in (
            TipoMovimientoInventario.COMPRA.value,
            TipoMovimientoInventario.TRASLADO_ENTRADA.value,
        ) and eq.estado != EstadoEquipo.EN_TRANSITO.value:
            if eq.id not in recibidos_map:
                via = (
                    "Traslado recibido"
                    if mov.tipo == TipoMovimientoInventario.TRASLADO_ENTRADA.value
                    else "Recepción de compra"
                )
                recibidos_map[eq.id] = _construir_item_recibido(eq, via, usr_nom)

        # 3b. Cambio de estado registrado en MovimientoInventario (incluye Excel "5. Cambio de Estado / Preparaciones" e Inventario)
        m_est = patron_cambio.search(motivo_txt)
        if m_est:
            est_ant = m_est.group(1).upper()
            est_nvo = m_est.group(2).upper()
            mod = (eq.modelo or "Sin modelo").strip()
            suc_nom = eq.ubicacion.nombre if eq.ubicacion else "—"
            specs_txt = _specs_resumen_equipo(eq)

            # Si salió de EN_TRANSITO hoy, cuenta como recibido hoy!
            if est_ant == EstadoEquipo.EN_TRANSITO.value and est_nvo != EstadoEquipo.EN_TRANSITO.value:
                if eq.id not in recibidos_map:
                    recibidos_map[eq.id] = _construir_item_recibido(
                        eq, "Recibido por cambio de estado", usr_nom
                    )

            if est_nvo == EstadoEquipo.PENDIENTE_REVISION.value:
                en_revision_map[eq.id] = {
                    "equipo_id": eq.id,
                    "serial": eq.serial,
                    "marca": (getattr(eq, "marca", None) or "").strip(),
                    "modelo": mod,
                    "especificaciones": specs_txt,
                    "estado_anterior": est_ant,
                    "estado_actual": eq.estado,
                    "usuario": usr_nom,
                    "origen": "Cambio de estado / Masivo",
                    "sucursal": suc_nom,
                    "hora": hora_txt,
                    "nota": motivo_txt,
                }
            elif est_nvo in ("LISTO", "HOSPITAL", "CEMENTERIO") and eq.id not in preparados_map:
                preparados_map[eq.id] = {
                    "preparacion_id": -2000000 - mov.id,
                    "equipo_id": eq.id,
                    "serial": eq.serial,
                    "marca": (getattr(eq, "marca", None) or "").strip(),
                    "modelo": mod,
                    "especificaciones": specs_txt,
                    "tecnico": usr_nom,
                    "tipo": "CAMBIO_ESTADO",
                    "resultado": est_nvo,
                    "estado_actual": eq.estado,
                    "sucursal": suc_nom,
                    "nota": motivo_txt,
                    "hora": hora_txt,
                    "origen": "Inventario / Carga Masiva",
                }

    # 4. Cambios de estado del día registrados en AuditoriaSistema (ej. Completar Ficha Técnica)
    aud_rows = (
        bd.query(AuditoriaSistema)
        .filter(
            AuditoriaSistema.fecha_hora >= inicio_dia_utc,
            AuditoriaSistema.fecha_hora < fin_dia_utc,
            AuditoriaSistema.accion.in_(
                [
                    "CAMBIAR_ESTADO_EQUIPO",
                    "ACTUALIZAR_FICHA_TECNICA",
                    "CORRECCION_SERIAL_Y_FICHA",
                ]
            ),
        )
        .order_by(AuditoriaSistema.fecha_hora.asc())
        .all()
    )

    seriales_aud: set[str] = set()
    ids_aud: set[int] = set()
    eventos_aud: list[tuple[AuditoriaSistema, dict[str, Any], dict[str, Any]]] = []
    for row in aud_rows:
        try:
            ant = _json.loads(row.detalle_anterior_json or "{}")
            nvo = _json.loads(row.detalle_nuevo_json or "{}")
        except Exception:
            continue
        est_nvo = (nvo.get("estado") or nvo.get("estado_actual") or "").strip().upper()
        est_ant = (ant.get("estado") or ant.get("estado_actual") or "").strip().upper()
        if not est_nvo or est_nvo == est_ant:
            continue
        eventos_aud.append((row, ant, nvo))
        if nvo.get("equipo_id"):
            try:
                ids_aud.add(int(nvo["equipo_id"]))
            except Exception:
                pass
        if row.entidad_id:
            seriales_aud.add(row.entidad_id.strip().upper())

    eq_por_id: dict[int, Equipo] = {}
    eq_por_serial: dict[str, Equipo] = {}
    if ids_aud or seriales_aud:
        filtros_eq = []
        if ids_aud:
            filtros_eq.append(Equipo.id.in_(list(ids_aud)))
        if seriales_aud:
            filtros_eq.append(Equipo.serial.in_(list(seriales_aud)))
        eqs_aud = (
            bd.query(Equipo)
            .options(
                joinedload(Equipo.ubicacion),
                joinedload(Equipo.compra),
                joinedload(Equipo.recibido_por),
            )
            .filter(or_(*filtros_eq))
            .all()
        )
        for e in eqs_aud:
            eq_por_id[e.id] = e
            eq_por_serial[(e.serial or "").strip().upper()] = e

    for row, ant, nvo in eventos_aud:
        eq = None
        if nvo.get("equipo_id"):
            try:
                eq = eq_por_id.get(int(nvo["equipo_id"]))
            except Exception:
                eq = None
        if eq is None and row.entidad_id:
            eq = eq_por_serial.get(row.entidad_id.strip().upper())
        if eq is None:
            continue
        if sucursal_id and eq.ubicacion_id != sucursal_id:
            continue

        est_ant = (ant.get("estado") or ant.get("estado_actual") or "—").strip().upper()
        est_nvo = (nvo.get("estado") or nvo.get("estado_actual") or "").strip().upper()
        usr_nom = (row.usuario_nombre or "Sistema").strip()
        dt_c = row.fecha.astimezone(tz_caracas) if row.fecha and row.fecha.tzinfo else row.fecha
        hora_txt = dt_c.strftime("%H:%M") if dt_c else ""
        motivo_txt = (nvo.get("motivo") or "").strip()
        mod = (eq.modelo or "Sin modelo").strip()
        suc_nom = eq.ubicacion.nombre if eq.ubicacion else "—"
        specs_txt = _specs_resumen_equipo(eq)

        if est_ant == EstadoEquipo.EN_TRANSITO.value and est_nvo != EstadoEquipo.EN_TRANSITO.value:
            if eq.id not in recibidos_map:
                recibidos_map[eq.id] = _construir_item_recibido(
                    eq, "Recibido por cambio de estado", usr_nom
                )

        if est_nvo == "EN_REVISION":
            en_revision_map[eq.id] = {
                "equipo_id": eq.id,
                "serial": eq.serial,
                "marca": (getattr(eq, "marca", None) or "").strip(),
                "modelo": mod,
                "especificaciones": specs_txt,
                "estado_anterior": est_ant,
                "estado_actual": eq.estado,
                "usuario": usr_nom,
                "origen": "Cambio de estado / Ficha",
                "sucursal": suc_nom,
                "hora": hora_txt,
                "nota": motivo_txt,
            }
        elif est_nvo in ("LISTO", "HOSPITAL", "CEMENTERIO") and eq.id not in preparados_map:
            preparados_map[eq.id] = {
                "preparacion_id": -int(row.id),
                "equipo_id": eq.id,
                "serial": eq.serial,
                "marca": (getattr(eq, "marca", None) or "").strip(),
                "modelo": mod,
                "especificaciones": specs_txt,
                "tecnico": usr_nom,
                "tipo": "CAMBIO_DIRECTO",
                "resultado": est_nvo,
                "estado_actual": eq.estado,
                "sucursal": suc_nom,
                "nota": motivo_txt or f"{est_ant} → {est_nvo}",
                "hora": hora_txt,
                "origen": "Inventario / Ficha",
            }

    # 5. Consolidar totales y desgloses
    recibidos_lista = sorted(
        recibidos_map.values(), key=lambda x: (x["modelo"].upper(), x["serial"].upper())
    )
    en_revision_lista = sorted(
        en_revision_map.values(), key=lambda x: (x["modelo"].upper(), x["serial"].upper())
    )
    preparados_lista = sorted(
        preparados_map.values(), key=lambda x: (x["hora"] or "99:99", x["serial"].upper())
    )

    rec_por_modelo: dict[str, int] = {}
    rec_por_estado: dict[str, int] = {}
    rec_por_compra: dict[str, int] = {}
    for r in recibidos_lista:
        rec_por_modelo[r["modelo"]] = rec_por_modelo.get(r["modelo"], 0) + 1
        rec_por_estado[r["estado"]] = rec_por_estado.get(r["estado"], 0) + 1
        rec_por_compra[r["compra"]] = rec_por_compra.get(r["compra"], 0) + 1

    prep_por_resultado = {"LISTO": 0, "HOSPITAL": 0, "CEMENTERIO": 0}
    prep_por_modelo: dict[str, int] = {}
    por_tecnico_map: dict[str, dict[str, Any]] = {}
    for p in preparados_lista:
        mod = p["modelo"]
        res_upper = p["resultado"]
        tec_nom = p["tecnico"]
        prep_por_modelo[mod] = prep_por_modelo.get(mod, 0) + 1
        if res_upper in prep_por_resultado:
            prep_por_resultado[res_upper] += 1
        t_info = por_tecnico_map.setdefault(
            tec_nom,
            {"tecnico": tec_nom, "total": 0, "listos": 0, "hospital": 0, "cementerio": 0},
        )
        t_info["total"] += 1
        if res_upper == "LISTO":
            t_info["listos"] += 1
        elif res_upper == "HOSPITAL":
            t_info["hospital"] += 1
        elif res_upper == "CEMENTERIO":
            t_info["cementerio"] += 1

    recibidos_modelos = [
        {"modelo": m, "cantidad": c}
        for m, c in sorted(rec_por_modelo.items(), key=lambda x: (-x[1], x[0]))
    ]
    recibidos_compras = [
        {"compra": cmp_n, "cantidad": c}
        for cmp_n, c in sorted(rec_por_compra.items(), key=lambda x: (-x[1], x[0]))
    ]
    preparados_modelos = [
        {"modelo": m, "cantidad": c}
        for m, c in sorted(prep_por_modelo.items(), key=lambda x: (-x[1], x[0]))
    ]
    por_tecnico = sorted(
        por_tecnico_map.values(), key=lambda x: (-x["total"], x["tecnico"])
    )

    # Texto formateado para WhatsApp
    lineas_wa = [
        f"*REPORTE DIARIO DE EQUIPOS · ALFA IMPORTACIONES*",
        f"Fecha: *{fecha_obj.strftime('%d/%m/%Y')}* | Sede: *{sucursal_nombre}*",
        "",
        f"*RECIBIDOS DEL DÍA:* {len(recibidos_lista)} equipo(s)",
    ]
    if recibidos_compras:
        for rc in recibidos_compras:
            lineas_wa.append(f"  - Lote {rc['compra']}: {rc['cantidad']} ud(s).")
    if rec_por_estado:
        resumen_est = " | ".join(f"{k}: {v}" for k, v in sorted(rec_por_estado.items()))
        lineas_wa.append(f"  - Estados actuales: {resumen_est}")

    lineas_wa.extend(
        [
            "",
            f"*COLOCADOS EN REVISIÓN HOY:* {len(en_revision_lista)} equipo(s)",
            "",
            f"*PREPARADOS / PASADOS A LISTO HOY:* {len(preparados_lista)} equipo(s)",
            f"  - Listos para venta: *{prep_por_resultado['LISTO']}*",
            f"  - Hospital: *{prep_por_resultado['HOSPITAL']}* | Cementerio: *{prep_por_resultado['CEMENTERIO']}*",
        ]
    )
    if por_tecnico:
        lineas_wa.append("")
        lineas_wa.append("*POR USUARIO / TÉCNICO:*")
        for t in por_tecnico:
            lineas_wa.append(
                f"  - {t['tecnico']}: {t['total']} (Listos: {t['listos']}, Hosp: {t['hospital']})"
            )

    return {
        "fecha": fecha_obj.isoformat(),
        "sucursal_id": sucursal_id,
        "sucursal_nombre": sucursal_nombre,
        "total_recibidos": len(recibidos_lista),
        "total_en_revision": len(en_revision_lista),
        "total_preparados": len(preparados_lista),
        "recibidos_por_estado": rec_por_estado,
        "recibidos_por_compra": recibidos_compras,
        "preparados_por_resultado": prep_por_resultado,
        "por_tecnico": por_tecnico,
        "recibidos_por_modelo": recibidos_modelos,
        "preparados_por_modelo": preparados_modelos,
        "recibidos": recibidos_lista,
        "en_revision": en_revision_lista,
        "preparados": preparados_lista,
        "texto_whatsapp": "\n".join(lineas_wa),
    }


@enrutador.get("/inventario/equipos/reporte-diario")
def obtener_reporte_diario_equipos(
    fecha: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_REPORTE_DIARIO_EQUIPOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve el reporte diario consolidado de equipos recibidos y preparados en la fecha indicada."""
    fecha_obj = fecha or obtener_fecha_hoy()
    return _construir_reporte_diario_equipos(bd, fecha_obj, sucursal_id, usuario_actual)


@enrutador.get("/inventario/equipos/reporte-diario/excel")
def exportar_reporte_diario_equipos_excel(
    fecha: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_REPORTE_DIARIO_EQUIPOS)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Exporta a Excel (.xlsx) el reporte diario de equipos recibidos y preparados."""
    fecha_obj = fecha or obtener_fecha_hoy()
    rep = _construir_reporte_diario_equipos(bd, fecha_obj, sucursal_id, usuario_actual)
    ver_costos = puede_ver_costos(usuario_actual.rol)

    wb = Workbook()
    ws_res = wb.active
    ws_res.title = "Resumen"
    _estilo_encabezado_xlsx(ws_res, ["Indicador", "Valor"])
    ws_res.append(["Fecha", fecha_obj.strftime("%d/%m/%Y")])
    ws_res.append(["Sucursal", rep["sucursal_nombre"]])
    ws_res.append(["Total Equipos Recibidos", rep["total_recibidos"]])
    ws_res.append(["Total Colocados EN_REVISION", rep["total_en_revision"]])
    ws_res.append(["Total Equipos Preparados / Listos", rep["total_preparados"]])
    ws_res.append(["Preparados -> LISTO", rep["preparados_por_resultado"]["LISTO"]])
    ws_res.append(["Preparados -> HOSPITAL", rep["preparados_por_resultado"]["HOSPITAL"]])
    ws_res.append(["Preparados -> CEMENTERIO", rep["preparados_por_resultado"]["CEMENTERIO"]])
    ws_res.append([])
    ws_res.append(["Técnico", "Total", "Listos", "Hospital", "Cementerio"])
    for t in rep["por_tecnico"]:
        ws_res.append([t["tecnico"], t["total"], t["listos"], t["hospital"], t["cementerio"]])
    _autoajustar_xlsx(ws_res)

    ws_rec = wb.create_sheet("Recibidos del Día")
    headers_rec = [
        "Serial",
        "Marca",
        "Modelo",
        "Especificaciones",
        "Compra / Lote",
        "Sucursal",
        "Estado Actual",
        "Verificado",
        "Recibido Por",
        "Precio Promo USD",
    ]
    if ver_costos:
        headers_rec.append("Costo Total USD")
    _estilo_encabezado_xlsx(ws_rec, headers_rec)
    for r in rep["recibidos"]:
        fila = [
            r["serial"],
            r["marca"],
            r["modelo"],
            r["especificaciones"],
            r["compra"],
            r["sucursal"],
            r["estado"],
            "SÍ" if r["verificado"] else "POR VERIFICAR",
            r["recibido_por"],
            r["precio_promo_usd"],
        ]
        if ver_costos:
            fila.append(r.get("costo_total_usd", 0))
        ws_rec.append(fila)
    _autoajustar_xlsx(ws_rec)

    ws_rev = wb.create_sheet("En Revisión del Día")
    _estilo_encabezado_xlsx(
        ws_rev,
        [
            "Serial",
            "Marca",
            "Modelo",
            "Especificaciones",
            "Origen",
            "Estado Anterior",
            "Estado Actual",
            "Usuario",
            "Sucursal",
            "Hora",
            "Nota",
        ],
    )
    for r in rep["en_revision"]:
        ws_rev.append(
            [
                r["serial"],
                r["marca"],
                r["modelo"],
                r["especificaciones"],
                r["origen"],
                r["estado_anterior"],
                r["estado_actual"],
                r["usuario"],
                r["sucursal"],
                r["hora"],
                r["nota"],
            ]
        )
    _autoajustar_xlsx(ws_rev)

    ws_prep = wb.create_sheet("Preparados del Día")
    _estilo_encabezado_xlsx(
        ws_prep,
        [
            "Serial",
            "Marca",
            "Modelo",
            "Especificaciones",
            "Técnico",
            "Tipo",
            "Resultado",
            "Sucursal",
            "Hora",
            "Nota",
        ],
    )
    for p in rep["preparados"]:
        ws_prep.append(
            [
                p["serial"],
                p["marca"],
                p["modelo"],
                p["especificaciones"],
                p["tecnico"],
                p["tipo"],
                p["resultado"],
                p["sucursal"],
                p["hora"],
                p["nota"],
            ]
        )
    _autoajustar_xlsx(ws_prep)

    buf = BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="reporte_equipos_{fecha_obj.isoformat()}.xlsx"'
        },
    )


@enrutador.get("/inventario/equipos/reporte-diario/pdf")
def exportar_reporte_diario_equipos_pdf(
    fecha: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_REPORTE_DIARIO_EQUIPOS)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Genera el PDF imprimible del reporte diario de equipos recibidos y preparados."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    fecha_obj = fecha or obtener_fecha_hoy()
    rep = _construir_reporte_diario_equipos(bd, fecha_obj, sucursal_id, usuario_actual)

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
    )
    styles = getSampleStyleSheet()
    naranja = colors.HexColor("#003566")
    carbon = colors.HexColor("#001D3D")
    gris_suave = colors.HexColor("#F6F6F6")

    estilo_titulo = ParagraphStyle(
        "AlfaTitulo",
        parent=styles["Heading1"],
        fontSize=15,
        textColor=carbon,
        spaceAfter=2,
    )
    estilo_sub = ParagraphStyle(
        "AlfaSub",
        parent=styles["Normal"],
        fontSize=9,
        textColor=colors.HexColor("#525252"),
        spaceAfter=10,
    )
    estilo_sec = ParagraphStyle(
        "AlfaSec",
        parent=styles["Heading2"],
        fontSize=11,
        textColor=naranja,
        spaceBefore=10,
        spaceAfter=4,
    )
    estilo_celda = ParagraphStyle(
        "AlfaCelda",
        parent=styles["Normal"],
        fontSize=7.5,
        leading=9.5,
        textColor=carbon,
    )

    elementos: list[Any] = [
        Paragraph("ALFA IMPORTACIONES · Reporte Diario de Equipos", estilo_titulo),
        Paragraph(
            f"Fecha: <b>{fecha_obj.strftime('%d/%m/%Y')}</b> &nbsp;|&nbsp; Sucursal: <b>{rep['sucursal_nombre']}</b> &nbsp;|&nbsp; Generado por: {usuario_actual.nombre}",
            estilo_sub,
        ),
    ]

    # Resumen KPI
    kpi_data = [
        ["Recibidos del Día", "Preparados del Día", "Listos para Venta", "Hospital", "Cementerio"],
        [
            str(rep["total_recibidos"]),
            str(rep["total_preparados"]),
            str(rep["preparados_por_resultado"]["LISTO"]),
            str(rep["preparados_por_resultado"]["HOSPITAL"]),
            str(rep["preparados_por_resultado"]["CEMENTERIO"]),
        ],
    ]
    t_kpi = Table(kpi_data, colWidths=[37 * mm] * 5)
    t_kpi.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), carbon),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), 8),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("BACKGROUND", (0, 1), (-1, 1), gris_suave),
                ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 1), (-1, 1), 13),
                ("TEXTCOLOR", (2, 1), (2, 1), colors.HexColor("#047857")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#D4D4D4")),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elementos.append(t_kpi)

    # Resumen por técnico
    if rep["por_tecnico"]:
        elementos.append(Paragraph("Productividad por Técnico", estilo_sec))
        t_rows = [["Técnico", "Total", "Listos", "Hospital", "Cementerio"]]
        for t in rep["por_tecnico"]:
            t_rows.append(
                [t["tecnico"], str(t["total"]), str(t["listos"]), str(t["hospital"]), str(t["cementerio"])]
            )
        tbl_tec = Table(t_rows, colWidths=[85 * mm, 25 * mm, 25 * mm, 25 * mm, 25 * mm])
        tbl_tec.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), naranja),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("ALIGN", (1, 0), (-1, -1), "CENTER"),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E5E5E5")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, gris_suave]),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        elementos.append(tbl_tec)

    # Tabla 1: Equipos Recibidos
    elementos.append(
        Paragraph(f"1. Equipos Recibidos en el Día ({rep['total_recibidos']})", estilo_sec)
    )
    if rep["recibidos"]:
        r_rows = [["Serial", "Modelo", "Especificaciones", "Compra", "Sucursal", "Estado"]]
        for r in rep["recibidos"]:
            r_rows.append(
                [
                    Paragraph(f"<b>{r['serial']}</b>", estilo_celda),
                    Paragraph(r["modelo"], estilo_celda),
                    Paragraph(r["especificaciones"], estilo_celda),
                    Paragraph(r["compra"], estilo_celda),
                    Paragraph(r["sucursal"], estilo_celda),
                    Paragraph(r["estado"], estilo_celda),
                ]
            )
        tbl_rec = Table(
            r_rows,
            colWidths=[32 * mm, 38 * mm, 48 * mm, 24 * mm, 23 * mm, 20 * mm],
            repeatRows=1,
        )
        tbl_rec.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), carbon),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, 0), 8),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E5E5E5")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, gris_suave]),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ]
            )
        )
        elementos.append(tbl_rec)
    else:
        elementos.append(Paragraph("Sin equipos recibidos registrados en esta fecha.", estilo_sub))

    # Tabla 2: Equipos Preparados
    elementos.append(Spacer(1, 4 * mm))
    elementos.append(
        Paragraph(f"2. Equipos Preparados en el Día ({rep['total_preparados']})", estilo_sec)
    )
    if rep["preparados"]:
        p_rows = [["Serial", "Modelo", "Especificaciones", "Técnico", "Resultado", "Nota"]]
        for p in rep["preparados"]:
            p_rows.append(
                [
                    Paragraph(f"<b>{p['serial']}</b>", estilo_celda),
                    Paragraph(p["modelo"], estilo_celda),
                    Paragraph(p["especificaciones"], estilo_celda),
                    Paragraph(p["tecnico"], estilo_celda),
                    Paragraph(f"<b>{p['resultado']}</b>", estilo_celda),
                    Paragraph(p["nota"] or "—", estilo_celda),
                ]
            )
        tbl_prep = Table(
            p_rows,
            colWidths=[32 * mm, 36 * mm, 44 * mm, 28 * mm, 20 * mm, 25 * mm],
            repeatRows=1,
        )
        tbl_prep.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), carbon),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, 0), 8),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E5E5E5")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, gris_suave]),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ]
            )
        )
        elementos.append(tbl_prep)
    else:
        elementos.append(Paragraph("Sin equipos preparados registrados en esta fecha.", estilo_sub))

    doc.build(elementos)
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="reporte_equipos_{fecha_obj.isoformat()}.pdf"'
        },
    )


# ==============================================================================
# 16. AUDITORÍA DE INTEGRIDAD MENSUAL (SOLO LECTURA — VERIFICACIÓN TOTAL DE BD)
# ==============================================================================

@enrutador.get("/finanzas/auditoria/integridad-mensual")
def verificar_integridad_mensual(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    usuario_actual: Usuario = Depends(
        requerir_roles(RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION)
    ),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Ejecuta una auditoría completa de solo lectura sobre todas las tablas operativas y financieras del período."""
    from datetime import timedelta, timezone
    from zoneinfo import ZoneInfo

    from sqlalchemy import func as _func

    from app.modelos_admin import ActivoFijo, AuditLog as AuditoriaSistema, FacturaGastoFiscal
    from app.modelos_finanzas import VentaDetalle
    from app.modelos_logistica import Traslado
    from app.modelos_taller import CasoPostventa, OrdenRecepcionTecnica, Preparacion

    hoy = obtener_fecha_hoy()
    f_ini = fecha_inicio or hoy.replace(day=1)
    f_fin = fecha_fin or hoy

    tz_caracas = ZoneInfo("America/Caracas")
    dt_ini_utc = datetime(f_ini.year, f_ini.month, f_ini.day, 0, 0, 0, tzinfo=tz_caracas).astimezone(timezone.utc)
    dt_fin_utc = (
        datetime(f_fin.year, f_fin.month, f_fin.day, 0, 0, 0, tzinfo=tz_caracas) + timedelta(days=1)
    ).astimezone(timezone.utc)

    # 1. Ventas del período
    ventas_mes = (
        bd.query(Venta)
        .filter(Venta.fecha >= f_ini, Venta.fecha <= f_fin)
        .order_by(Venta.id.asc())
        .all()
    )
    ventas_activas = [v for v in ventas_mes if (v.estado or "").upper() != "ANULADA"]
    ventas_anuladas = [v for v in ventas_mes if (v.estado or "").upper() == "ANULADA"]
    total_ventas_usd = round(sum(float(v.total_promo_usd or 0) for v in ventas_activas), 2)
    ventas_sin_detalle = 0
    if ventas_activas:
        ids_v = [v.id for v in ventas_activas]
        con_det = {
            r[0]
            for r in bd.query(VentaDetalle.venta_id)
            .filter(VentaDetalle.venta_id.in_(ids_v))
            .distinct()
            .all()
        }
        ventas_sin_detalle = sum(1 for vid in ids_v if vid not in con_det)

    # 2. Pagos / Tesorería del período
    pagos_mes = (
        bd.query(Pago)
        .filter(Pago.fecha >= f_ini, Pago.fecha <= f_fin)
        .all()
    )
    pagos_ingresos = [p for p in pagos_mes if (p.tipo_movimiento or "").upper() == "INGRESO"]
    pagos_egresos = [p for p in pagos_mes if (p.tipo_movimiento or "").upper() == "EGRESO"]
    pagos_sin_instrumento = sum(1 for p in pagos_mes if p.instrumento_id is None)
    instrumentos_activos = (
        bd.query(_func.count(InstrumentoFinanciero.id))
        .filter(InstrumentoFinanciero.activo.is_(True))
        .scalar()
        or 0
    )

    # 3. Compras del período
    compras_mes = (
        bd.query(Compra)
        .filter(Compra.fecha >= f_ini, Compra.fecha <= f_fin)
        .all()
    )
    compras_por_estado: dict[str, int] = {}
    total_compras_usd = 0.0
    for c in compras_mes:
        est = (c.estado or "SIN_ESTADO").upper()
        compras_por_estado[est] = compras_por_estado.get(est, 0) + 1
        total_compras_usd += float(c.total_usd or 0)

    # 4. Inventario de Equipos (global + actividad del período)
    eq_estados_rows = (
        bd.query(Equipo.estado, _func.count(Equipo.id))
        .group_by(Equipo.estado)
        .all()
    )
    equipos_por_estado = {str(est): int(cnt) for est, cnt in eq_estados_rows}
    total_equipos = sum(equipos_por_estado.values())
    seriales_duplicados = (
        bd.query(Equipo.serial)
        .group_by(Equipo.serial)
        .having(_func.count(Equipo.id) > 1)
        .count()
    )
    equipos_sin_ubicacion = (
        bd.query(_func.count(Equipo.id))
        .filter(Equipo.ubicacion_id.is_(None))
        .scalar()
        or 0
    )
    equipos_recibidos_mes = (
        bd.query(_func.count(Equipo.id))
        .filter(Equipo.fecha_recepcion >= f_ini, Equipo.fecha_recepcion <= f_fin)
        .scalar()
        or 0
    )
    preparaciones_mes = (
        bd.query(_func.count(Preparacion.id))
        .filter(Preparacion.fecha >= f_ini, Preparacion.fecha <= f_fin)
        .scalar()
        or 0
    )
    catalogo_skus_activos = (
        bd.query(_func.count(CatalogoArticulo.id))
        .filter(CatalogoArticulo.activo.is_(True))
        .scalar()
        or 0
    )

    # 5. Traslados del período
    traslados_mes = (
        bd.query(Traslado)
        .filter(Traslado.fecha_envio >= dt_ini_utc, Traslado.fecha_envio < dt_fin_utc)
        .all()
    )
    traslados_por_estado: dict[str, int] = {}
    for t in traslados_mes:
        est = (t.estado or "").upper()
        traslados_por_estado[est] = traslados_por_estado.get(est, 0) + 1

    # 6. Gastos Operativos/Fiscales, Activos Fijos y CxC
    gastos_mes = (
        bd.query(FacturaGastoFiscal)
        .filter(FacturaGastoFiscal.fecha_emision >= f_ini, FacturaGastoFiscal.fecha_emision <= f_fin)
        .all()
    )
    total_gastos_usd = round(sum(float(g.monto_total_usd or 0) for g in gastos_mes), 2)
    activos_fijos_total = bd.query(_func.count(ActivoFijo.id)).scalar() or 0

    cxc_todas = bd.query(CuentaPorCobrar).all()
    cxc_pendientes = [c for c in cxc_todas if (c.estado or "").upper() == "PENDIENTE"]
    cxc_pagadas = [c for c in cxc_todas if (c.estado or "").upper() == "PAGADA"]
    cxc_saldo_total_usd = round(sum(float(c.saldo_pendiente_usd or 0) for c in cxc_pendientes), 2)

    # 7. Taller / Servicio Técnico
    ordenes_st_mes = (
        bd.query(_func.count(OrdenRecepcionTecnica.id))
        .filter(
            OrdenRecepcionTecnica.fecha_recepcion >= dt_ini_utc,
            OrdenRecepcionTecnica.fecha_recepcion < dt_fin_utc,
        )
        .scalar()
        or 0
    )
    casos_postventa_total = bd.query(_func.count(CasoPostventa.id)).scalar() or 0

    # 8. Bitácora de auditoría: eventos del período y acciones críticas (anulaciones / eliminaciones / correcciones)
    aud_total_mes = (
        bd.query(_func.count(AuditoriaSistema.id))
        .filter(AuditoriaSistema.fecha_hora >= dt_ini_utc, AuditoriaSistema.fecha_hora < dt_fin_utc)
        .scalar()
        or 0
    )
    aud_criticas_rows = (
        bd.query(AuditoriaSistema)
        .filter(
            AuditoriaSistema.fecha_hora >= dt_ini_utc,
            AuditoriaSistema.fecha_hora < dt_fin_utc,
            or_(
                AuditoriaSistema.accion.ilike("%ANUL%"),
                AuditoriaSistema.accion.ilike("%ELIMIN%"),
                AuditoriaSistema.accion.ilike("%BAJA%"),
                AuditoriaSistema.accion.ilike("%RESET%"),
                AuditoriaSistema.accion.ilike("%CORRECCION%"),
            ),
        )
        .order_by(AuditoriaSistema.fecha_hora.desc())
        .limit(30)
        .all()
    )
    eventos_criticos = [
        {
            "id": a.id,
            "fecha": a.fecha_hora.astimezone(tz_caracas).strftime("%Y-%m-%d %H:%M")
            if a.fecha_hora and a.fecha_hora.tzinfo
            else str(a.fecha_hora or ""),
            "usuario": a.usuario_nombre or "Sistema",
            "rol": getattr(a, "usuario_rol", None) or getattr(a, "rol", "") or "",
            "modulo": a.modulo,
            "accion": a.accion,
            "entidad_id": a.entidad_id or "—",
        }
        for a in aud_criticas_rows
    ]

    checks = [
        {
            "nombre": "Seriales únicos en Inventario",
            "estado": "OK" if seriales_duplicados == 0 else "ALERTA",
            "detalle": "0 seriales duplicados en toda la base de datos."
            if seriales_duplicados == 0
            else f"Se detectaron {seriales_duplicados} serial(es) duplicados.",
        },
        {
            "nombre": "Equipos con sucursal válida",
            "estado": "OK" if equipos_sin_ubicacion == 0 else "ALERTA",
            "detalle": f"Todos los {total_equipos} equipos tienen sucursal asignada."
            if equipos_sin_ubicacion == 0
            else f"{equipos_sin_ubicacion} equipo(s) sin ubicación.",
        },
        {
            "nombre": "Integridad de Notas de Venta",
            "estado": "OK" if ventas_sin_detalle == 0 else "ALERTA",
            "detalle": f"Las {len(ventas_activas)} notas activas del período tienen ítems válidos."
            if ventas_sin_detalle == 0
            else f"{ventas_sin_detalle} nota(s) sin detalle de ítems.",
        },
        {
            "nombre": "Movimientos de Tesorería / Pagos",
            "estado": "OK" if pagos_sin_instrumento == 0 else "ALERTA",
            "detalle": f"Los {len(pagos_mes)} movimientos del período están vinculados a cajas/bancos."
            if pagos_sin_instrumento == 0
            else f"{pagos_sin_instrumento} movimiento(s) sin caja/banco asociado.",
        },
    ]

    estado_general = "INTEGRO" if all(c["estado"] == "OK" for c in checks) else "CON_OBSERVACIONES"

    return {
        "fecha_inicio": f_ini.isoformat(),
        "fecha_fin": f_fin.isoformat(),
        "verificado_en": datetime.now(tz_caracas).strftime("%d/%m/%Y %H:%M:%S"),
        "estado_general": estado_general,
        "checks": checks,
        "resumen": {
            "ventas_activas": len(ventas_activas),
            "ventas_anuladas": len(ventas_anuladas),
            "ventas_total_promo_usd": total_ventas_usd,
            "primera_nota": ventas_mes[0].numero_venta if ventas_mes else "—",
            "ultima_nota": ventas_mes[-1].numero_venta if ventas_mes else "—",
            "pagos_total": len(pagos_mes),
            "pagos_ingresos": len(pagos_ingresos),
            "pagos_egresos": len(pagos_egresos),
            "instrumentos_activos": int(instrumentos_activos),
            "compras_mes": len(compras_mes),
            "compras_total_usd": round(total_compras_usd, 2),
            "compras_por_estado": compras_por_estado,
            "equipos_total_bd": total_equipos,
            "equipos_por_estado": equipos_por_estado,
            "equipos_recibidos_mes": int(equipos_recibidos_mes),
            "preparaciones_mes": int(preparaciones_mes),
            "catalogo_skus_activos": int(catalogo_skus_activos),
            "traslados_mes": len(traslados_mes),
            "traslados_por_estado": traslados_por_estado,
            "gastos_mes": len(gastos_mes),
            "gastos_total_usd": total_gastos_usd,
            "activos_fijos_total": int(activos_fijos_total),
            "cxc_pendientes": len(cxc_pendientes),
            "cxc_pagadas": len(cxc_pagadas),
            "cxc_saldo_pendiente_usd": cxc_saldo_total_usd,
            "ordenes_st_mes": int(ordenes_st_mes),
            "casos_postventa_total": int(casos_postventa_total),
            "auditoria_eventos_mes": int(aud_total_mes),
        },
        "eventos_criticos": eventos_criticos,
    }


@enrutador.post("/inventario/equipos/regularizar-costos-preparacion")
def regularizar_costos_preparacion_masiva(
    usuario_actual: Usuario = Depends(
        requerir_roles(RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION)
    ),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Aplica retroactivamente $1.00 de comisión de preparación + registro en Preparaciones a equipos ya cargados por Carga Masiva sin comisión."""
    from app.modelos_taller import Preparacion, ResultadoPreparacion, TipoPreparacion

    hoy = obtener_fecha_hoy()
    candidatos = (
        bd.query(Equipo)
        .filter(
            or_(
                Equipo.fecha_revision_tecnica.isnot(None),
                (Equipo.tecnico_revision.isnot(None)) & (Equipo.tecnico_revision != ""),
            ),
            (Equipo.comision_preparacion_usd.is_(None))
            | (Equipo.comision_preparacion_usd <= Decimal("0.00")),
        )
        .all()
    )

    usuarios_cache = bd.query(Usuario).all()
    actualizados = 0
    preps_creadas = 0
    seriales_muestra: list[str] = []

    for eq in candidatos:
        com = Decimal("1.00")
        eq.comision_preparacion_usd = com
        eq.costo_taller_usd = _r2(Decimal(eq.costo_taller_usd or 0) + com)
        base_primer = Decimal(eq.primer_costo_usd or 0)
        if base_primer <= Decimal("0.00"):
            base_primer = _r2(
                Decimal(eq.costo_compra_usd or 0) + Decimal(eq.costo_flete_usd or 0)
            )
            eq.primer_costo_usd = base_primer
        eq.costo_final_usd = _r2(base_primer + Decimal(eq.costo_taller_usd or 0))
        actualizados += 1
        if len(seriales_muestra) < 20:
            seriales_muestra.append(eq.serial)

        fecha_prep = eq.fecha_revision_tecnica or hoy
        prep_ex = (
            bd.query(Preparacion)
            .filter(Preparacion.equipo_id == eq.id, Preparacion.fecha == fecha_prep)
            .first()
        )
        if prep_ex is None:
            tec_nom = (eq.tecnico_revision or "").strip().lower()
            tec_id = usuario_actual.id
            if tec_nom:
                for u in usuarios_cache:
                    if tec_nom in (u.nombre or "").lower() or (u.nombre or "").lower() in tec_nom:
                        tec_id = u.id
                        break
            res_p = (
                ResultadoPreparacion.HOSPITAL.value
                if eq.estado in (EstadoEquipo.HOSPITAL.value, EstadoEquipo.POR_INCIDENCIA.value)
                else ResultadoPreparacion.LISTO.value
            )
            bd.add(
                Preparacion(
                    equipo_id=eq.id,
                    tecnico_id=tec_id,
                    fecha=fecha_prep,
                    tipo=TipoPreparacion.ESTANDAR.value,
                    pago_tecnico_usd=com,
                    resultado=res_p,
                    nota=(eq.observaciones_tecnico or "Regularización Carga Masiva de preparación")[:500],
                )
            )
            preps_creadas += 1

    if actualizados > 0:
        _registrar_auditoria_ext(
            bd,
            usuario=usuario_actual,
            modulo="TALLER_PREPARACION",
            accion="REGULARIZAR_COSTOS_PREPARACION_MASIVA",
            entidad_id=f"LOTE-{hoy.isoformat()}",
            detalle_anterior={},
            detalle_nuevo={
                "equipos_actualizados": actualizados,
                "preparaciones_creadas": preps_creadas,
                "comision_unitaria_usd": 1.0,
                "seriales_muestra": seriales_muestra,
            },
        )
        bd.commit()

    return {
        "ok": True,
        "equipos_actualizados": actualizados,
        "preparaciones_creadas": preps_creadas,
        "total_comision_agregada_usd": round(actualizados * 1.0, 2),
        "seriales_muestra": seriales_muestra,
    }

