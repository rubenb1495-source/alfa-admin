"""Endpoints extendidos portados de Tekio a Alfa Importaciones:
- Etiquetas PDF 40x30mm (NIIMBOT B1) y Carta (individual, lote/modelo, compra y traslado)
- Ficha técnica de equipos con protección anti-NULL
- Escáner QR Móvil -> PC (sesión permanente por usuario + búsqueda por serial/QR)
- Gestión de equipos en compras (listar, agregar, quitar EN_TRANSITO)
- Asignación masiva de precios de venta por modelo y especificaciones
- Reporte diario de equipos recibidos y preparados (JSON, Excel y PDF)
"""
from __future__ import annotations

import io
import os
import secrets
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from typing import Any, Literal
from urllib.parse import unquote
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Sucursal, Usuario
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

enrutador = APIRouter(prefix="/api", tags=["Operaciones Extendidas (Etiquetas, QR, Precios Lote y Reportes)"])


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

    if datos.marca is not None:
        equipo.marca = datos.marca.strip()
    if datos.modelo is not None and datos.modelo.strip():
        equipo.modelo = datos.modelo.strip()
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
    pdf_bytes = generar_etiquetas_pdf(datos_lote, formato=formato)
    nombre_archivo = f"etiquetas-serie-{len(equipos)}uds-{formato}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{nombre_archivo}"',
            "X-Etiquetas-Total": str(len(equipos)),
        },
    )


@enrutador.get("/inventario/equipos/{id_o_serial}/etiqueta-pdf")
def obtener_etiqueta_pdf_equipo(
    id_o_serial: str,
    formato: Literal["termica", "carta"] = Query(default="termica"),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ETIQUETA_PDF)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Genera o reimprime la etiqueta PDF (Code128 + QR) del equipo por su serial."""
    from app.servicios.etiquetas_pdf import generar_etiquetas_pdf

    equipo = _buscar_equipo_por_id_o_serial(bd, id_o_serial)
    if equipo.etiqueta_impresa_en is not None:
        equipo.version_etiqueta = int(equipo.version_etiqueta or 1) + 1
    elif not equipo.version_etiqueta:
        equipo.version_etiqueta = 1
    equipo.etiqueta_impresa_en = _ahora_caracas_naive()
    bd.commit()
    bd.refresh(equipo)

    pdf_bytes = generar_etiquetas_pdf([_datos_etiqueta_desde_equipo(equipo)], formato=formato)
    nombre_archivo = f"etiqueta-{equipo.serial}-v{equipo.version_etiqueta}-{formato}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{nombre_archivo}"',
            "X-Etiqueta-Version": str(equipo.version_etiqueta),
        },
    )


@enrutador.get("/compras/{compra_id}/etiquetas-pdf")
def obtener_etiquetas_pdf_lote_compra(
    compra_id: int,
    formato: Literal["termica", "carta"] = Query(default="termica"),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ETIQUETA_PDF)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Genera en lote el PDF de etiquetas (térmica o carta) para todos los equipos recibidos en la compra."""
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
    pdf_bytes = generar_etiquetas_pdf(datos_lote, formato=formato)
    nombre_archivo = f"etiquetas-{compra.numero_compra}-{formato}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{nombre_archivo}"'},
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
    """Extrae el serial limpio aunque venga desde una URL QR (?serial=...) o texto con espacios."""
    texto = (entrada or "").strip()
    if not texto:
        return ""
    if "serial=" in texto.lower():
        try:
            parsed = urlparse(texto)
            qs = parse_qs(parsed.query)
            for k, vals in qs.items():
                if k.lower() == "serial" and vals and vals[0].strip():
                    return _normalizar_serial_cedula(vals[0])
        except Exception:
            pass
        m = re.search(r"serial=([^&\s]+)", texto, flags=re.IGNORECASE)
        if m:
            return _normalizar_serial_cedula(m.group(1))
    return _normalizar_serial_cedula(texto)


def _construir_respuesta_serial_pos(bd: Session, serial_raw: str) -> dict[str, Any]:
    sn = _extraer_serial_de_entrada(serial_raw)
    if not sn:
        return {
            "encontrado": False,
            "serial": "",
            "listo_para_venta": False,
            "estado": "NO_ENCONTRADO",
            "motivo_bloqueo": "Código vacío o ilegible. Escanea nuevamente la etiqueta del equipo.",
            "equipo": None,
        }
    eq = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion), joinedload(Equipo.articulo))
        .filter(Equipo.serial == sn)
        .first()
    )
    if eq is None:
        return {
            "encontrado": False,
            "serial": sn,
            "listo_para_venta": False,
            "estado": "NO_ENCONTRADO",
            "motivo_bloqueo": f"El serial '{sn}' no existe en el inventario. Verifica con Logística o Taller.",
            "equipo": None,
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
        "serial": eq.serial,
        "listo_para_venta": listo,
        "estado": estado,
        "motivo_bloqueo": motivo_bloqueo,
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
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_PRECIO_MASIVO)),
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

    equipos = consulta.order_by(Equipo.modelo.asc(), Equipo.serial.asc()).all()
    ver_costos = puede_ver_costos(usuario_actual.rol)
    texto_busq = (busqueda or "").strip().lower()

    grupos_map: dict[tuple[str, str, str, str, str, str], dict[str, Any]] = {}
    for eq in equipos:
        clave = _clave_especificacion_equipo(eq)
        if texto_busq:
            blob = " ".join(
                [
                    getattr(eq, "marca", None) or "",
                    eq.modelo or "",
                    getattr(eq, "procesador", None) or "",
                    getattr(eq, "ram_detectada", None) or "",
                    getattr(eq, "disco_detectado", None) or "",
                    eq.configuracion or "",
                    eq.categoria or "",
                ]
            ).lower()
            if texto_busq not in blob:
                continue

        grp = grupos_map.get(clave)
        if grp is None:
            grp = {
                "clave": "|".join(clave),
                "marca": (getattr(eq, "marca", None) or "").strip(),
                "modelo": (eq.modelo or "").strip() or "Sin modelo",
                "procesador": (getattr(eq, "procesador", None) or "").strip(),
                "ram": (getattr(eq, "ram_detectada", None) or "").strip(),
                "almacenamiento": (getattr(eq, "disco_detectado", None) or "").strip(),
                "configuracion": (eq.configuracion or "").strip(),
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
            grupos_map[clave] = grp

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
            costo_tot = float(
                (eq.costo_compra_usd or 0)
                + (eq.costo_flete_usd or 0)
                + (eq.costo_taller_usd or 0)
            )
            grp["costos"].append(costo_tot)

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
    from app.modelos_taller import Preparacion

    ver_costos = puede_ver_costos(usuario_actual.rol)
    sucursal_nombre = "Todas las sucursales"
    if sucursal_id:
        suc = bd.query(Sucursal).filter(Sucursal.id == sucursal_id).first()
        if suc:
            sucursal_nombre = suc.nombre

    # 1. Equipos recibidos en la fecha
    q_rec = (
        bd.query(Equipo)
        .options(
            joinedload(Equipo.ubicacion),
            joinedload(Equipo.compra),
            joinedload(Equipo.recibido_por),
        )
        .filter(Equipo.fecha_recepcion == fecha_obj)
    )
    if sucursal_id:
        q_rec = q_rec.filter(Equipo.ubicacion_id == sucursal_id)
    equipos_recibidos = q_rec.order_by(Equipo.modelo.asc(), Equipo.serial.asc()).all()

    recibidos_lista: list[dict[str, Any]] = []
    rec_por_modelo: dict[str, int] = {}
    for eq in equipos_recibidos:
        mod = (eq.modelo or "Sin modelo").strip()
        rec_por_modelo[mod] = rec_por_modelo.get(mod, 0) + 1
        item_r: dict[str, Any] = {
            "id": eq.id,
            "serial": eq.serial,
            "marca": (getattr(eq, "marca", None) or "").strip(),
            "modelo": mod,
            "especificaciones": _specs_resumen_equipo(eq),
            "estado": eq.estado,
            "sucursal": eq.ubicacion.nombre if eq.ubicacion else "—",
            "compra": eq.compra.numero_compra if eq.compra else "Ingreso directo",
            "recibido_por": eq.recibido_por.nombre if eq.recibido_por else "—",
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
        recibidos_lista.append(item_r)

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

    preparados_lista: list[dict[str, Any]] = []
    prep_por_resultado = {"LISTO": 0, "HOSPITAL": 0, "CEMENTERIO": 0}
    prep_por_modelo: dict[str, int] = {}
    por_tecnico_map: dict[str, dict[str, Any]] = {}

    for pr in preps_db:
        eq = pr.equipo
        if eq is None:
            continue
        if sucursal_id and eq.ubicacion_id != sucursal_id:
            continue

        mod = (eq.modelo or "Sin modelo").strip()
        res_upper = (pr.resultado or "LISTO").strip().upper()
        tec_nom = pr.tecnico.nombre if pr.tecnico else "Sin técnico"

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

        preparados_lista.append(
            {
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
                "hora": pr.creado_en.strftime("%H:%M") if pr.creado_en else "",
            }
        )

    recibidos_modelos = [
        {"modelo": m, "cantidad": c}
        for m, c in sorted(rec_por_modelo.items(), key=lambda x: (-x[1], x[0]))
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
    if recibidos_modelos:
        for rm in recibidos_modelos[:12]:
            lineas_wa.append(f"  - {rm['modelo']}: {rm['cantidad']} ud(s).")
    else:
        lineas_wa.append("  - Sin ingresos registrados en esta fecha.")

    lineas_wa.extend(
        [
            "",
            f"*PREPARADOS DEL DÍA:* {len(preparados_lista)} equipo(s)",
            f"  - Listos para venta: *{prep_por_resultado['LISTO']}*",
            f"  - Hospital: *{prep_por_resultado['HOSPITAL']}* | Cementerio: *{prep_por_resultado['CEMENTERIO']}*",
        ]
    )
    if por_tecnico:
        lineas_wa.append("")
        lineas_wa.append("*POR TÉCNICO:*")
        for t in por_tecnico:
            lineas_wa.append(
                f"  - {t['tecnico']}: {t['total']} (Listos: {t['listos']}, Hosp: {t['hospital']})"
            )

    return {
        "fecha": fecha_obj.isoformat(),
        "sucursal_id": sucursal_id,
        "sucursal_nombre": sucursal_nombre,
        "total_recibidos": len(recibidos_lista),
        "total_preparados": len(preparados_lista),
        "preparados_por_resultado": prep_por_resultado,
        "por_tecnico": por_tecnico,
        "recibidos_por_modelo": recibidos_modelos,
        "preparados_por_modelo": preparados_modelos,
        "recibidos": recibidos_lista,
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
    ws_res.append(["Total Equipos Preparados", rep["total_preparados"]])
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


