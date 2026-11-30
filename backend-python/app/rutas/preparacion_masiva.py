from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.configuracion import configuracion
from app.esquemas import normalizar_sku
from app.esquemas_logistica import normalizar_serial
from app.modelos import CatalogoArticulo, EstadoSucursal, RolUsuario, Sucursal, Usuario
from app.modelos_contabilidad import EquipoComponenteInstalado
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    HistorialEstadoEquipo,
    MovimientoInventario,
    TipoMovimientoInventario,
)
from app.modelos_taller import (
    EstadoRequisicionRepuesto,
    PrioridadRequisicion,
    RequisicionRepuesto,
)
from app.rutas.logistica import calcular_stock_componente
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import (
    ROLES_ADMINISTRATIVOS,
    obtener_usuario_actual,
    requerir_roles,
)
from app.servicios.contabilidad import crear_asiento_contable

enrutador = APIRouter(tags=["Preparación Masiva y Requisiciones"])

ROLES_PREPARACION_MASIVA: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LOGISTICA.value,
    RolUsuario.TECNICO.value,
    RolUsuario.LIDER.value,
)

ROLES_GESTION_REQUISICIONES: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LOGISTICA.value,
)

COLUMNAS_PREPARACION_28: list[str] = [
    # 1. Diagnóstico Hardware (13)
    "Fecha",
    "Tecnico",
    "Marca",
    "Modelo",
    "Serial",
    "Windows",
    "Licencia_BIOS",
    "Procesador",
    "GPU_Video",
    "RAM_Detectada_Placa",
    "Disco_Detectado_Placa",
    "Bateria_Salud_Real",
    "MAC_Address",
    # 2. Componentes/Repuestos Instalados (12 en pares)
    "RAM_Agregada",
    "RAM_Almacen",
    "Disco_Agregado",
    "Disco_Almacen",
    "Bateria_Agregada",
    "Bateria_Almacen",
    "Pantalla_Agregada",
    "Pantalla_Almacen",
    "Teclado_Agregado",
    "Teclado_Almacen",
    "Otros_Agregado",
    "Otros_Almacen",
    # 3. Incidencia y Requisición de Compras (3)
    "Repuesto_Faltante",
    "Prioridad",
    "Observaciones_Tecnico",
]

PARES_COMPONENTES: list[tuple[str, str, str]] = [
    ("RAM", "RAM_Agregada", "RAM_Almacen"),
    ("Disco", "Disco_Agregado", "Disco_Almacen"),
    ("Batería", "Bateria_Agregada", "Bateria_Almacen"),
    ("Pantalla", "Pantalla_Agregada", "Pantalla_Almacen"),
    ("Teclado", "Teclado_Agregado", "Teclado_Almacen"),
    ("Otros", "Otros_Agregado", "Otros_Almacen"),
]

VALORES_VACIOS_COMPONENTE: set[str] = {
    "",
    "NO",
    "N/A",
    "NA",
    "NINGUNO",
    "NINGUNA",
    "NONE",
    "NULL",
    "-",
    "0",
    "SIN CAMBIOS",
}

PATRONES_USB_DIAGNOSTICO: tuple[str, ...] = (
    "generic flash disk",
    "usb device",
    "usb flash",
    "mass storage",
    "datatraveler",
    "sandisk cruzer",
    "pendrive",
)

ORDEN_PRIORIDAD = {"ALTA": 1, "MEDIA": 2, "BAJA": 3}


def _ahora_caracas() -> datetime:
    return datetime.now(ZoneInfo(configuracion.ZONA_HORARIA))


def reparar_mojibake(texto: str) -> str:
    """Corrige secuencias típicas de doble codificación UTF-8/Latin-1 (ej. 'MÃ³dulo(s)' -> 'Módulo(s)')."""
    if not texto:
        return ""
    s = str(texto).strip()
    if any(marca in s for marca in ("Ã", "Â", "â€", "Ð")):
        try:
            reparado = s.encode("latin-1").decode("utf-8")
            return reparado.strip()
        except Exception:
            pass
    return s


def limpiar_disco_detectado(texto: str) -> str:
    """Elimina memorias USB de diagnóstico (ej. 'Generic Flash Disk USB Device') de Disco_Detectado_Placa."""
    limpio = reparar_mojibake(texto)
    if not limpio:
        return ""
    partes = [p.strip() for p in re.split(r"\s*\|\s*", limpio) if p.strip()]
    reales = [
        p
        for p in partes
        if not any(pat in p.lower() for pat in PATRONES_USB_DIAGNOSTICO)
    ]
    return " | ".join(reales)


def _normalizar_clave_columna(col: str) -> str:
    limpia = reparar_mojibake(col or "").strip().lower()
    reemplazos = {"á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ñ": "n"}
    for a, b in reemplazos.items():
        limpia = limpia.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "_", limpia).strip("_")


def _leer_archivo_preparacion(contenido: bytes, nombre_archivo: str) -> list[tuple[int, dict[str, str]]]:
    nombre_l = (nombre_archivo or "").lower()
    if nombre_l.endswith(".xlsx"):
        wb = load_workbook(io.BytesIO(contenido), data_only=True)
        ws = wb.active
        filas_raw = list(ws.iter_rows(values_only=True))
        if not filas_raw:
            return []
        headers = [_normalizar_clave_columna(str(c or "")) for c in filas_raw[0]]
        salida: list[tuple[int, dict[str, str]]] = []
        for idx, row in enumerate(filas_raw[1:], start=2):
            if not any(v is not None and str(v).strip() != "" for v in row):
                continue
            d: dict[str, str] = {}
            for i, col in enumerate(headers):
                if not col:
                    continue
                val = row[i] if i < len(row) else None
                d[col] = reparar_mojibake("" if val is None else str(val))
            salida.append((idx, d))
        return salida

    # CSV: soportar UTF-8 con/sin BOM o Latin-1 y detectar delimitador ';' o ','
    try:
        texto = contenido.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = contenido.decode("latin-1", errors="replace")

    primera_linea = next((ln for ln in texto.splitlines() if ln.strip()), "")
    delimitador = ";" if primera_linea.count(";") >= primera_linea.count(",") and ";" in primera_linea else ","

    lector = csv.DictReader(io.StringIO(texto), delimiter=delimitador)
    salida = []
    for idx, row in enumerate(lector, start=2):
        if not row or not any((v or "").strip() for v in row.values()):
            continue
        d = {
            _normalizar_clave_columna(k or ""): reparar_mojibake(v or "")
            for k, v in row.items()
            if k is not None
        }
        salida.append((idx, d))
    return salida


def _normalizar_prioridad(val: str) -> str:
    v = reparar_mojibake(val or "").strip().upper()
    if v in {PrioridadRequisicion.ALTA.value, "HIGH", "URGENTE"}:
        return PrioridadRequisicion.ALTA.value
    if v in {PrioridadRequisicion.BAJA.value, "LOW"}:
        return PrioridadRequisicion.BAJA.value
    return PrioridadRequisicion.MEDIA.value


def _parsear_cantidad_y_termino(texto: str) -> tuple[int, str]:
    s = reparar_mojibake(texto).strip()
    m = re.match(r"^(\d+)\s*[xX×]\s*(.+)$", s)
    if m:
        return max(1, int(m.group(1))), m.group(2).strip()
    return 1, s


def _buscar_articulo_componente(
    termino: str,
    mapa_sku: dict[str, CatalogoArticulo],
    lista_articulos: list[CatalogoArticulo],
) -> CatalogoArticulo | None:
    t_limpio = termino.strip()
    if not t_limpio:
        return None
    try:
        sku_cand = normalizar_sku(t_limpio)
    except ValueError:
        sku_cand = t_limpio.upper()
    if sku_cand in mapa_sku:
        return mapa_sku[sku_cand]
    t_lower = t_limpio.lower()
    for art in lista_articulos:
        if art.descripcion.strip().lower() == t_lower:
            return art
    for art in lista_articulos:
        if t_lower in art.descripcion.lower() or t_lower in art.sku.lower():
            return art
    return None


def _buscar_sucursal(
    nombre_almacen: str,
    sucursales: list[Sucursal],
    fallback_id: int,
) -> tuple[int, str, bool]:
    n = reparar_mojibake(nombre_almacen or "").strip()
    if not n:
        fb = next((s for s in sucursales if s.id == fallback_id), None)
        return fallback_id, (fb.nombre if fb else f"Sucursal #{fallback_id}"), True
    n_low = n.lower()
    for s in sucursales:
        if s.nombre.strip().lower() == n_low:
            return s.id, s.nombre, True
    for s in sucursales:
        if n_low in s.nombre.lower() or s.nombre.lower() in n_low:
            return s.id, s.nombre, True
    return fallback_id, n, False


def _generar_codigo_requisicion(bd: Session, correlativo_extra: int = 0) -> str:
    total = bd.query(func.count(RequisicionRepuesto.id)).scalar() or 0
    seq = int(total) + 1 + correlativo_extra
    while True:
        cand = f"REQ-{seq:04d}"
        if not bd.query(RequisicionRepuesto.id).filter(RequisicionRepuesto.codigo == cand).first():
            return cand
        seq += 1


def _analizar_lote_preparacion(
    bd: Session,
    filas_crudas: list[tuple[int, dict[str, str]]],
) -> dict[str, Any]:
    sucursales = (
        bd.query(Sucursal)
        .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
        .order_by(Sucursal.id.asc())
        .all()
    )
    articulos = (
        bd.query(CatalogoArticulo)
        .options(joinedload(CatalogoArticulo.precios))
        .filter(CatalogoArticulo.activo.is_(True))
        .all()
    )
    mapa_sku = {a.sku.upper(): a for a in articulos}

    seriales_archivo: list[str] = []
    for _, raw in filas_crudas:
        s_raw = raw.get("serial", "").strip()
        if s_raw:
            seriales_archivo.append(normalizar_serial(s_raw))

    equipos_db = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion))
        .filter(Equipo.serial.in_(set(seriales_archivo)))
        .all()
        if seriales_archivo
        else []
    )
    mapa_equipos = {e.serial: e for e in equipos_db}

    # Control de consumo acumulado en memoria para validar stock real del lote
    consumo_acumulado: dict[tuple[int, int], int] = defaultdict(int)
    stock_cache: dict[tuple[int, int], int] = {}

    filas_resultado: list[dict[str, Any]] = []
    total_listos = 0
    total_incidencia = 0
    total_errores = 0
    total_requisiciones = 0
    total_componentes = 0

    for num_fila, raw in filas_crudas:
        errores: list[str] = []
        advertencias: list[str] = []

        serial_raw = raw.get("serial", "").strip()
        serial_norm = normalizar_serial(serial_raw) if serial_raw else ""
        equipo = mapa_equipos.get(serial_norm) if serial_norm else None

        if not serial_norm:
            errores.append("Falta el campo obligatorio 'Serial'.")
        elif equipo is None:
            errores.append(f"El serial '{serial_norm}' no existe en el inventario.")
        elif equipo.estado in {EstadoEquipo.VENDIDO.value, EstadoEquipo.EN_TRANSITO.value}:
            errores.append(f"El equipo '{serial_norm}' está en estado '{equipo.estado}' y no puede prepararse.")

        marca = raw.get("marca", "").strip()
        modelo = raw.get("modelo", "").strip()
        marca_modelo = " ".join(p for p in (marca, modelo) if p).strip() or (equipo.modelo if equipo else "")
        tecnico = raw.get("tecnico", "").strip()
        fecha_txt = raw.get("fecha", "").strip()

        ficha = {
            "windows_os": raw.get("windows", "").strip(),
            "licencia_bios": raw.get("licencia_bios", "").strip(),
            "procesador": raw.get("procesador", "").strip(),
            "gpu_video": raw.get("gpu_video", "").strip(),
            "ram_detectada": raw.get("ram_detectada_placa", "").strip(),
            "disco_detectado": limpiar_disco_detectado(raw.get("disco_detectado_placa", "")),
            "bateria_salud_real": raw.get("bateria_salud_real", "").strip(),
            "mac_address": raw.get("mac_address", "").strip(),
            "observaciones_tecnico": raw.get("observaciones_tecnico", "").strip(),
        }

        componentes_fila: list[dict[str, Any]] = []
        if equipo is not None:
            for etiqueta_par, col_comp, col_alm in PARES_COMPONENTES:
                val_comp = raw.get(_normalizar_clave_columna(col_comp), "").strip()
                if not val_comp or val_comp.upper() in VALORES_VACIOS_COMPONENTE:
                    continue
                cant_comp, termino_comp = _parsear_cantidad_y_termino(val_comp)
                val_alm = raw.get(_normalizar_clave_columna(col_alm), "").strip()
                suc_id, suc_nombre, suc_ok = _buscar_sucursal(val_alm, sucursales, equipo.ubicacion_id)
                if not suc_ok:
                    errores.append(
                        f"{etiqueta_par}: almacén '{val_alm}' no encontrado."
                    )
                    continue
                art = _buscar_articulo_componente(termino_comp, mapa_sku, articulos)
                if art is None:
                    errores.append(
                        f"{etiqueta_par}: componente '{termino_comp}' no encontrado en el catálogo."
                    )
                    continue

                clave_stock = (art.id, suc_id)
                if clave_stock not in stock_cache:
                    stock_cache[clave_stock] = calcular_stock_componente(bd, art.id, suc_id)
                disponible_actual = stock_cache[clave_stock] - consumo_acumulado[clave_stock]
                if disponible_actual < cant_comp:
                    errores.append(
                        f"{etiqueta_par}: stock insuficiente de '{art.sku}' en {suc_nombre} "
                        f"(disponible: {max(0, disponible_actual)}, requerido: {cant_comp})."
                    )
                    continue

                consumo_acumulado[clave_stock] += cant_comp
                costo_unit = Decimal("0")
                if art.precios:
                    precios_ord = sorted(art.precios, key=lambda p: (p.fecha_vigencia, p.id), reverse=True)
                    costo_unit = Decimal(precios_ord[0].costo_referencia_usd or 0)
                costo_total = (costo_unit * cant_comp).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

                componentes_fila.append(
                    {
                        "categoria_par": etiqueta_par,
                        "articulo_id": art.id,
                        "sku": art.sku,
                        "descripcion": art.descripcion,
                        "almacen_id": suc_id,
                        "almacen_nombre": suc_nombre,
                        "cantidad": cant_comp,
                        "costo_unitario_usd": float(costo_unit),
                        "costo_total_usd": float(costo_total),
                    }
                )

        repuesto_faltante_raw = raw.get("repuesto_faltante", "").strip()
        repuestos_lista = [
            r.strip()
            for r in repuesto_faltante_raw.split(",")
            if r.strip() and r.strip().upper() not in VALORES_VACIOS_COMPONENTE
        ]
        prioridad = _normalizar_prioridad(raw.get("prioridad", "")) if repuestos_lista else ""
        estado_destino = (
            EstadoEquipo.POR_INCIDENCIA.value if repuestos_lista else EstadoEquipo.LISTO.value
        )

        es_valida = len(errores) == 0
        if es_valida:
            if estado_destino == EstadoEquipo.POR_INCIDENCIA.value:
                total_incidencia += 1
            else:
                total_listos += 1
            total_requisiciones += len(repuestos_lista)
            total_componentes += len(componentes_fila)
        else:
            total_errores += 1

        filas_resultado.append(
            {
                "fila": num_fila,
                "valida": es_valida,
                "equipo_id": equipo.id if equipo else None,
                "serial": serial_norm,
                "marca_modelo": marca_modelo,
                "tecnico": tecnico,
                "fecha": fecha_txt,
                "ubicacion_actual": equipo.ubicacion.nombre if (equipo and equipo.ubicacion) else "",
                "estado_actual": equipo.estado if equipo else "",
                "estado_destino": estado_destino,
                "ficha_tecnica": ficha,
                "componentes_a_descontar": componentes_fila,
                "requisiciones_a_crear": [
                    {
                        "repuesto_solicitado": rep,
                        "prioridad": prioridad,
                        "observaciones_tecnico": ficha["observaciones_tecnico"],
                    }
                    for rep in repuestos_lista
                ],
                "errores": errores,
                "advertencias": advertencias,
            }
        )

    return {
        "resumen": {
            "total_filas": len(filas_resultado),
            "validas": total_listos + total_incidencia,
            "con_error": total_errores,
            "pasan_a_listo": total_listos,
            "pasan_a_incidencia": total_incidencia,
            "total_componentes_a_descontar": total_componentes,
            "total_requisiciones_a_crear": total_requisiciones,
        },
        "filas": filas_resultado,
    }


@enrutador.get("/api/preparacion/carga-masiva/plantilla")
def descargar_plantilla_preparacion_28(
    formato: str = Query(default="xlsx"),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_PREPARACION_MASIVA)),
) -> StreamingResponse:
    """Descarga la plantilla oficial de 28 columnas (.xlsx o .csv) para Revisión y Preparación de Equipos."""
    fila_ejemplo_ok = [
        obtener_fecha_hoy().isoformat(),
        "Técnico Taller",
        "Dell",
        "Latitude 5420",
        "SN-EJEMPLO-001",
        "Windows 11 Pro",
        "OEM Digital",
        "Intel Core i5-1145G7",
        "Intel Iris Xe",
        "16GB DDR4 (2 Módulo(s))",
        "NVMe 256GB SSD",
        "89% (Excelente)",
        "AA:BB:CC:11:22:33",
        "", "", "SSD-256GB", "Almacén Guaparo Norte", "", "", "", "", "", "", "", "",
        "", "", "Equipo probado y listo para tienda",
    ]
    fila_ejemplo_inc = [
        obtener_fecha_hoy().isoformat(),
        "Técnico Taller",
        "Dell",
        "Latitude 3190",
        "SN-EJEMPLO-002",
        "Windows 11 Pro",
        "OEM Digital",
        "Intel Pentium N5030",
        "Intel UHD 605",
        "8GB DDR4",
        "128GB SSD",
        "32% (Dañada)",
        "AA:BB:CC:44:55:66",
        "", "", "", "", "", "", "", "", "", "", "", "",
        "Batería Dell 3190, Teclado US", "ALTA", "Batería inflada y 3 teclas sin respuesta",
    ]

    if formato.strip().lower() == "csv":
        out = io.StringIO()
        writer = csv.writer(out, delimiter=";")
        writer.writerow(COLUMNAS_PREPARACION_28)
        writer.writerow(fila_ejemplo_ok)
        writer.writerow(fila_ejemplo_inc)
        buf = io.BytesIO(out.getvalue().encode("utf-8-sig"))
        return StreamingResponse(
            buf,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="plantilla_preparacion_28_columnas.csv"'},
        )

    wb = Workbook()
    ws = wb.active
    ws.title = "Preparacion_Equipos"
    ws.append(COLUMNAS_PREPARACION_28)
    fill_h = PatternFill(start_color="003566", end_color="003566", fill_type="solid")
    font_h = Font(color="FFFFFF", bold=True, size=10)
    for idx in range(1, len(COLUMNAS_PREPARACION_28) + 1):
        c = ws.cell(row=1, column=idx)
        c.fill = fill_h
        c.font = font_h
        c.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[c.column_letter].width = 22
    ws.append(fila_ejemplo_ok)
    ws.append(fila_ejemplo_inc)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="plantilla_preparacion_28_columnas.xlsx"'},
    )


@enrutador.post("/api/preparacion/carga-masiva/preview")
async def preview_carga_masiva_preparacion(
    archivo: UploadFile = File(...),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_PREPARACION_MASIVA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Lee y valida el CSV/XLSX de 28 columnas, limpia mojibake/USB y muestra qué cambiará antes de guardar."""
    contenido = await archivo.read()
    nombre = archivo.filename or "preparacion.csv"
    filas_crudas = _leer_archivo_preparacion(contenido, nombre)
    if not filas_crudas:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El archivo no contiene filas válidas para procesar.",
        )
    resultado = _analizar_lote_preparacion(bd, filas_crudas)
    resultado["nombre_archivo"] = nombre
    return resultado


@enrutador.post("/api/preparacion/carga-masiva/confirmar", status_code=status.HTTP_201_CREATED)
async def confirmar_carga_masiva_preparacion(
    archivo: UploadFile = File(...),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_PREPARACION_MASIVA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Ejecuta en una sola transacción atómica:
      1. Actualiza ficha técnica por Serial.
      2. Descuenta componentes agregados del almacén, suma costo al equipo y genera asiento contable cuadrado.
      3. Crea requisiciones casadas por Serial si hay Repuesto_Faltante -> equipo pasa a POR_INCIDENCIA.
      4. Si no hay Repuesto_Faltante -> equipo pasa a LISTO.
    """
    contenido = await archivo.read()
    nombre = archivo.filename or "preparacion.csv"
    filas_crudas = _leer_archivo_preparacion(contenido, nombre)
    if not filas_crudas:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El archivo no contiene filas válidas para confirmar.",
        )

    analisis = _analizar_lote_preparacion(bd, filas_crudas)
    if analisis["resumen"]["con_error"] > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"El archivo tiene {analisis['resumen']['con_error']} fila(s) con error. "
                "Corrige los errores antes de confirmar la carga masiva."
            ),
        )

    hoy = obtener_fecha_hoy()
    ahora = _ahora_caracas()
    equipos_actualizados = 0
    requisiciones_creadas: list[dict[str, Any]] = []
    componentes_descontados = 0
    correlativo_req = 0

    try:
        for fila in analisis["filas"]:
            eq = bd.query(Equipo).filter(Equipo.id == fila["equipo_id"]).first()
            if eq is None:
                raise HTTPException(status_code=404, detail=f"Equipo '{fila['serial']}' no encontrado.")

            ficha = fila["ficha_tecnica"]
            estado_anterior = eq.estado
            estado_destino = fila["estado_destino"]

            if fila["marca_modelo"]:
                eq.modelo = fila["marca_modelo"][:160]
            eq.windows_os = ficha["windows_os"][:120]
            eq.licencia_bios = ficha["licencia_bios"][:120]
            eq.gpu_video = ficha["gpu_video"][:180]
            eq.ram_detectada = ficha["ram_detectada"][:180]
            eq.disco_detectado = ficha["disco_detectado"][:220]
            eq.bateria_salud_real = ficha["bateria_salud_real"][:120]
            eq.mac_address = ficha["mac_address"][:80]
            eq.observaciones_tecnico = ficha["observaciones_tecnico"]

            specs_partes = [
                f"CPU: {ficha['procesador']}" if ficha["procesador"] else "",
                f"RAM: {ficha['ram_detectada']}" if ficha["ram_detectada"] else "",
                f"Disco: {ficha['disco_detectado']}" if ficha["disco_detectado"] else "",
                f"GPU: {ficha['gpu_video']}" if ficha["gpu_video"] else "",
                f"Bat: {ficha['bateria_salud_real']}" if ficha["bateria_salud_real"] else "",
            ]
            specs_resumen = " | ".join(p for p in specs_partes if p)
            if specs_resumen:
                eq.especificaciones = specs_resumen

            # 2. Componentes instalados: descontar stock + sumar costo + asiento contable cuadrado
            costo_comp_lote = Decimal("0")
            for comp in fila["componentes_a_descontar"]:
                costo_unit = Decimal(str(comp["costo_unitario_usd"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                costo_linea = Decimal(str(comp["costo_total_usd"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                costo_comp_lote += costo_linea

                bd.add(
                    EquipoComponenteInstalado(
                        equipo_id=eq.id,
                        articulo_id=comp["articulo_id"],
                        sku=comp["sku"],
                        descripcion=comp["descripcion"],
                        cantidad=comp["cantidad"],
                        costo_unitario_usd=costo_unit,
                        costo_total_usd=costo_linea,
                        instalado_por_id=usuario_actual.id,
                    )
                )
                bd.add(
                    MovimientoInventario(
                        tipo=TipoMovimientoInventario.TALLER.value,
                        articulo_id=comp["articulo_id"],
                        equipo_id=None,
                        sucursal_id=comp["almacen_id"],
                        cantidad=-comp["cantidad"],
                        costo_unitario_usd=costo_unit,
                        documento_ref=f"PREP-MASIVA-{eq.serial}",
                        motivo=f"Preparación masiva {eq.serial} ({comp['categoria_par']})",
                        usuario_id=usuario_actual.id,
                    )
                )
                if costo_linea > 0:
                    cuenta_eq = "1.1.03" if estado_destino == EstadoEquipo.LISTO.value else "1.1.04"
                    crear_asiento_contable(
                        bd=bd,
                        usuario=usuario_actual,
                        fecha_op=hoy,
                        descripcion=f"Costeo preparación masiva {eq.serial}: {comp['sku']} x{comp['cantidad']}",
                        origen_tipo="PREPARACION",
                        origen_id=eq.id,
                        lineas=[
                            {"cuenta_codigo": cuenta_eq, "debe_usd": costo_linea, "haber_usd": Decimal("0")},
                            {"cuenta_codigo": "1.1.05", "debe_usd": Decimal("0"), "haber_usd": costo_linea},
                        ],
                    )
                componentes_descontados += 1

            if costo_comp_lote > 0:
                eq.costo_taller_usd = (Decimal(eq.costo_taller_usd or 0) + costo_comp_lote).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                eq.costo_componentes_usd = (Decimal(eq.costo_componentes_usd or 0) + costo_comp_lote).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                base_costo = (
                    Decimal(eq.primer_costo_usd or 0)
                    if Decimal(eq.primer_costo_usd or 0) > 0
                    else (Decimal(eq.costo_compra_usd or 0) + Decimal(eq.costo_flete_usd or 0))
                )
                eq.costo_final_usd = (
                    base_costo
                    + Decimal(eq.costo_componentes_usd or 0)
                    + Decimal(eq.comision_preparacion_usd or 0)
                ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

            # 3. Requisiciones de repuestos faltantes (si existen) -> POR_INCIDENCIA; sino -> LISTO
            eq.estado = estado_destino
            for req_in in fila["requisiciones_a_crear"]:
                codigo_req = _generar_codigo_requisicion(bd, correlativo_req)
                correlativo_req += 1
                nueva_req = RequisicionRepuesto(
                    codigo=codigo_req,
                    equipo_id=eq.id,
                    serial_equipo=eq.serial,
                    marca_modelo=fila["marca_modelo"] or eq.modelo,
                    repuesto_solicitado=req_in["repuesto_solicitado"],
                    prioridad=req_in["prioridad"],
                    observaciones_tecnico=req_in["observaciones_tecnico"],
                    tecnico_nombre=fila["tecnico"] or usuario_actual.nombre,
                    sucursal_id=eq.ubicacion_id,
                    estado=EstadoRequisicionRepuesto.PENDIENTE.value,
                    fecha_solicitud=ahora,
                    fecha_actualizacion=ahora,
                )
                bd.add(nueva_req)
                requisiciones_creadas.append(
                    {
                        "codigo": codigo_req,
                        "serial_equipo": eq.serial,
                        "repuesto_solicitado": req_in["repuesto_solicitado"],
                        "prioridad": req_in["prioridad"],
                    }
                )

            obs_hist = (
                f"Carga masiva ({nombre}) · Técnico: {fila['tecnico'] or usuario_actual.nombre}"
                + (f" · {ficha['observaciones_tecnico']}" if ficha["observaciones_tecnico"] else "")
            )
            bd.add(
                HistorialEstadoEquipo(
                    equipo_id=eq.id,
                    estado_anterior=estado_anterior,
                    estado_nuevo=estado_destino,
                    nota_tecnica=obs_hist[:300],
                    usuario_id=usuario_actual.id,
                )
            )
            equipos_actualizados += 1

        bd.commit()
    except HTTPException:
        bd.rollback()
        raise
    except Exception as exc:
        bd.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error al confirmar carga masiva de preparación: {exc}",
        ) from exc

    return {
        "mensaje": "Carga masiva de preparación confirmada correctamente.",
        "equipos_actualizados": equipos_actualizados,
        "pasan_a_listo": analisis["resumen"]["pasan_a_listo"],
        "pasan_a_incidencia": analisis["resumen"]["pasan_a_incidencia"],
        "componentes_descontados": componentes_descontados,
        "requisiciones_creadas": requisiciones_creadas,
    }


def _serializar_requisicion(r: RequisicionRepuesto) -> dict[str, Any]:
    return {
        "id": r.id,
        "codigo": r.codigo,
        "equipo_id": r.equipo_id,
        "serial_equipo": r.serial_equipo,
        "marca_modelo": r.marca_modelo,
        "repuesto_solicitado": r.repuesto_solicitado,
        "prioridad": r.prioridad,
        "observaciones_tecnico": r.observaciones_tecnico,
        "tecnico_nombre": r.tecnico_nombre,
        "sucursal_id": r.sucursal_id,
        "sucursal_nombre": r.sucursal.nombre if r.sucursal else "",
        "estado": r.estado,
        "fecha_solicitud": r.fecha_solicitud.isoformat() if r.fecha_solicitud else None,
        "fecha_actualizacion": r.fecha_actualizacion.isoformat() if r.fecha_actualizacion else None,
        "compra_id": r.compra_id,
    }


@enrutador.get("/api/compras/requisiciones-repuestos")
def listar_requisiciones_repuestos(
    estado: str | None = Query(default=None),
    prioridad: str | None = Query(default=None),
    serial_equipo: str | None = Query(default=None),
    q: str | None = Query(default=None),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Lista requisiciones casadas por Serial y devuelve además el resumen agrupado por repuesto para compras."""
    consulta = bd.query(RequisicionRepuesto).options(joinedload(RequisicionRepuesto.sucursal))
    if estado and estado.strip():
        consulta = consulta.filter(RequisicionRepuesto.estado == estado.strip().upper())
    if prioridad and prioridad.strip():
        consulta = consulta.filter(RequisicionRepuesto.prioridad == prioridad.strip().upper())
    if serial_equipo and serial_equipo.strip():
        consulta = consulta.filter(RequisicionRepuesto.serial_equipo.ilike(f"%{serial_equipo.strip()}%"))
    if q and q.strip():
        pat = f"%{q.strip()}%"
        consulta = consulta.filter(
            or_(
                RequisicionRepuesto.codigo.ilike(pat),
                RequisicionRepuesto.serial_equipo.ilike(pat),
                RequisicionRepuesto.marca_modelo.ilike(pat),
                RequisicionRepuesto.repuesto_solicitado.ilike(pat),
                RequisicionRepuesto.observaciones_tecnico.ilike(pat),
                RequisicionRepuesto.tecnico_nombre.ilike(pat),
            )
        )

    filas = consulta.order_by(RequisicionRepuesto.id.desc()).all()
    items = [_serializar_requisicion(r) for r in filas]

    # Resumen agrupado por repuesto (solo activas: PENDIENTE / EN_COMPRA por defecto o según filtro aplicado)
    grupos: dict[str, dict[str, Any]] = {}
    for r in filas:
        if r.estado in {EstadoRequisicionRepuesto.CANCELADO.value, EstadoRequisicionRepuesto.INSTALADO.value}:
            continue
        clave = r.repuesto_solicitado.strip().lower()
        if clave not in grupos:
            grupos[clave] = {
                "repuesto": r.repuesto_solicitado.strip(),
                "cantidad": 0,
                "prioridad_maxima": r.prioridad,
                "seriales": [],
                "estados": defaultdict(int),
            }
        g = grupos[clave]
        g["cantidad"] += 1
        if ORDEN_PRIORIDAD.get(r.prioridad, 2) < ORDEN_PRIORIDAD.get(g["prioridad_maxima"], 2):
            g["prioridad_maxima"] = r.prioridad
        if r.serial_equipo not in g["seriales"]:
            g["seriales"].append(r.serial_equipo)
        g["estados"][r.estado] += 1

    agrupado = sorted(
        [
            {
                "repuesto": g["repuesto"],
                "cantidad": g["cantidad"],
                "prioridad_maxima": g["prioridad_maxima"],
                "seriales": g["seriales"],
                "estados": dict(g["estados"]),
            }
            for g in grupos.values()
        ],
        key=lambda x: (ORDEN_PRIORIDAD.get(x["prioridad_maxima"], 2), -x["cantidad"], x["repuesto"]),
    )

    conteos: dict[str, int] = defaultdict(int)
    for r in filas:
        conteos[r.estado] += 1

    return {
        "resumen": {
            "total": len(filas),
            "pendientes": conteos[EstadoRequisicionRepuesto.PENDIENTE.value],
            "en_compra": conteos[EstadoRequisicionRepuesto.EN_COMPRA.value],
            "recibidos": conteos[EstadoRequisicionRepuesto.RECIBIDO.value],
            "instalados": conteos[EstadoRequisicionRepuesto.INSTALADO.value],
            "cancelados": conteos[EstadoRequisicionRepuesto.CANCELADO.value],
        },
        "agrupado_por_repuesto": agrupado,
        "items": items,
    }


class ActualizarEstadoRequisicionEntrada(BaseModel):
    estado: EstadoRequisicionRepuesto
    compra_id: int | None = None
    observaciones: str | None = Field(default=None, max_length=500)


@enrutador.patch("/api/compras/requisiciones-repuestos/{req_id}/estado")
def actualizar_estado_requisicion(
    req_id: int,
    datos: ActualizarEstadoRequisicionEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_GESTION_REQUISICIONES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Permite a ADMIN / Compras avanzar una requisición (EN_COMPRA -> RECIBIDO -> INSTALADO)."""
    req = (
        bd.query(RequisicionRepuesto)
        .options(joinedload(RequisicionRepuesto.sucursal))
        .filter(RequisicionRepuesto.id == req_id)
        .first()
    )
    if req is None:
        raise HTTPException(status_code=404, detail="Requisición de repuesto no encontrada.")

    req.estado = datos.estado.value
    req.fecha_actualizacion = _ahora_caracas()
    if datos.compra_id is not None:
        req.compra_id = datos.compra_id
    if datos.observaciones is not None and datos.observaciones.strip():
        extra = datos.observaciones.strip()
        req.observaciones_tecnico = (
            f"{req.observaciones_tecnico} | {extra}" if req.observaciones_tecnico else extra
        )

    bd.commit()
    bd.refresh(req)
    return _serializar_requisicion(req)


@enrutador.get("/api/compras/requisiciones-repuestos/excel")
def exportar_requisiciones_excel(
    estado: str | None = Query(default=None),
    prioridad: str | None = Query(default=None),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    """Exporta la lista de requisiciones agrupada para compras y el detalle por serial en .xlsx."""
    data = listar_requisiciones_repuestos(
        estado=estado,
        prioridad=prioridad,
        serial_equipo=None,
        q=None,
        _usuario=_usuario,
        bd=bd,
    )
    wb = Workbook()
    ws_agr = wb.active
    ws_agr.title = "Agrupado_Compras"
    fill_h = PatternFill(start_color="003566", end_color="003566", fill_type="solid")
    font_h = Font(color="FFFFFF", bold=True)

    ws_agr.append(["Repuesto Solicitado", "Cantidad", "Prioridad Máx.", "Seriales Asociados"])
    for c in ws_agr[1]:
        c.fill = fill_h
        c.font = font_h
    for g in data["agrupado_por_repuesto"]:
        ws_agr.append([g["repuesto"], g["cantidad"], g["prioridad_maxima"], ", ".join(g["seriales"])])

    ws_det = wb.create_sheet("Detalle_por_Serial")
    ws_det.append(["Código", "Serial", "Marca / Modelo", "Repuesto", "Prioridad", "Estado", "Técnico", "Observaciones"])
    for c in ws_det[1]:
        c.fill = fill_h
        c.font = font_h
    for it in data["items"]:
        ws_det.append(
            [
                it["codigo"],
                it["serial_equipo"],
                it["marca_modelo"],
                it["repuesto_solicitado"],
                it["prioridad"],
                it["estado"],
                it["tecnico_nombre"],
                it["observaciones_tecnico"],
            ]
        )

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="requisiciones_repuestos_alfa.xlsx"'},
    )
