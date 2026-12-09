from __future__ import annotations

import csv
import io
import re
import unicodedata
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.esquemas import normalizar_sku
from app.esquemas_logistica import normalizar_serial
from app.modelos import CatalogoArticulo, CatalogoPrecio, Sucursal, TipoArticulo, Usuario
from app.modelos_logistica import (
    Compra,
    CompraComponente,
    Equipo,
    EstadoCompra,
    EstadoEquipo,
    MovimientoInventario,
    TipoMovimientoInventario,
)
from app.rutas.administracion import registrar_auditoria
from app.rutas.logistica import ROLES_LOGISTICA
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import puede_ver_costos, requerir_roles


enrutador = APIRouter(prefix="/api/logistica", tags=["Recepción de Compras (Escáner y Masiva)"])

CONDICIONES_VALIDAS = frozenset({"EXCELENTE", "BUENO", "CON_DETALLES", "CON_FALLA"})
ESTADOS_INICIALES_VALIDOS = frozenset(
    {
        "EN_REVISION",
        EstadoEquipo.PENDIENTE_REVISION.value,
        EstadoEquipo.POR_PREPARAR.value,
        EstadoEquipo.EN_PREPARACION.value,
        EstadoEquipo.HOSPITAL.value,
        EstadoEquipo.CEMENTERIO.value,
        EstadoEquipo.LISTO.value,
    }
)

MAPA_PROCESO_A_ESTADO: dict[str, str] = {
    "REVISION": EstadoEquipo.PENDIENTE_REVISION.value,
    "REVISIÓN": EstadoEquipo.PENDIENTE_REVISION.value,
    "EN_REVISION": EstadoEquipo.PENDIENTE_REVISION.value,
    "PENDIENTE_REVISION": EstadoEquipo.PENDIENTE_REVISION.value,
    "PREPARACION": EstadoEquipo.POR_PREPARAR.value,
    "PREPARACIÓN": EstadoEquipo.POR_PREPARAR.value,
    "POR_PREPARAR": EstadoEquipo.POR_PREPARAR.value,
    "EN_PREPARACION": EstadoEquipo.EN_PREPARACION.value,
    "HOSPITAL": EstadoEquipo.HOSPITAL.value,
    "CEMENTERIO": EstadoEquipo.CEMENTERIO.value,
    "LISTO": EstadoEquipo.LISTO.value,
    "DISPONIBLE": EstadoEquipo.LISTO.value,
}


def _d2(val: Decimal | float | int) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(val: Decimal | float | int) -> float:
    return float(_d2(val))


def _norm_header(texto: Any) -> str:
    s = str(texto or "").strip().lower()
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def _parse_bool(valor: Any, default: bool = True) -> bool:
    if isinstance(valor, bool):
        return valor
    s = str(valor or "").strip().lower()
    if not s:
        return default
    if s in ("no", "n", "false", "0", "falso"):
        return False
    return True


def _generar_sku_auto(
    bd: Session,
    descripcion: str,
    categoria: str = "REPUESTO",
    skus_reservados: set[str] | None = None,
) -> str:
    pref = re.sub(r"[^A-Z0-9]+", "", (categoria or "REP").upper())[:3] or "REP"
    slug = re.sub(r"[^A-Z0-9]+", "-", (descripcion or "ITEM").upper()).strip("-")[:18] or "ITEM"
    base = f"{pref}-{slug}"
    existentes = {r[0].upper() for r in bd.query(CatalogoArticulo.sku).all()}
    if skus_reservados:
        existentes |= {s.upper() for s in skus_reservados}
    candidato = base
    n = 1
    while candidato.upper() in existentes:
        n += 1
        candidato = f"{base}-{n:02d}"
    return candidato


class EquipoRecepcionEntrada(BaseModel):
    serial: str = Field(min_length=2, max_length=100)
    modelo: str = Field(default="", max_length=160)
    articulo_id: int | None = None
    ram: str = Field(default="", max_length=60)
    almacenamiento: str = Field(default="", max_length=60)
    categoria: str = Field(default="Laptop", max_length=100)
    condicion_llegada: Literal["EXCELENTE", "BUENO", "CON_DETALLES", "CON_FALLA"] = "BUENO"
    incluye_cargador: bool = True
    observaciones_llegada: str = Field(default="", max_length=500)
    estado_inicial: Literal[
        "EN_REVISION",
        "PENDIENTE_REVISION",
        "POR_PREPARAR",
        "EN_PREPARACION",
        "HOSPITAL",
        "CEMENTERIO",
        "LISTO",
    ] = "POR_PREPARAR"
    proceso_inicial: str | None = Field(default=None, max_length=30)
    costo_compra_usd: Decimal | None = Field(default=None, ge=0)
    primer_costo_usd: Decimal | None = Field(default=None, ge=0)
    precio_promo_usd: Decimal | None = Field(default=None, ge=0)


class ComponenteRecepcionEntrada(BaseModel):
    articulo_id: int | None = None
    sku: str | None = Field(default=None, max_length=80)
    descripcion: str | None = Field(default=None, max_length=255)
    categoria: str = Field(default="REPUESTO", max_length=100)
    tipo: Literal["COMPONENTE", "ACCESORIO"] = "COMPONENTE"
    cantidad: int = Field(gt=0)
    costo_unitario_usd: Decimal = Field(default=Decimal("0"), ge=0)
    precio_promo_usd: Decimal | None = Field(default=None, ge=0)


class RecepcionCompraEntrada(BaseModel):
    sucursal_destino_id: int
    tracking_id: int | None = None
    gastos_envio_venezuela_usd: Decimal | None = Field(default=None, ge=0)
    cerrar_compra: bool = False
    equipos: list[EquipoRecepcionEntrada] = Field(default_factory=list)
    componentes: list[ComponenteRecepcionEntrada] = Field(default_factory=list)


@enrutador.get("/compras/pendientes-recepcion")
def listar_compras_pendientes_recepcion(
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    """Lista compras en estado PENDIENTE, PENDIENTE_RECEPCION, EN_TRANSITO o RECIBIDA_PARCIAL."""
    estados_abiertos = [
        EstadoCompra.PENDIENTE.value,
        "PENDIENTE_RECEPCION",
        "EN_TRANSITO",
        EstadoCompra.RECIBIDA_PARCIAL.value,
    ]
    compras = (
        bd.query(Compra)
        .options(
            joinedload(Compra.proveedor),
            joinedload(Compra.equipos),
            joinedload(Compra.componentes),
        )
        .filter(Compra.estado.in_(estados_abiertos))
        .order_by(Compra.fecha.desc(), Compra.id.desc())
        .all()
    )
    ver_costos = puede_ver_costos(usuario_actual.rol)
    salida: list[dict[str, Any]] = []
    for c in compras:
        prov_nom = c.proveedor.nombre if c.proveedor else (c.proveedor_nombre or "Sin proveedor")
        eq_recibidos = len(c.equipos or [])
        cant_esp = int(getattr(c, "cantidad_esperada", 0) or eq_recibidos)
        trackings_out = (
            [
                {
                    "id": c.id,
                    "numero_tracking": c.tracking_guia,
                    "courier": c.origen or "IMPORTACION",
                    "estado": "EN_TRANSITO",
                }
            ]
            if (c.tracking_guia or "").strip()
            else []
        )
        item: dict[str, Any] = {
            "id": c.id,
            "numero_compra": c.numero_compra,
            "origen": c.origen,
            "tipo_compra": c.origen,
            "proveedor": prov_nom,
            "fecha": c.fecha.isoformat() if c.fecha else "",
            "factura_orden": c.factura_orden or "",
            "numero_guia": c.tracking_guia or "",
            "estado": c.estado,
            "equipos_recibidos": eq_recibidos,
            "cantidad_esperada": cant_esp,
            "descripcion_lote": c.nota or "",
            "trackings": trackings_out,
        }
        if ver_costos:
            item["monto_mercancia_usd"] = _r2(c.monto_mercancia_usd or 0)
            item["taxes_usd"] = 0.0
            item["envio_miami_usd"] = _r2(c.envio_usd or 0)
            item["subtotal_miami_usd"] = _r2(Decimal(c.monto_mercancia_usd or 0) + Decimal(c.envio_usd or 0))
            item["gastos_envio_venezuela_usd"] = _r2(c.otros_gastos_usd or 0)
        salida.append(item)
    return salida


@enrutador.get("/compras/plantilla-recepcion.xlsx")
def descargar_plantilla_recepcion_xlsx(
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
) -> StreamingResponse:
    """Genera y descarga la plantilla oficial de Alfa Importaciones (.xlsx) para recepción masiva de compras."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Recepcion_Compras"

    navy = PatternFill(start_color="003566", end_color="003566", fill_type="solid")
    sub_fill = PatternFill(start_color="EDF3FA", end_color="EDF3FA", fill_type="solid")
    white_bold = Font(color="FFFFFF", bold=True, size=10)
    dark_italic = Font(color="001D3D", italic=True, size=9)

    ws.merge_cells("A1:J1")
    ws["A1"] = "ALFA IMPORTACIONES — PLANTILLA OFICIAL DE RECEPCIÓN MASIVA DE COMPRAS"
    ws["A1"].font = Font(color="FFFFFF", bold=True, size=12)
    ws["A1"].fill = PatternFill(start_color="001D3D", end_color="001D3D", fill_type="solid")
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 26

    encabezados = [
        "serial",
        "sku_o_modelo",
        "ram",
        "almacenamiento",
        "condicion_llegada",
        "incluye_cargador",
        "observaciones_llegada",
        "estado_inicial",
        "cantidad",
        "categoria",
    ]
    ws.append(encabezados)
    for col_idx in range(1, len(encabezados) + 1):
        cell = ws.cell(row=2, column=col_idx)
        cell.fill = navy
        cell.font = white_bold
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 22

    ayuda = [
        "Serial único (dejar vacío si es componente/accesorio)",
        "Opcional: SKU existente o descripción del modelo/componente",
        "Ej: 16GB DDR4",
        "Ej: 512GB NVMe",
        "EXCELENTE | BUENO | CON_DETALLES | CON_FALLA",
        "SI | NO",
        "Notas de llegada",
        "PENDIENTE_REVISION | POR_PREPARAR | HOSPITAL | CEMENTERIO | LISTO",
        "1 para equipos; cantidad para componentes",
        "Laptop | REPUESTO | ACCESORIO",
    ]
    ws.append(ayuda)
    for col_idx in range(1, len(ayuda) + 1):
        cell = ws.cell(row=3, column=col_idx)
        cell.fill = sub_fill
        cell.font = dark_italic
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[3].height = 28

    ejemplos = [
        ["SN-DEMO-ALFA-001", "Lenovo ThinkPad T14 Gen 2 i5-1145G7", "16GB", "512GB SSD", "EXCELENTE", "SI", "Sin detalles", "POR_PREPARAR", 1, "Laptop"],
        ["", "Memoria RAM 16GB DDR4 3200MHz", "", "", "EXCELENTE", "NO", "Caja sellada", "LISTO", 5, "REPUESTO"],
    ]
    for ej in ejemplos:
        ws.append(ej)

    anchos = [24, 34, 14, 16, 18, 16, 26, 22, 12, 16]
    for idx, w in enumerate(anchos, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="alfa_plantilla_recepcion_compras.xlsx"'},
    )


def _ejecutar_recepcion_compra_atomica(
    bd: Session,
    *,
    compra_id: int,
    datos: RecepcionCompraEntrada,
    usuario_actual: Usuario,
    modo: str,
) -> dict[str, Any]:
    if not datos.equipos and not datos.componentes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Debes incluir al menos un equipo serializado o un componente para recibir.",
        )

    compra = (
        bd.query(Compra)
        .options(joinedload(Compra.equipos))
        .filter(Compra.id == compra_id)
        .first()
    )
    if compra is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compra no encontrada.")

    sucursal = bd.query(Sucursal).filter(Sucursal.id == datos.sucursal_destino_id).first()
    if sucursal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sede destino no encontrada.")

    hoy = obtener_fecha_hoy()

    # Validar seriales duplicados en lote y contra BD
    seriales_lote: set[str] = set()
    seriales_norm: list[str] = []
    for eq_in in datos.equipos:
        sn = normalizar_serial(eq_in.serial)
        if sn in seriales_lote:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Serial duplicado dentro del mismo lote de recepción: '{sn}'.",
            )
        seriales_lote.add(sn)
        seriales_norm.append(sn)

    if seriales_norm:
        existentes = (
            bd.query(Equipo.serial)
            .filter(func.upper(Equipo.serial).in_(seriales_norm))
            .all()
        )
        if existentes:
            dups = ", ".join(r[0] for r in existentes[:5])
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Los siguientes seriales ya existen en el inventario: {dups}.",
            )

    if datos.gastos_envio_venezuela_usd is not None and _d2(datos.gastos_envio_venezuela_usd) > Decimal("0.00"):
        compra.otros_gastos_usd = _d2(Decimal(compra.otros_gastos_usd or 0) + _d2(datos.gastos_envio_venezuela_usd))

    gastos_log = _d2(Decimal(compra.envio_usd or 0) + Decimal(compra.otros_gastos_usd or 0))
    costo_total_lote = _d2(Decimal(compra.monto_mercancia_usd or 0) + gastos_log)
    total_unidades_base = max(len(compra.equipos or []) + len(datos.equipos), 1)
    flete_unitario = _d2(gastos_log / Decimal(total_unidades_base)) if gastos_log > 0 else Decimal("0.00")
    costo_base_auto = (
        _d2(Decimal(compra.monto_mercancia_usd or 0) / Decimal(total_unidades_base))
        if Decimal(compra.monto_mercancia_usd or 0) > 0
        else Decimal("0.00")
    )

    equipos_creados: list[Equipo] = []

    try:
        for eq_in, sn in zip(datos.equipos, seriales_norm):
            art: CatalogoArticulo | None = None
            if eq_in.articulo_id is not None:
                art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == eq_in.articulo_id).first()

            modelo_final = eq_in.modelo.strip() or (art.descripcion if art else sn)
            specs_partes = [p for p in [eq_in.ram.strip(), eq_in.almacenamiento.strip()] if p]
            config_final = " / ".join(specs_partes)

            if eq_in.primer_costo_usd is not None:
                primer_costo_eq = _d2(eq_in.primer_costo_usd)
                costo_compra = max(Decimal("0.00"), _d2(primer_costo_eq - flete_unitario))
                flete_eq = _d2(primer_costo_eq - costo_compra)
            else:
                costo_compra = _d2(eq_in.costo_compra_usd) if eq_in.costo_compra_usd is not None else costo_base_auto
                flete_eq = flete_unitario
                primer_costo_eq = _d2(costo_compra + flete_eq)

            precio_promo = _d2(eq_in.precio_promo_usd) if eq_in.precio_promo_usd is not None else Decimal("0.00")
            proc_txt = (eq_in.proceso_inicial or "").strip().upper()
            estado_resuelto = MAPA_PROCESO_A_ESTADO.get(proc_txt, MAPA_PROCESO_A_ESTADO.get(eq_in.estado_inicial, EstadoEquipo.POR_PREPARAR.value))
            estado_dest = (
                EstadoEquipo.LISTO.value
                if (compra.llega_preparada and estado_resuelto == EstadoEquipo.POR_PREPARAR.value and not proc_txt)
                else estado_resuelto
            )
            proceso_guardado = proc_txt or (
                "REVISION"
                if estado_dest == EstadoEquipo.PENDIENTE_REVISION.value
                else "HOSPITAL"
                if estado_dest == EstadoEquipo.HOSPITAL.value
                else "CEMENTERIO"
                if estado_dest == EstadoEquipo.CEMENTERIO.value
                else "PREPARACION"
            )

            cargador_txt = "Con cargador" if eq_in.incluye_cargador else "Sin cargador"
            nota_partes = [f"Condición: {eq_in.condicion_llegada}", cargador_txt]
            if eq_in.observaciones_llegada.strip():
                nota_partes.append(eq_in.observaciones_llegada.strip())

            nuevo_eq = Equipo(
                serial=sn,
                articulo_id=art.id if art else None,
                compra_id=compra.id,
                modelo=modelo_final,
                configuracion=config_final,
                grado_estetico=eq_in.condicion_llegada,
                proceso_inicial=proceso_guardado,
                categoria=eq_in.categoria.strip() or "Laptop",
                ubicacion_id=sucursal.id,
                estado=estado_dest,
                costo_compra_usd=costo_compra,
                costo_flete_usd=flete_eq,
                costo_taller_usd=Decimal("0.00"),
                primer_costo_usd=primer_costo_eq,
                comision_preparacion_usd=Decimal("0.00"),
                costo_final_usd=primer_costo_eq,
                precio_promo_usd=precio_promo,
                recibido_por_id=usuario_actual.id,
                fecha_recepcion=hoy,
                nota=" · ".join(nota_partes),
            )
            bd.add(nuevo_eq)
            bd.flush()

            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.COMPRA.value,
                    equipo_id=nuevo_eq.id,
                    articulo_id=nuevo_eq.articulo_id,
                    cantidad=1,
                    costo_unitario_usd=primer_costo_eq,
                    sucursal_id=sucursal.id,
                    documento_ref=compra.numero_compra,
                    usuario_id=usuario_actual.id,
                    motivo=f"Recepción {modo} compra {compra.numero_compra} → {proceso_guardado} ({eq_in.condicion_llegada})",
                )
            )
            equipos_creados.append(nuevo_eq)

        componentes_recibidos = 0
        componentes_detalle: list[dict[str, Any]] = []
        for comp_in in datos.componentes:
            art: CatalogoArticulo | None = None
            if comp_in.articulo_id is not None:
                art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == comp_in.articulo_id).first()
                if art is None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"Artículo/componente ID {comp_in.articulo_id} no encontrado.",
                    )
            else:
                sku_raw = (comp_in.sku or "").strip()
                desc_comp = (comp_in.descripcion or "").strip()
                cat_comp = (comp_in.categoria or "REPUESTO").strip() or "REPUESTO"
                if sku_raw:
                    sku_norm = normalizar_sku(sku_raw)
                    art = (
                        bd.query(CatalogoArticulo)
                        .filter(func.upper(CatalogoArticulo.sku) == sku_norm.upper())
                        .first()
                    )
                    if art is None:
                        if not desc_comp:
                            raise HTTPException(
                                status_code=status.HTTP_404_NOT_FOUND,
                                detail=f"SKU '{sku_norm}' no existe en el catálogo y falta la descripción para crearlo.",
                            )
                        tipo_val = (
                            TipoArticulo.ACCESORIO.value
                            if comp_in.tipo == "ACCESORIO" or cat_comp.upper() == "ACCESORIO"
                            else TipoArticulo.COMPONENTE.value
                        )
                        art = CatalogoArticulo(
                            sku=sku_norm,
                            descripcion=desc_comp,
                            tipo=tipo_val,
                            categoria=cat_comp,
                            activo=True,
                        )
                        bd.add(art)
                        bd.flush()
                        bd.add(
                            CatalogoPrecio(
                                articulo_id=art.id,
                                fecha_vigencia=hoy,
                                costo_referencia_usd=_d2(comp_in.costo_unitario_usd),
                                precio_promo_usd=_d2(comp_in.precio_promo_usd or comp_in.costo_unitario_usd),
                                creado_por_id=usuario_actual.id,
                            )
                        )
                else:
                    if not desc_comp:
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Cada componente nuevo debe incluir articulo_id o una descripción para generar su SKU automáticamente.",
                        )
                    sku_auto = _generar_sku_auto(bd, desc_comp, categoria=cat_comp)
                    tipo_val = (
                        TipoArticulo.ACCESORIO.value
                        if comp_in.tipo == "ACCESORIO" or cat_comp.upper() == "ACCESORIO"
                        else TipoArticulo.COMPONENTE.value
                    )
                    art = CatalogoArticulo(
                        sku=sku_auto,
                        descripcion=desc_comp,
                        tipo=tipo_val,
                        categoria=cat_comp,
                        activo=True,
                    )
                    bd.add(art)
                    bd.flush()
                    bd.add(
                        CatalogoPrecio(
                            articulo_id=art.id,
                            fecha_vigencia=hoy,
                            costo_referencia_usd=_d2(comp_in.costo_unitario_usd),
                            precio_promo_usd=_d2(comp_in.precio_promo_usd or comp_in.costo_unitario_usd),
                            creado_por_id=usuario_actual.id,
                        )
                    )

            bd.add(
                CompraComponente(
                    compra_id=compra.id,
                    articulo_id=art.id,
                    cantidad=comp_in.cantidad,
                    cantidad_recibida=comp_in.cantidad,
                    costo_unitario_usd=_d2(comp_in.costo_unitario_usd),
                    costo_flete_unitario_usd=Decimal("0.00"),
                )
            )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.COMPRA.value,
                    equipo_id=None,
                    articulo_id=art.id,
                    cantidad=comp_in.cantidad,
                    costo_unitario_usd=_d2(comp_in.costo_unitario_usd),
                    sucursal_id=sucursal.id,
                    documento_ref=compra.numero_compra,
                    usuario_id=usuario_actual.id,
                    motivo=f"Recepción {modo} componente compra {compra.numero_compra}",
                )
            )
            componentes_recibidos += comp_in.cantidad
            componentes_detalle.append(
                {
                    "articulo_id": art.id,
                    "sku": art.sku,
                    "descripcion": art.descripcion,
                    "categoria": art.categoria,
                    "cantidad": comp_in.cantidad,
                }
            )

        total_eq_compra = len(compra.equipos or []) + len(equipos_creados)
        pendientes_transito = sum(
            1 for e in (compra.equipos or []) if e.estado == EstadoEquipo.EN_TRANSITO.value
        )
        estado_anterior = compra.estado
        if datos.cerrar_compra and pendientes_transito == 0:
            compra.estado = EstadoCompra.RECIBIDA.value
            # Prorrateo final consolidado de flete/envío acumulado entre todos los equipos recibidos
            todos_recibidos = [
                e for e in (compra.equipos or []) if e.estado != EstadoEquipo.EN_TRANSITO.value
            ] + equipos_creados
            if todos_recibidos and gastos_log > Decimal("0.00"):
                flete_final_u = _d2(gastos_log / Decimal(len(todos_recibidos)))
                for eq_r in todos_recibidos:
                    eq_r.costo_flete_usd = flete_final_u
                    eq_r.primer_costo_usd = _d2(Decimal(eq_r.costo_compra_usd or 0) + flete_final_u)
                    eq_r.costo_final_usd = _d2(
                        Decimal(eq_r.primer_costo_usd or 0)
                        + Decimal(eq_r.costo_taller_usd or 0)
                        + Decimal(eq_r.costo_componentes_usd or 0)
                        + Decimal(eq_r.comision_preparacion_usd or 0)
                    )
        else:
            compra.estado = EstadoCompra.RECIBIDA_PARCIAL.value

        registrar_auditoria(
            bd,
            usuario_actual,
            "LOGISTICA_RECEPCION",
            "RECEPCION_COMPRA",
            compra.numero_compra,
            {"estado_compra": estado_anterior},
            {
                "modo": modo,
                "estado_compra": compra.estado,
                "sucursal_destino": sucursal.nombre,
                "equipos_recibidos": len(equipos_creados),
                "componentes_recibidos": componentes_recibidos,
                "seriales": seriales_norm[:20],
            },
        )
        bd.commit()
    except HTTPException:
        bd.rollback()
        raise
    except Exception as exc:
        bd.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Error al procesar la recepción: {exc}",
        ) from exc

    ver_costos = puede_ver_costos(usuario_actual.rol)
    return {
        "compra_id": compra.id,
        "numero_compra": compra.numero_compra,
        "estado_compra": compra.estado,
        "sucursal_destino": sucursal.nombre,
        "equipos_recibidos": len(equipos_creados),
        "componentes_recibidos": componentes_recibidos,
        "componentes": componentes_detalle,
        "total_equipos_compra": total_eq_compra,
        "equipos": [
            {
                "id": e.id,
                "serial": e.serial,
                "modelo": e.modelo,
                "configuracion": e.configuracion,
                "estado": e.estado,
                "proceso_inicial": e.proceso_inicial,
                "condicion_llegada": e.grado_estetico,
                **(
                    {
                        "costo_compra_usd": _r2(e.costo_compra_usd),
                        "costo_flete_usd": _r2(e.costo_flete_usd),
                        "primer_costo_usd": _r2(e.primer_costo_usd),
                        "costo_final_usd": _r2(e.costo_final_usd),
                    }
                    if ver_costos
                    else {}
                ),
            }
            for e in equipos_creados
        ],
    }


@enrutador.post("/compras/{compra_id}/recibir", status_code=status.HTTP_201_CREATED)
def recibir_compra_uno_a_uno(
    compra_id: int,
    datos: RecepcionCompraEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Modo 1: Recepción uno a uno (escáner / manual) parcial o total de una compra."""
    return _ejecutar_recepcion_compra_atomica(
        bd,
        compra_id=compra_id,
        datos=datos,
        usuario_actual=usuario_actual,
        modo="UNO_A_UNO",
    )


def _leer_archivo_recepcion(contenido: bytes, nombre: str) -> list[dict[str, Any]]:
    ext = (nombre or "").lower()
    if ext.endswith(".csv"):
        texto = contenido.decode("utf-8-sig", errors="replace")
        delim = ";" if texto[:2048].count(";") > texto[:2048].count(",") else ","
        filas_raw = list(csv.reader(io.StringIO(texto), delimiter=delim))
        if not filas_raw:
            return []
        headers = [_norm_header(h) for h in filas_raw[0]]
        salida: list[dict[str, Any]] = []
        for row in filas_raw[1:]:
            if not any(str(c or "").strip() for c in row):
                continue
            salida.append({headers[i]: (row[i] if i < len(row) else "") for i in range(len(headers))})
        return salida

    wb = load_workbook(io.BytesIO(contenido), data_only=True)
    ws = wb.active
    todas = list(ws.iter_rows(values_only=True))
    if not todas:
        return []
    idx_h = 0
    for i, row in enumerate(todas[:8]):
        norm_row = [_norm_header(c) for c in row]
        if "serial" in norm_row or "sku_o_modelo" in norm_row or "modelo" in norm_row:
            idx_h = i
            break
    headers = [_norm_header(h) for h in todas[idx_h]]
    salida = []
    for row in todas[idx_h + 1 :]:
        if not any(c is not None and str(c).strip() for c in row):
            continue
        primera_celda = str(row[0] or "").strip().lower()
        segunda_celda = str(row[1] or "").strip().lower() if len(row) > 1 else ""
        if primera_celda.startswith("serial único") or segunda_celda.startswith("opcional:"):
            continue
        salida.append({headers[i]: (row[i] if i < len(row) else None) for i in range(len(headers))})
    return salida


@enrutador.post("/compras/{compra_id}/recibir/preview")
async def preview_recepcion_masiva_compra(
    compra_id: int,
    archivo: UploadFile = File(...),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Modo 2 — Paso 1: Valida archivo .xlsx/.csv de recepción masiva contra inventario y catálogo."""
    compra = bd.query(Compra).filter(Compra.id == compra_id).first()
    if compra is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compra no encontrada.")

    contenido = await archivo.read()
    if not contenido:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="El archivo está vacío.")

    try:
        filas_raw = _leer_archivo_recepcion(contenido, archivo.filename or "recepcion.xlsx")
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No se pudo leer el archivo: {exc}",
        ) from exc

    if not filas_raw:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El archivo no contiene filas de datos.",
        )

    articulos = bd.query(CatalogoArticulo).all()
    mapa_sku = {a.sku.strip().upper(): a for a in articulos}

    seriales_bd = {r[0].upper() for r in bd.query(Equipo.serial).all()}
    seriales_archivo: set[str] = set()
    skus_generados_archivo: set[str] = set()

    filas_validacion: list[dict[str, Any]] = []
    validas = 0
    con_errores = 0

    for idx, row in enumerate(filas_raw, start=1):
        errores: list[str] = []
        serial_crudo = str(row.get("serial") or "").strip()
        sku_col = str(row.get("sku") or row.get("codigo") or "").strip()
        desc_col = str(row.get("descripcion") or row.get("nombre") or "").strip()
        sku_o_modelo = str(row.get("sku_o_modelo") or row.get("modelo") or desc_col or sku_col or "").strip()
        categoria_col = str(row.get("categoria") or "").strip()
        ram = str(row.get("ram") or "").strip()
        almacenamiento = str(row.get("almacenamiento") or row.get("ssd") or "").strip()
        cond = str(row.get("condicion_llegada") or "BUENO").strip().upper() or "BUENO"
        incluye_cargador = _parse_bool(row.get("incluye_cargador"), True)
        obs = str(row.get("observaciones_llegada") or row.get("observaciones") or "").strip()
        estado_ini = str(row.get("estado_inicial") or "POR_PREPARAR").strip().upper() or "POR_PREPARAR"
        try:
            cantidad = int(float(row.get("cantidad") or 1))
        except (TypeError, ValueError):
            cantidad = 1

        if cond not in CONDICIONES_VALIDAS:
            errores.append(f"Condición inválida '{cond}' (usa EXCELENTE, BUENO, CON_DETALLES o CON_FALLA).")
            cond = "BUENO"
        if estado_ini not in ESTADOS_INICIALES_VALIDOS:
            errores.append(f"Estado inicial inválido '{estado_ini}' (usa POR_PREPARAR, PENDIENTE_REVISION, HOSPITAL o LISTO).")
            estado_ini = "POR_PREPARAR"

        clave_lookup = (sku_col or sku_o_modelo).upper()
        art_match = mapa_sku.get(clave_lookup) if clave_lookup else None
        sku_sugerido = art_match.sku if art_match else ""
        sku_auto = False

        if serial_crudo:
            sn = normalizar_serial(serial_crudo)
            if sn in seriales_bd:
                errores.append(f"Serial '{sn}' ya existe en inventario.")
            if sn in seriales_archivo:
                errores.append(f"Serial '{sn}' repetido en este archivo.")
            seriales_archivo.add(sn)
            if not sku_o_modelo:
                errores.append("Falta sku_o_modelo.")
            tipo_fila = "EQUIPO"
        else:
            sn = ""
            tipo_fila = "COMPONENTE"
            if art_match is None:
                desc_efectiva = desc_col or sku_o_modelo
                if sku_col:
                    sku_sugerido = normalizar_sku(sku_col)
                    if not desc_efectiva or desc_efectiva.upper() == sku_col.upper():
                        errores.append(
                            f"SKU '{sku_col}' no encontrado en el catálogo; agrega descripción para crearlo automáticamente."
                        )
                elif desc_efectiva:
                    sku_sugerido = _generar_sku_auto(
                        bd,
                        desc_efectiva,
                        categoria=categoria_col or "REPUESTO",
                        skus_reservados=skus_generados_archivo,
                    )
                    sku_auto = True
                    skus_generados_archivo.add(sku_sugerido.upper())
                else:
                    errores.append("Falta SKU o descripción para el componente/accesorio.")
            if cantidad <= 0:
                errores.append("La cantidad debe ser mayor a 0.")

        es_valida = len(errores) == 0
        if es_valida:
            validas += 1
        else:
            con_errores += 1

        filas_validacion.append(
            {
                "fila": idx,
                "tipo": tipo_fila,
                "valida": es_valida,
                "errores": errores,
                "serial": sn,
                "sku": sku_sugerido,
                "sku_generado_auto": sku_auto,
                "sku_o_modelo": sku_o_modelo,
                "descripcion": desc_col or sku_o_modelo,
                "categoria": categoria_col or ("Laptop" if tipo_fila == "EQUIPO" else "REPUESTO"),
                "articulo_id": art_match.id if art_match else None,
                "ram": ram,
                "almacenamiento": almacenamiento,
                "condicion_llegada": cond,
                "incluye_cargador": incluye_cargador,
                "observaciones_llegada": obs,
                "estado_inicial": MAPA_PROCESO_A_ESTADO.get(estado_ini, "POR_PREPARAR"),
                "cantidad": cantidad,
            }
        )

    return {
        "compra_id": compra.id,
        "numero_compra": compra.numero_compra,
        "total_filas": len(filas_validacion),
        "validas": validas,
        "con_errores": con_errores,
        "filas": filas_validacion,
    }


@enrutador.post("/compras/{compra_id}/recibir/confirmar", status_code=status.HTTP_201_CREATED)
def confirmar_recepcion_masiva_compra(
    compra_id: int,
    datos: RecepcionCompraEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Modo 2 — Paso 2: Confirmación atómica de recepción masiva (rollback completo si falla cualquier fila)."""
    return _ejecutar_recepcion_compra_atomica(
        bd,
        compra_id=compra_id,
        datos=datos,
        usuario_actual=usuario_actual,
        modo="MASIVA_XLSX",
    )
