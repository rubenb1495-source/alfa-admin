from __future__ import annotations

import io
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.core.brand import MARCA_ALFA, RUTA_LOGO_ALFA
from app.modelos import CatalogoArticulo, RolUsuario, Usuario
from app.modelos_finanzas import EstadoVenta, Venta, VentaDetalle
from app.modelos_logistica import (
    AuditoriaInventario,
    AuditoriaInventarioDetalle,
    Equipo,
    EstadoEquipo,
    MovimientoInventario,
    TipoMovimientoInventario,
)
from app.rutas.administracion import registrar_auditoria
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import ROLES_ADMINISTRATIVOS, puede_ver_costos, requerir_roles
from app.utils.permisos import usuario_tiene_permiso


enrutador = APIRouter(
    prefix="/api/logistica/auditoria-inventario",
    tags=["Auditoría Semanal e Inteligencia de Inventario"],
)

ZONA_CARACAS = ZoneInfo("America/Caracas")

ROLES_AUDITORIA_CONTEO: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECTOR.value,
    RolUsuario.LOGISTICA.value,
    RolUsuario.ENCARGADO_TIENDA.value,
    RolUsuario.LIDER.value,
    RolUsuario.LIDER_VENTAS.value,
)

ESTADOS_EQUIPO_NO_EN_STOCK = {
    EstadoEquipo.VENDIDO.value,
    EstadoEquipo.CEMENTERIO.value,
}


def _r2(val: Decimal | float | int | None) -> float:
    if val is None:
        return 0.0
    return float(Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _puede_ver_costos_usuario(u: Usuario) -> bool:
    return puede_ver_costos(u.rol) or usuario_tiene_permiso(u, "ver_costos_margenes", modo="ver")


def _es_admin_o_logistica(u: Usuario) -> bool:
    return u.rol in (
        RolUsuario.DIRECCION.value,
        RolUsuario.ADMINISTRACION.value,
        RolUsuario.DIRECTOR.value,
        RolUsuario.LOGISTICA.value,
    )


def _generar_codigo_auditoria(bd: Session, fecha_corte: date) -> str:
    iso = fecha_corte.isocalendar()
    prefijo = f"AUD-INV-{iso.year}-S{iso.week:02d}"
    existentes = (
        bd.query(AuditoriaInventario.codigo)
        .filter(AuditoriaInventario.codigo.like(f"{prefijo}%"))
        .all()
    )
    seq = len(existentes) + 1
    candidato = f"{prefijo}-{seq:02d}"
    usados = {r[0] for r in existentes}
    while candidato in usados:
        seq += 1
        candidato = f"{prefijo}-{seq:02d}"
    return candidato


def _calcular_flujo_semanal(
    bd: Session,
    desde: date,
    hasta: date,
    sucursal_id: int | None,
    incluir_costos: bool,
) -> dict[str, Any]:
    inicio_dt = datetime(desde.year, desde.month, desde.day, 0, 0, 0, tzinfo=ZONA_CARACAS)
    fin_dt = datetime(hasta.year, hasta.month, hasta.day, 23, 59, 59, tzinfo=ZONA_CARACAS)

    q = (
        bd.query(MovimientoInventario)
        .options(
            joinedload(MovimientoInventario.articulo),
            joinedload(MovimientoInventario.equipo),
            joinedload(MovimientoInventario.sucursal),
            joinedload(MovimientoInventario.usuario),
        )
        .filter(
            MovimientoInventario.fecha >= inicio_dt,
            MovimientoInventario.fecha <= fin_dt,
        )
    )
    if sucursal_id is not None:
        q = q.filter(MovimientoInventario.sucursal_id == sucursal_id)

    movs = q.order_by(MovimientoInventario.fecha.desc(), MovimientoInventario.id.desc()).all()

    total_entradas = 0
    total_salidas = 0
    costo_entradas = Decimal("0.00")
    costo_salidas = Decimal("0.00")
    por_tipo: dict[str, dict[str, Any]] = {}
    items: list[dict[str, Any]] = []

    for m in movs:
        cant = int(m.cantidad or 0)
        costo_u = Decimal(str(m.costo_unitario_usd or 0))
        if cant >= 0:
            total_entradas += cant
            costo_entradas += costo_u * cant
        else:
            total_salidas += abs(cant)
            costo_salidas += costo_u * abs(cant)

        bucket = por_tipo.setdefault(
            m.tipo,
            {"tipo": m.tipo, "movimientos": 0, "unidades_entrada": 0, "unidades_salida": 0},
        )
        bucket["movimientos"] += 1
        if cant >= 0:
            bucket["unidades_entrada"] += cant
        else:
            bucket["unidades_salida"] += abs(cant)

        fila: dict[str, Any] = {
            "id": m.id,
            "fecha": m.fecha.astimezone(ZONA_CARACAS).strftime("%Y-%m-%d %H:%M") if m.fecha and m.fecha.tzinfo else str(m.fecha or ""),
            "tipo": m.tipo,
            "direccion": "ENTRADA" if cant >= 0 else "SALIDA",
            "sucursal": m.sucursal.nombre if m.sucursal else "",
            "serial": m.equipo.serial if m.equipo else "",
            "sku": m.articulo.sku if m.articulo else "",
            "descripcion": (
                m.equipo.modelo
                if m.equipo and m.equipo.modelo
                else (m.articulo.descripcion if m.articulo else "")
            ),
            "cantidad": cant,
            "documento_ref": m.documento_ref or "",
            "motivo": m.motivo or "",
            "usuario": m.usuario.nombre if m.usuario else "",
        }
        if incluir_costos:
            fila["costo_unitario_usd"] = _r2(costo_u)
            fila["costo_total_usd"] = _r2(costo_u * abs(cant))
        items.append(fila)

    res: dict[str, Any] = {
        "desde": desde.isoformat(),
        "hasta": hasta.isoformat(),
        "sucursal_id": sucursal_id,
        "total_movimientos": len(movs),
        "total_entradas_uds": total_entradas,
        "total_salidas_uds": total_salidas,
        "variacion_neta_uds": total_entradas - total_salidas,
        "resumen_por_tipo": sorted(por_tipo.values(), key=lambda x: x["tipo"]),
        "movimientos": items[:250],
    }
    if incluir_costos:
        res["costo_entradas_usd"] = _r2(costo_entradas)
        res["costo_salidas_usd"] = _r2(costo_salidas)
    return res


def _clasificar_antiguedad(dias: int) -> tuple[str, str, str]:
    if dias <= 30:
        return ("0_30", "0 - 30 días (Sano)", "Mantener precio regular/promo y exhibición normal.")
    if dias <= 60:
        return ("31_60", "31 - 60 días (Atención)", "Impulsar en estados/Ads, destacar en lista o incluir accesorio de obsequio.")
    if dias <= 90:
        return ("61_90", "61 - 90 días (Lento)", "Aplicar descuento dirigido, armar combo o incentivo extra al asesor.")
    return ("MAS_90", "+90 días (Inmovilizado)", "Capital congelado: liquidación, remate o traslado a sede con mayor salida.")


def _calcular_antiguedad_inventario(
    bd: Session,
    sucursal_id: int | None,
    incluir_costos: bool,
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    q = (
        bd.query(Equipo)
        .options(
            joinedload(Equipo.ubicacion),
            joinedload(Equipo.articulo).joinedload(CatalogoArticulo.precios),
        )
        .filter(~Equipo.estado.in_(list(ESTADOS_EQUIPO_NO_EN_STOCK)))
    )
    if sucursal_id is not None:
        q = q.filter(Equipo.ubicacion_id == sucursal_id)

    equipos = q.all()

    tramos: dict[str, dict[str, Any]] = {
        "0_30": {"codigo": "0_30", "etiqueta": "0 - 30 días (Sano)", "cantidad": 0, "costo_total_usd": Decimal("0"), "venta_total_usd": Decimal("0")},
        "31_60": {"codigo": "31_60", "etiqueta": "31 - 60 días (Atención)", "cantidad": 0, "costo_total_usd": Decimal("0"), "venta_total_usd": Decimal("0")},
        "61_90": {"codigo": "61_90", "etiqueta": "61 - 90 días (Lento)", "cantidad": 0, "costo_total_usd": Decimal("0"), "venta_total_usd": Decimal("0")},
        "MAS_90": {"codigo": "MAS_90", "etiqueta": "+90 días (Inmovilizado)", "cantidad": 0, "costo_total_usd": Decimal("0"), "venta_total_usd": Decimal("0")},
    }

    filas: list[dict[str, Any]] = []
    total_costo = Decimal("0")
    total_venta = Decimal("0")

    for eq in equipos:
        fecha_base = eq.fecha_recepcion or (
            eq.creado_en.astimezone(ZONA_CARACAS).date()
            if eq.creado_en and eq.creado_en.tzinfo
            else (eq.creado_en.date() if eq.creado_en else hoy)
        )
        dias = max(0, (hoy - fecha_base).days)
        cod, etiq, estrategia = _clasificar_antiguedad(dias)

        costo = Decimal(str(eq.costo_final_usd or 0))
        if costo <= 0:
            costo = (
                Decimal(str(eq.costo_compra_usd or 0))
                + Decimal(str(eq.costo_flete_usd or 0))
                + Decimal(str(eq.costo_taller_usd or 0))
            )
        precio = Decimal(str(eq.precio_promo_usd or 0))
        if precio <= 0 and eq.articulo and eq.articulo.precios:
            precio = Decimal(str(eq.articulo.precios[0].precio_promo_usd or 0))

        tramos[cod]["cantidad"] += 1
        tramos[cod]["costo_total_usd"] += costo
        tramos[cod]["venta_total_usd"] += precio
        total_costo += costo
        total_venta += precio

        fila: dict[str, Any] = {
            "equipo_id": eq.id,
            "serial": eq.serial,
            "modelo": eq.modelo or (eq.articulo.descripcion if eq.articulo else ""),
            "configuracion": eq.configuracion or "",
            "categoria": eq.categoria or "",
            "sucursal": eq.ubicacion.nombre if eq.ubicacion else "",
            "estado": eq.estado,
            "fecha_ingreso": fecha_base.isoformat(),
            "dias_en_inventario": dias,
            "tramo": cod,
            "tramo_etiqueta": etiq,
            "estrategia_sugerida": estrategia,
            "precio_venta_usd": _r2(precio),
        }
        if incluir_costos:
            fila["costo_usd"] = _r2(costo)
            fila["margen_potencial_usd"] = _r2(precio - costo)
        filas.append(fila)

    filas.sort(key=lambda x: (-x["dias_en_inventario"], x["serial"]))

    resumen_tramos = []
    for k in ("0_30", "31_60", "61_90", "MAS_90"):
        t = tramos[k]
        item_t: dict[str, Any] = {
            "codigo": t["codigo"],
            "etiqueta": t["etiqueta"],
            "cantidad": t["cantidad"],
            "porcentaje_uds": round((t["cantidad"] / len(equipos) * 100.0), 1) if equipos else 0.0,
            "venta_total_usd": _r2(t["venta_total_usd"]),
        }
        if incluir_costos:
            item_t["costo_total_usd"] = _r2(t["costo_total_usd"])
        resumen_tramos.append(item_t)

    salida: dict[str, Any] = {
        "fecha_corte": hoy.isoformat(),
        "sucursal_id": sucursal_id,
        "total_equipos": len(equipos),
        "total_venta_usd": _r2(total_venta),
        "equipos_mas_60_dias": tramos["61_90"]["cantidad"] + tramos["MAS_90"]["cantidad"],
        "equipos_mas_90_dias": tramos["MAS_90"]["cantidad"],
        "tramos": resumen_tramos,
        "equipos": filas,
    }
    if incluir_costos:
        salida["total_costo_usd"] = _r2(total_costo)
        salida["capital_inmovilizado_60_mas_usd"] = _r2(
            tramos["61_90"]["costo_total_usd"] + tramos["MAS_90"]["costo_total_usd"]
        )
        salida["capital_inmovilizado_90_mas_usd"] = _r2(tramos["MAS_90"]["costo_total_usd"])
    return salida


def _calcular_pareto_80_20(
    bd: Session,
    desde: date,
    hasta: date,
    sucursal_id: int | None,
) -> dict[str, Any]:
    q_det = (
        bd.query(VentaDetalle, Venta)
        .join(Venta, VentaDetalle.venta_id == Venta.id)
        .options(joinedload(VentaDetalle.articulo))
        .filter(
            Venta.estado != EstadoVenta.ANULADA.value,
            Venta.fecha >= desde,
            Venta.fecha <= hasta,
        )
    )
    if sucursal_id is not None:
        q_det = q_det.filter(Venta.sucursal_id == sucursal_id)

    agrupado: dict[str, dict[str, Any]] = {}
    for det, _v in q_det.all():
        art = det.articulo
        clave = f"ART-{art.id}" if art else f"DESC-{(det.descripcion or 'Sin nombre').strip().upper()}"
        entry = agrupado.setdefault(
            clave,
            {
                "articulo_id": art.id if art else None,
                "sku": art.sku if art else "",
                "descripcion": art.descripcion if art else (det.descripcion or "Artículo"),
                "tipo": art.tipo if art else ("EQUIPO" if det.equipo_id else "COMPONENTE"),
                "categoria": art.categoria if art else "General",
                "stock_minimo": int(art.stock_minimo or 2) if art else 2,
                "unidades_vendidas": 0,
                "ingresos_usd": Decimal("0.00"),
                "ventas_count": 0,
            },
        )
        cant = int(det.cantidad or 1)
        ingreso = Decimal(str(det.precio_promo_usd or 0)) * cant
        entry["unidades_vendidas"] += cant
        entry["ingresos_usd"] += ingreso
        entry["ventas_count"] += 1

    # Stock actual por articulo_id (equipos + componentes)
    stock_equipos_map: dict[int, int] = defaultdict(int)
    q_eq = bd.query(Equipo.articulo_id, func.count(Equipo.id)).filter(
        Equipo.articulo_id.isnot(None),
        ~Equipo.estado.in_(list(ESTADOS_EQUIPO_NO_EN_STOCK)),
    )
    if sucursal_id is not None:
        q_eq = q_eq.filter(Equipo.ubicacion_id == sucursal_id)
    for art_id, cnt in q_eq.group_by(Equipo.articulo_id).all():
        if art_id is not None:
            stock_equipos_map[int(art_id)] += int(cnt or 0)

    stock_comp_map: dict[int, int] = defaultdict(int)
    q_comp = bd.query(
        MovimientoInventario.articulo_id,
        func.coalesce(func.sum(MovimientoInventario.cantidad), 0),
    ).filter(
        MovimientoInventario.equipo_id.is_(None),
        MovimientoInventario.articulo_id.isnot(None),
    )
    if sucursal_id is not None:
        q_comp = q_comp.filter(MovimientoInventario.sucursal_id == sucursal_id)
    for art_id, stk in q_comp.group_by(MovimientoInventario.articulo_id).all():
        if art_id is not None:
            stock_comp_map[int(art_id)] += max(0, int(stk or 0))

    dias_rango = max(1, (hasta - desde).days + 1)
    semanas_rango = Decimal(str(dias_rango)) / Decimal("7")

    ordenados = sorted(
        agrupado.values(),
        key=lambda x: (x["ingresos_usd"], x["unidades_vendidas"]),
        reverse=True,
    )
    total_ingresos = sum((x["ingresos_usd"] for x in ordenados), Decimal("0.00"))
    total_unidades = sum((x["unidades_vendidas"] for x in ordenados), 0)

    acumulado = Decimal("0.00")
    ranking: list[dict[str, Any]] = []
    conteo_abc = {"A": 0, "B": 0, "C": 0}
    ingresos_abc = {"A": Decimal("0"), "B": Decimal("0"), "C": Decimal("0")}
    alertas_reposicion: list[dict[str, Any]] = []

    for idx, item in enumerate(ordenados, start=1):
        pct_prev = float((acumulado / total_ingresos) * 100) if total_ingresos > 0 else 0.0
        acumulado += item["ingresos_usd"]
        pct_ind = float((item["ingresos_usd"] / total_ingresos) * 100) if total_ingresos > 0 else 0.0
        pct_acum = float((acumulado / total_ingresos) * 100) if total_ingresos > 0 else 0.0

        # Regla Pareto 80/20: el ítem que cruza el 80% todavía pertenece a Clase A
        if idx == 1 or pct_prev < 80.0:
            clase = "A"
        elif pct_prev < 95.0:
            clase = "B"
        else:
            clase = "C"

        conteo_abc[clase] += 1
        ingresos_abc[clase] += item["ingresos_usd"]

        art_id = item["articulo_id"]
        stock_actual = (
            (stock_equipos_map.get(art_id, 0) + stock_comp_map.get(art_id, 0))
            if art_id is not None
            else 0
        )
        vel_semanal = float(Decimal(str(item["unidades_vendidas"])) / max(Decimal("0.14"), semanas_rango))
        reponer = clase == "A" and stock_actual <= max(item["stock_minimo"], int(vel_semanal))

        fila = {
            "posicion": idx,
            "articulo_id": art_id,
            "sku": item["sku"],
            "descripcion": item["descripcion"],
            "tipo": item["tipo"],
            "categoria": item["categoria"],
            "unidades_vendidas": item["unidades_vendidas"],
            "ingresos_usd": _r2(item["ingresos_usd"]),
            "participacion_pct": round(pct_ind, 2),
            "acumulado_pct": round(pct_acum, 2),
            "clase_abc": clase,
            "stock_actual": stock_actual,
            "velocidad_semanal_uds": round(vel_semanal, 2),
            "requiere_reposicion_prioritaria": reponer,
        }
        ranking.append(fila)
        if reponer:
            alertas_reposicion.append(fila)

    return {
        "desde": desde.isoformat(),
        "hasta": hasta.isoformat(),
        "sucursal_id": sucursal_id,
        "total_productos_vendidos": len(ranking),
        "total_unidades_vendidas": total_unidades,
        "total_ingresos_usd": _r2(total_ingresos),
        "resumen_abc": {
            "A": {
                "productos": conteo_abc["A"],
                "porcentaje_productos": round((conteo_abc["A"] / len(ranking) * 100.0), 1) if ranking else 0.0,
                "ingresos_usd": _r2(ingresos_abc["A"]),
                "porcentaje_ingresos": round(float(ingresos_abc["A"] / total_ingresos * 100), 1) if total_ingresos > 0 else 0.0,
            },
            "B": {
                "productos": conteo_abc["B"],
                "porcentaje_productos": round((conteo_abc["B"] / len(ranking) * 100.0), 1) if ranking else 0.0,
                "ingresos_usd": _r2(ingresos_abc["B"]),
                "porcentaje_ingresos": round(float(ingresos_abc["B"] / total_ingresos * 100), 1) if total_ingresos > 0 else 0.0,
            },
            "C": {
                "productos": conteo_abc["C"],
                "porcentaje_productos": round((conteo_abc["C"] / len(ranking) * 100.0), 1) if ranking else 0.0,
                "ingresos_usd": _r2(ingresos_abc["C"]),
                "porcentaje_ingresos": round(float(ingresos_abc["C"] / total_ingresos * 100), 1) if total_ingresos > 0 else 0.0,
            },
        },
        "alertas_reposicion_clase_a": alertas_reposicion,
        "ranking": ranking,
    }


def _serializar_auditoria(
    aud: AuditoriaInventario,
    *,
    incluir_costos: bool,
    ocultar_teorico_ciego: bool,
    incluir_detalles: bool = False,
) -> dict[str, Any]:
    detalles = aud.detalles or []
    total_items = len(detalles)
    verificados = sum(1 for d in detalles if d.cantidad_contada is not None)
    confirmados = sum(1 for d in detalles if d.estado_verificacion == "CONFIRMADO")
    faltantes = sum(1 for d in detalles if d.estado_verificacion == "FALTANTE")
    sobrantes = sum(1 for d in detalles if d.estado_verificacion in ("SOBRANTE", "UBICACION_ERRONEA"))
    pendientes = sum(1 for d in detalles if d.estado_verificacion == "PENDIENTE")

    teorico_uds = sum(int(d.cantidad_teorica or 0) for d in detalles)
    contado_uds = sum(int(d.cantidad_contada or 0) for d in detalles if d.cantidad_contada is not None)
    dif_uds = sum(int(d.diferencia or 0) for d in detalles if d.cantidad_contada is not None)

    costo_teorico = sum(Decimal(str(d.costo_unitario_usd or 0)) * int(d.cantidad_teorica or 0) for d in detalles)
    venta_teorica = sum(Decimal(str(d.precio_venta_usd or 0)) * int(d.cantidad_teorica or 0) for d in detalles)
    varianza_costo = sum(
        Decimal(str(d.costo_unitario_usd or 0)) * int(d.diferencia or 0)
        for d in detalles
        if d.cantidad_contada is not None
    )
    varianza_venta = sum(
        Decimal(str(d.precio_venta_usd or 0)) * int(d.diferencia or 0)
        for d in detalles
        if d.cantidad_contada is not None
    )

    salida: dict[str, Any] = {
        "id": aud.id,
        "codigo": aud.codigo,
        "sucursal_id": aud.sucursal_id,
        "sucursal": aud.sucursal.nombre if aud.sucursal else "Todas las sucursales",
        "fecha_inicio_periodo": aud.fecha_inicio_periodo.isoformat(),
        "fecha_corte": aud.fecha_corte.isoformat(),
        "conteo_ciego": bool(aud.conteo_ciego),
        "modo_ciego_activo": bool(ocultar_teorico_ciego),
        "estado": aud.estado,
        "observaciones": aud.observaciones or "",
        "creado_por": aud.creado_por.nombre if aud.creado_por else "",
        "cerrado_por": aud.cerrado_por.nombre if aud.cerrado_por else None,
        "creado_en": aud.creado_en.isoformat() if aud.creado_en else None,
        "cerrado_en": aud.cerrado_en.isoformat() if aud.cerrado_en else None,
        "resumen": {
            "total_items": total_items,
            "verificados": verificados,
            "pendientes": pendientes,
            "confirmados": confirmados if not ocultar_teorico_ciego else None,
            "faltantes": faltantes if not ocultar_teorico_ciego else None,
            "sobrantes": sobrantes if not ocultar_teorico_ciego else None,
            "teorico_uds": teorico_uds if not ocultar_teorico_ciego else None,
            "contado_uds": contado_uds,
            "diferencia_uds": dif_uds if not ocultar_teorico_ciego else None,
            "venta_teorica_usd": _r2(venta_teorica) if not ocultar_teorico_ciego else None,
            "varianza_venta_usd": _r2(varianza_venta) if not ocultar_teorico_ciego else None,
        },
    }
    if incluir_costos and not ocultar_teorico_ciego:
        salida["resumen"]["costo_teorico_usd"] = _r2(costo_teorico)
        salida["resumen"]["varianza_costo_usd"] = _r2(varianza_costo)

    if incluir_detalles:
        lista_det = []
        for d in sorted(detalles, key=lambda x: (x.tipo_item, x.sucursal_id or 0, x.descripcion, x.serial)):
            item: dict[str, Any] = {
                "id": d.id,
                "tipo_item": d.tipo_item,
                "sucursal_id": d.sucursal_id,
                "sucursal": d.sucursal.nombre if d.sucursal else "",
                "equipo_id": d.equipo_id,
                "articulo_id": d.articulo_id,
                "serial": d.serial,
                "sku": d.sku,
                "descripcion": d.descripcion,
                "categoria": d.categoria,
                "estado_equipo": d.estado_equipo,
                "cantidad_teorica": None if ocultar_teorico_ciego else int(d.cantidad_teorica or 0),
                "cantidad_contada": d.cantidad_contada,
                "diferencia": None if ocultar_teorico_ciego else int(d.diferencia or 0),
                "estado_verificacion": (
                    "CONTADO"
                    if ocultar_teorico_ciego and d.cantidad_contada is not None
                    else d.estado_verificacion
                ),
                "precio_venta_usd": _r2(d.precio_venta_usd),
                "observacion": d.observacion or "",
                "verificado_en": d.verificado_en.isoformat() if d.verificado_en else None,
            }
            if incluir_costos:
                item["costo_unitario_usd"] = _r2(d.costo_unitario_usd)
                if not ocultar_teorico_ciego:
                    item["costo_total_usd"] = _r2(Decimal(str(d.costo_unitario_usd or 0)) * int(d.cantidad_teorica or 0))
            lista_det.append(item)
        salida["detalles"] = lista_det

    return salida


# ---------------- Schemas de Entrada ----------------

class AuditoriaCrearEntrada(BaseModel):
    sucursal_id: int | None = None
    conteo_ciego: bool = True
    observaciones: str = Field(default="", max_length=500)


class EscanearSerialEntrada(BaseModel):
    serial: str = Field(min_length=2, max_length=100)
    observacion: str = Field(default="", max_length=300)


class ConteoItemEntrada(BaseModel):
    detalle_id: int
    cantidad_contada: int = Field(ge=0)
    observacion: str = Field(default="", max_length=300)


class ActualizarConteoEntrada(BaseModel):
    items: list[ConteoItemEntrada] = Field(min_length=1)


class CerrarAuditoriaEntrada(BaseModel):
    aplicar_ajustes: bool = False
    observaciones: str = Field(default="", max_length=500)


# ---------------- Endpoints de Análisis (Flujo, Antigüedad, Pareto) ----------------

@enrutador.get("/analisis/flujo-semanal")
def obtener_flujo_semanal(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_AUDITORIA_CONTEO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    f_hasta = hasta or hoy
    f_desde = desde or (f_hasta - timedelta(days=7))
    suc = sucursal_id if _es_admin_o_logistica(usuario_actual) else (usuario_actual.sucursal_id or sucursal_id)
    return _calcular_flujo_semanal(
        bd,
        desde=f_desde,
        hasta=f_hasta,
        sucursal_id=suc,
        incluir_costos=_puede_ver_costos_usuario(usuario_actual),
    )


@enrutador.get("/analisis/antiguedad")
def obtener_antiguedad_inventario(
    sucursal_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_AUDITORIA_CONTEO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    suc = sucursal_id if _es_admin_o_logistica(usuario_actual) else (usuario_actual.sucursal_id or sucursal_id)
    return _calcular_antiguedad_inventario(
        bd,
        sucursal_id=suc,
        incluir_costos=_puede_ver_costos_usuario(usuario_actual),
    )


@enrutador.get("/analisis/pareto")
def obtener_pareto_80_20(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_AUDITORIA_CONTEO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    f_hasta = hasta or hoy
    f_desde = desde or (f_hasta - timedelta(days=30))
    suc = sucursal_id if _es_admin_o_logistica(usuario_actual) else (usuario_actual.sucursal_id or sucursal_id)
    return _calcular_pareto_80_20(bd, desde=f_desde, hasta=f_hasta, sucursal_id=suc)


# ---------------- Endpoints CRUD y Conteo Semanal ----------------

@enrutador.get("")
def listar_auditorias_inventario(
    sucursal_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_AUDITORIA_CONTEO)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    q = (
        bd.query(AuditoriaInventario)
        .options(
            joinedload(AuditoriaInventario.sucursal),
            joinedload(AuditoriaInventario.creado_por),
            joinedload(AuditoriaInventario.cerrado_por),
            joinedload(AuditoriaInventario.detalles),
        )
        .order_by(AuditoriaInventario.id.desc())
    )
    if not _es_admin_o_logistica(usuario_actual) and usuario_actual.sucursal_id is not None:
        q = q.filter(AuditoriaInventario.sucursal_id == usuario_actual.sucursal_id)
    elif sucursal_id is not None:
        q = q.filter(AuditoriaInventario.sucursal_id == sucursal_id)

    incluir_costos = _puede_ver_costos_usuario(usuario_actual)
    es_sup = _es_admin_o_logistica(usuario_actual)
    return [
        _serializar_auditoria(
            a,
            incluir_costos=incluir_costos,
            ocultar_teorico_ciego=bool(a.conteo_ciego and a.estado == "ABIERTA" and not es_sup),
            incluir_detalles=False,
        )
        for a in q.limit(50).all()
    ]


@enrutador.post("", status_code=status.HTTP_201_CREATED)
def abrir_auditoria_semanal(
    datos: AuditoriaCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_AUDITORIA_CONTEO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    suc_id = (
        datos.sucursal_id
        if _es_admin_o_logistica(usuario_actual)
        else (usuario_actual.sucursal_id or datos.sucursal_id)
    )

    q_prev = bd.query(AuditoriaInventario).filter(AuditoriaInventario.estado == "CERRADA")
    if suc_id is None:
        q_prev = q_prev.filter(AuditoriaInventario.sucursal_id.is_(None))
    else:
        q_prev = q_prev.filter(AuditoriaInventario.sucursal_id == suc_id)
    ultima_cerrada = q_prev.order_by(AuditoriaInventario.fecha_corte.desc(), AuditoriaInventario.id.desc()).first()
    fecha_inicio = ultima_cerrada.fecha_corte if ultima_cerrada else (hoy - timedelta(days=7))

    codigo = _generar_codigo_auditoria(bd, hoy)
    aud = AuditoriaInventario(
        codigo=codigo,
        sucursal_id=suc_id,
        fecha_inicio_periodo=fecha_inicio,
        fecha_corte=hoy,
        conteo_ciego=bool(datos.conteo_ciego),
        estado="ABIERTA",
        observaciones=datos.observaciones.strip(),
        creado_por_id=usuario_actual.id,
    )
    bd.add(aud)
    bd.flush()

    # 1. Congelar equipos en stock (no vendidos ni cementerio)
    q_eq = (
        bd.query(Equipo)
        .options(joinedload(Equipo.articulo).joinedload(CatalogoArticulo.precios))
        .filter(~Equipo.estado.in_(list(ESTADOS_EQUIPO_NO_EN_STOCK)))
    )
    if suc_id is not None:
        q_eq = q_eq.filter(Equipo.ubicacion_id == suc_id)
    for eq in q_eq.all():
        costo = Decimal(str(eq.costo_final_usd or 0))
        if costo <= 0:
            costo = (
                Decimal(str(eq.costo_compra_usd or 0))
                + Decimal(str(eq.costo_flete_usd or 0))
                + Decimal(str(eq.costo_taller_usd or 0))
            )
        precio = Decimal(str(eq.precio_promo_usd or 0))
        if precio <= 0 and eq.articulo and eq.articulo.precios:
            precio = Decimal(str(eq.articulo.precios[0].precio_promo_usd or 0))
        bd.add(
            AuditoriaInventarioDetalle(
                auditoria_id=aud.id,
                tipo_item="EQUIPO",
                sucursal_id=eq.ubicacion_id,
                equipo_id=eq.id,
                articulo_id=eq.articulo_id,
                serial=eq.serial,
                sku=eq.articulo.sku if eq.articulo else "",
                descripcion=f"{eq.modelo} {eq.configuracion}".strip() or (eq.articulo.descripcion if eq.articulo else "Equipo"),
                categoria=eq.categoria or (eq.articulo.categoria if eq.articulo else "Laptop"),
                estado_equipo=eq.estado,
                cantidad_teorica=1,
                cantidad_contada=None,
                diferencia=0,
                estado_verificacion="PENDIENTE",
                costo_unitario_usd=costo,
                precio_venta_usd=precio,
            )
        )

    # 2. Congelar saldos de componentes y accesorios con stock > 0
    q_saldos = (
        bd.query(
            MovimientoInventario.articulo_id,
            MovimientoInventario.sucursal_id,
            func.coalesce(func.sum(MovimientoInventario.cantidad), 0).label("stock"),
        )
        .filter(
            MovimientoInventario.equipo_id.is_(None),
            MovimientoInventario.articulo_id.isnot(None),
        )
        .group_by(MovimientoInventario.articulo_id, MovimientoInventario.sucursal_id)
    )
    if suc_id is not None:
        q_saldos = q_saldos.filter(MovimientoInventario.sucursal_id == suc_id)

    articulos_map = {
        a.id: a
        for a in bd.query(CatalogoArticulo)
        .options(joinedload(CatalogoArticulo.precios))
        .all()
    }
    for art_id, s_id, stock in q_saldos.all():
        stk_int = int(stock or 0)
        if stk_int <= 0:
            continue
        art = articulos_map.get(art_id)
        if art is None:
            continue
        p_vig = art.precios[0] if art.precios else None
        costo_u = (
            Decimal(str(p_vig.costo_referencia_usd))
            if p_vig and p_vig.costo_referencia_usd is not None
            else Decimal("0.00")
        )
        precio_u = (
            Decimal(str(p_vig.precio_promo_usd))
            if p_vig and p_vig.precio_promo_usd is not None
            else Decimal("0.00")
        )
        bd.add(
            AuditoriaInventarioDetalle(
                auditoria_id=aud.id,
                tipo_item=(art.tipo or "COMPONENTE").upper(),
                sucursal_id=s_id,
                equipo_id=None,
                articulo_id=art.id,
                serial="",
                sku=art.sku,
                descripcion=art.descripcion,
                categoria=art.categoria or "General",
                estado_equipo="",
                cantidad_teorica=stk_int,
                cantidad_contada=None,
                diferencia=0,
                estado_verificacion="PENDIENTE",
                costo_unitario_usd=costo_u,
                precio_venta_usd=precio_u,
            )
        )

    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="INVENTARIO",
        accion="ABRIR_AUDITORIA_SEMANAL",
        entidad_id=codigo,
        datos_anteriores={},
        datos_nuevos={"sucursal_id": suc_id, "conteo_ciego": bool(datos.conteo_ciego)},
    )
    bd.commit()

    aud_full = (
        bd.query(AuditoriaInventario)
        .options(
            joinedload(AuditoriaInventario.sucursal),
            joinedload(AuditoriaInventario.creado_por),
            joinedload(AuditoriaInventario.cerrado_por),
            joinedload(AuditoriaInventario.detalles).joinedload(AuditoriaInventarioDetalle.sucursal),
        )
        .filter(AuditoriaInventario.id == aud.id)
        .first()
    )
    es_sup = _es_admin_o_logistica(usuario_actual)
    return _serializar_auditoria(
        aud_full or aud,
        incluir_costos=_puede_ver_costos_usuario(usuario_actual),
        ocultar_teorico_ciego=bool(aud.conteo_ciego and not es_sup),
        incluir_detalles=True,
    )


@enrutador.get("/{auditoria_id}")
def obtener_auditoria_detalle(
    auditoria_id: int,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_AUDITORIA_CONTEO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    aud = (
        bd.query(AuditoriaInventario)
        .options(
            joinedload(AuditoriaInventario.sucursal),
            joinedload(AuditoriaInventario.creado_por),
            joinedload(AuditoriaInventario.cerrado_por),
            joinedload(AuditoriaInventario.detalles).joinedload(AuditoriaInventarioDetalle.sucursal),
        )
        .filter(AuditoriaInventario.id == auditoria_id)
        .first()
    )
    if aud is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Auditoría de inventario no encontrada.")
    es_sup = _es_admin_o_logistica(usuario_actual)
    return _serializar_auditoria(
        aud,
        incluir_costos=_puede_ver_costos_usuario(usuario_actual),
        ocultar_teorico_ciego=bool(aud.conteo_ciego and aud.estado == "ABIERTA" and not es_sup),
        incluir_detalles=True,
    )


@enrutador.post("/{auditoria_id}/escanear-serial")
def escanear_serial_auditoria(
    auditoria_id: int,
    datos: EscanearSerialEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_AUDITORIA_CONTEO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    aud = (
        bd.query(AuditoriaInventario)
        .options(joinedload(AuditoriaInventario.detalles))
        .filter(AuditoriaInventario.id == auditoria_id)
        .first()
    )
    if aud is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Auditoría no encontrada.")
    if aud.estado != "ABIERTA":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Esta auditoría ya está cerrada y bloqueada.")

    serial_norm = datos.serial.strip().upper()
    ahora = datetime.now(timezone.utc)

    det_existente = next(
        (d for d in aud.detalles if (d.serial or "").strip().upper() == serial_norm),
        None,
    )
    if det_existente is not None:
        det_existente.cantidad_contada = 1
        det_existente.diferencia = 1 - int(det_existente.cantidad_teorica or 0)
        det_existente.estado_verificacion = "CONFIRMADO" if det_existente.diferencia == 0 else "SOBRANTE"
        if datos.observacion.strip():
            det_existente.observacion = datos.observacion.strip()
        det_existente.verificado_en = ahora
        bd.commit()
        return {
            "resultado": det_existente.estado_verificacion,
            "serial": serial_norm,
            "descripcion": det_existente.descripcion,
            "mensaje": f"Serial {serial_norm} verificado físicamente ({det_existente.estado_verificacion}).",
        }

    eq_global = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion), joinedload(Equipo.articulo))
        .filter(func.upper(Equipo.serial) == serial_norm)
        .first()
    )
    if eq_global is not None:
        sede_sis = eq_global.ubicacion.nombre if eq_global.ubicacion else "Otra sede"
        estado_ver = "UBICACION_ERRONEA"
        obs = f"En sistema figura en {sede_sis} ({eq_global.estado}). {datos.observacion.strip()}".strip()
        nuevo_det = AuditoriaInventarioDetalle(
            auditoria_id=aud.id,
            tipo_item="EQUIPO",
            sucursal_id=aud.sucursal_id,
            equipo_id=eq_global.id,
            articulo_id=eq_global.articulo_id,
            serial=serial_norm,
            sku=eq_global.articulo.sku if eq_global.articulo else "",
            descripcion=f"{eq_global.modelo} {eq_global.configuracion}".strip() or "Equipo",
            categoria=eq_global.categoria or "Laptop",
            estado_equipo=eq_global.estado,
            cantidad_teorica=0,
            cantidad_contada=1,
            diferencia=1,
            estado_verificacion=estado_ver,
            costo_unitario_usd=Decimal(str(eq_global.costo_final_usd or eq_global.costo_compra_usd or 0)),
            precio_venta_usd=Decimal(str(eq_global.precio_promo_usd or 0)),
            observacion=obs,
            verificado_en=ahora,
        )
    else:
        estado_ver = "SOBRANTE"
        obs = f"Serial no registrado en inventario del sistema. {datos.observacion.strip()}".strip()
        nuevo_det = AuditoriaInventarioDetalle(
            auditoria_id=aud.id,
            tipo_item="EQUIPO",
            sucursal_id=aud.sucursal_id,
            serial=serial_norm,
            descripcion="Equipo sobrante no registrado",
            categoria="Sin clasificar",
            cantidad_teorica=0,
            cantidad_contada=1,
            diferencia=1,
            estado_verificacion=estado_ver,
            observacion=obs,
            verificado_en=ahora,
        )
    bd.add(nuevo_det)
    bd.commit()
    return {
        "resultado": estado_ver,
        "serial": serial_norm,
        "descripcion": nuevo_det.descripcion,
        "mensaje": f"Hallazgo registrado para {serial_norm}: {estado_ver}.",
    }


@enrutador.patch("/{auditoria_id}/conteo")
def guardar_conteo_fisico(
    auditoria_id: int,
    datos: ActualizarConteoEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_AUDITORIA_CONTEO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    aud = (
        bd.query(AuditoriaInventario)
        .options(joinedload(AuditoriaInventario.detalles))
        .filter(AuditoriaInventario.id == auditoria_id)
        .first()
    )
    if aud is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Auditoría no encontrada.")
    if aud.estado != "ABIERTA":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Esta auditoría ya está cerrada y bloqueada.")

    det_map = {d.id: d for d in aud.detalles}
    ahora = datetime.now(timezone.utc)
    actualizados = 0

    for item in datos.items:
        det = det_map.get(item.detalle_id)
        if det is None:
            continue
        det.cantidad_contada = int(item.cantidad_contada)
        det.diferencia = det.cantidad_contada - int(det.cantidad_teorica or 0)
        if det.diferencia == 0:
            det.estado_verificacion = "CONFIRMADO"
        elif det.diferencia < 0:
            det.estado_verificacion = "FALTANTE"
        else:
            det.estado_verificacion = "SOBRANTE"
        if item.observacion.strip():
            det.observacion = item.observacion.strip()
        det.verificado_en = ahora
        actualizados += 1

    bd.commit()
    return {"ok": True, "actualizados": actualizados, "mensaje": f"{actualizados} ítem(s) actualizados en el conteo."}


class EditarDetalleAuditoriaEntrada(BaseModel):
    serial: str | None = Field(default=None, max_length=120)
    cantidad_contada: int | None = Field(default=None, ge=0)
    observacion: str | None = Field(default=None, max_length=255)
    corregir_en_inventario: bool = False


@enrutador.patch("/{auditoria_id}/detalles/{detalle_id}")
def editar_detalle_auditoria(
    auditoria_id: int,
    detalle_id: int,
    datos: EditarDetalleAuditoriaEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_AUDITORIA_CONTEO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Permite corregir un serial mal tipeado, ajustar cantidad u observación de una línea en auditoría ABIERTA."""
    aud = (
        bd.query(AuditoriaInventario)
        .options(joinedload(AuditoriaInventario.detalles))
        .filter(AuditoriaInventario.id == auditoria_id)
        .first()
    )
    if aud is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Auditoría no encontrada.")
    if aud.estado != "ABIERTA":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Esta auditoría ya está cerrada y bloqueada.")

    det = next((d for d in aud.detalles if d.id == detalle_id), None)
    if det is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ítem no encontrado en esta auditoría.")

    ahora = datetime.now(timezone.utc)
    mensaje_extra = ""

    if datos.serial is not None:
        serial_nuevo = datos.serial.strip().upper()
        if not serial_nuevo:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="El serial no puede estar vacío.")

        if serial_nuevo != (det.serial or "").strip().upper():
            # Caso 1: si era un SOBRANTE (teórico=0) mal tipeado y el serial corregido ya existe como línea esperada en esta auditoría,
            # fusionamos: confirmamos la línea esperada y eliminamos el sobrante mal tipeado.
            det_match = next(
                (
                    d
                    for d in aud.detalles
                    if d.id != det.id and (d.serial or "").strip().upper() == serial_nuevo
                ),
                None,
            )
            if det_match is not None and int(det.cantidad_teorica or 0) == 0:
                det_match.cantidad_contada = 1
                det_match.diferencia = 1 - int(det_match.cantidad_teorica or 0)
                det_match.estado_verificacion = "CONFIRMADO" if det_match.diferencia == 0 else "SOBRANTE"
                if datos.observacion is not None and datos.observacion.strip():
                    det_match.observacion = datos.observacion.strip()
                det_match.verificado_en = ahora
                bd.delete(det)
                bd.commit()
                return {
                    "ok": True,
                    "fusionado": True,
                    "detalle_id": det_match.id,
                    "serial": serial_nuevo,
                    "mensaje": f"Serial corregido a {serial_nuevo}: se confirmó el equipo esperado y se eliminó el sobrante mal tipeado.",
                }

            # Caso 2: si el serial corregido corresponde a un equipo real en BD (y era sobrante), re-vinculamos su info
            if int(det.cantidad_teorica or 0) == 0:
                eq_global = (
                    bd.query(Equipo)
                    .options(joinedload(Equipo.ubicacion), joinedload(Equipo.articulo))
                    .filter(func.upper(Equipo.serial) == serial_nuevo)
                    .first()
                )
                det.serial = serial_nuevo
                if eq_global is not None:
                    sede_sis = eq_global.ubicacion.nombre if eq_global.ubicacion else "Otra sede"
                    det.equipo_id = eq_global.id
                    det.articulo_id = eq_global.articulo_id
                    det.sku = eq_global.articulo.sku if eq_global.articulo else ""
                    det.descripcion = f"{eq_global.modelo} {eq_global.configuracion}".strip() or "Equipo"
                    det.categoria = eq_global.categoria or "Laptop"
                    det.estado_equipo = eq_global.estado
                    det.estado_verificacion = "UBICACION_ERRONEA"
                    det.observacion = f"En sistema figura en {sede_sis} ({eq_global.estado})."
                    det.costo_unitario_usd = Decimal(str(eq_global.costo_final_usd or eq_global.costo_compra_usd or 0))
                    det.precio_venta_usd = Decimal(str(eq_global.precio_promo_usd or 0))
                else:
                    det.equipo_id = None
                    det.estado_verificacion = "SOBRANTE"
            else:
                # Línea teórica existente: actualizar serial en la línea y, si se solicitó, también en el equipo de inventario
                det.serial = serial_nuevo
                if datos.corregir_en_inventario and det.equipo_id:
                    eq_dup = (
                        bd.query(Equipo)
                        .filter(func.upper(Equipo.serial) == serial_nuevo, Equipo.id != det.equipo_id)
                        .first()
                    )
                    if eq_dup is not None:
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail=f"Ya existe otro equipo en inventario con el serial {serial_nuevo}.",
                        )
                    eq_obj = bd.query(Equipo).filter(Equipo.id == det.equipo_id).first()
                    if eq_obj is not None:
                        eq_obj.serial = serial_nuevo
                        mensaje_extra = " (también actualizado en Inventario de Equipos)"

    if datos.cantidad_contada is not None:
        det.cantidad_contada = int(datos.cantidad_contada)
        det.diferencia = det.cantidad_contada - int(det.cantidad_teorica or 0)
        if det.diferencia == 0:
            det.estado_verificacion = "CONFIRMADO"
        elif det.diferencia < 0:
            det.estado_verificacion = "FALTANTE"
        elif det.estado_verificacion != "UBICACION_ERRONEA":
            det.estado_verificacion = "SOBRANTE"
        det.verificado_en = ahora

    if datos.observacion is not None:
        det.observacion = datos.observacion.strip()

    bd.commit()
    return {
        "ok": True,
        "detalle_id": det.id,
        "serial": det.serial,
        "estado_verificacion": det.estado_verificacion,
        "mensaje": f"Registro actualizado correctamente{mensaje_extra}.",
    }


@enrutador.delete("/{auditoria_id}/detalles/{detalle_id}")
def eliminar_o_resetear_detalle_auditoria(
    auditoria_id: int,
    detalle_id: int,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_AUDITORIA_CONTEO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Elimina un serial sobrante/mal tipeado (teórico=0) o reinicia a PENDIENTE un ítem esperado."""
    aud = bd.query(AuditoriaInventario).filter(AuditoriaInventario.id == auditoria_id).first()
    if aud is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Auditoría no encontrada.")
    if aud.estado != "ABIERTA":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Esta auditoría ya está cerrada y bloqueada.")

    det = (
        bd.query(AuditoriaInventarioDetalle)
        .filter(
            AuditoriaInventarioDetalle.id == detalle_id,
            AuditoriaInventarioDetalle.auditoria_id == auditoria_id,
        )
        .first()
    )
    if det is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ítem no encontrado en esta auditoría.")

    if int(det.cantidad_teorica or 0) == 0:
        serial_ref = det.serial or det.sku or f"#{det.id}"
        bd.delete(det)
        bd.commit()
        return {"ok": True, "eliminado": True, "mensaje": f"Serial sobrante {serial_ref} eliminado del conteo."}

    det.cantidad_contada = None
    det.diferencia = 0
    det.estado_verificacion = "PENDIENTE"
    det.verificado_en = None
    bd.commit()
    return {"ok": True, "eliminado": False, "mensaje": "Conteo del ítem reiniciado a PENDIENTE."}


@enrutador.post("/{auditoria_id}/cerrar")
def cerrar_auditoria_semanal(
    auditoria_id: int,
    datos: CerrarAuditoriaEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    aud = (
        bd.query(AuditoriaInventario)
        .options(
            joinedload(AuditoriaInventario.sucursal),
            joinedload(AuditoriaInventario.creado_por),
            joinedload(AuditoriaInventario.detalles).joinedload(AuditoriaInventarioDetalle.sucursal),
        )
        .filter(AuditoriaInventario.id == auditoria_id)
        .first()
    )
    if aud is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Auditoría no encontrada.")
    if aud.estado != "ABIERTA":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Esta auditoría ya fue cerrada anteriormente.")

    ahora = datetime.now(timezone.utc)
    ajustes_aplicados = 0

    for det in aud.detalles:
        if det.cantidad_contada is None:
            det.cantidad_contada = 0
            det.diferencia = -int(det.cantidad_teorica or 0)
            det.estado_verificacion = "FALTANTE" if det.diferencia < 0 else "CONFIRMADO"
            det.verificado_en = ahora

        if (
            datos.aplicar_ajustes
            and det.tipo_item != "EQUIPO"
            and det.articulo_id is not None
            and det.sucursal_id is not None
            and det.diferencia != 0
        ):
            tipo_mov = (
                TipoMovimientoInventario.AJUSTE_POSITIVO.value
                if det.diferencia > 0
                else TipoMovimientoInventario.AJUSTE_NEGATIVO.value
            )
            bd.add(
                MovimientoInventario(
                    tipo=tipo_mov,
                    articulo_id=det.articulo_id,
                    equipo_id=None,
                    sucursal_id=det.sucursal_id,
                    cantidad=det.diferencia,
                    costo_unitario_usd=det.costo_unitario_usd or Decimal("0"),
                    documento_ref=aud.codigo,
                    motivo=f"Ajuste por cierre de auditoría semanal {aud.codigo}",
                    usuario_id=usuario_actual.id,
                )
            )
            ajustes_aplicados += 1

    aud.estado = "CERRADA"
    aud.cerrado_por_id = usuario_actual.id
    aud.cerrado_en = ahora
    if datos.observaciones.strip():
        aud.observaciones = f"{aud.observaciones} | Cierre: {datos.observaciones.strip()}".strip(" |")

    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="INVENTARIO",
        accion="CERRAR_AUDITORIA_INVENTARIO",
        entidad_id=aud.codigo,
        datos_anteriores={"estado": "ABIERTA"},
        datos_nuevos={
            "estado": "CERRADA",
            "aplicar_ajustes": bool(datos.aplicar_ajustes),
            "ajustes_aplicados": ajustes_aplicados,
        },
    )
    bd.commit()
    bd.refresh(aud)
    resp = _serializar_auditoria(
        aud,
        incluir_costos=_puede_ver_costos_usuario(usuario_actual),
        ocultar_teorico_ciego=False,
        incluir_detalles=True,
    )
    resp["ajustes_aplicados"] = ajustes_aplicados
    return resp


# ---------------- Exportación PDF Ejecutivo con Membrete Alfa ----------------

@enrutador.get("/{auditoria_id}/pdf")
def descargar_pdf_auditoria_semanal(
    auditoria_id: int,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_AUDITORIA_CONTEO)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from app.utils.pdf_branding import dibujar_marca_de_agua

    aud = (
        bd.query(AuditoriaInventario)
        .options(
            joinedload(AuditoriaInventario.sucursal),
            joinedload(AuditoriaInventario.creado_por),
            joinedload(AuditoriaInventario.cerrado_por),
            joinedload(AuditoriaInventario.detalles).joinedload(AuditoriaInventarioDetalle.sucursal),
        )
        .filter(AuditoriaInventario.id == auditoria_id)
        .first()
    )
    if aud is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Auditoría no encontrada.")

    incluir_costos = _puede_ver_costos_usuario(usuario_actual)
    es_sup = _es_admin_o_logistica(usuario_actual)
    ciego = bool(aud.conteo_ciego and aud.estado == "ABIERTA" and not es_sup)
    data = _serializar_auditoria(aud, incluir_costos=incluir_costos, ocultar_teorico_ciego=ciego, incluir_detalles=True)
    flujo = _calcular_flujo_semanal(bd, aud.fecha_inicio_periodo, aud.fecha_corte, aud.sucursal_id, incluir_costos)
    aging = _calcular_antiguedad_inventario(bd, aud.sucursal_id, incluir_costos)
    pareto = _calcular_pareto_80_20(bd, aud.fecha_corte - timedelta(days=30), aud.fecha_corte, aud.sucursal_id)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=1.5 * cm,
        rightMargin=1.5 * cm,
        topMargin=1.4 * cm,
        bottomMargin=1.6 * cm,
    )
    base = getSampleStyleSheet()
    azul_primario = colors.HexColor(MARCA_ALFA["colores"]["primario"])
    azul_oscuro = colors.HexColor(MARCA_ALFA["colores"]["secundario"])
    st_sec = ParagraphStyle("AudSec", parent=base["Heading2"], fontName="Helvetica-Bold", fontSize=10.5, textColor=azul_oscuro, spaceBefore=8, spaceAfter=4)
    st_txt = ParagraphStyle("AudTxt", parent=base["Normal"], fontSize=8.2, textColor=colors.HexColor("#334155"), spaceAfter=3)
    st_hdr_der = ParagraphStyle("AudHdrDer", parent=base["Normal"], fontSize=8.2, alignment=2, textColor=colors.HexColor("#0F172A"), leading=10.5)
    st_titulo = ParagraphStyle("AudTit", parent=base["Heading1"], fontName="Helvetica-Bold", fontSize=12.5, textColor=azul_primario, spaceBefore=4, spaceAfter=2)

    logo_cell: Any = Paragraph(f"<b>{MARCA_ALFA['nombre_comercial']}</b>", st_titulo)
    if RUTA_LOGO_ALFA.exists():
        logo_cell = Image(str(RUTA_LOGO_ALFA), width=4.4 * cm, height=1.35 * cm)
        logo_cell.hAlign = "LEFT"

    membrete = Table(
        [
            [
                logo_cell,
                Paragraph(
                    f"<b>{MARCA_ALFA['razon_social']}</b><br/>"
                    f"RIF: {MARCA_ALFA['rif']}<br/>"
                    f"{MARCA_ALFA['direccion_principal']}",
                    st_hdr_der,
                ),
            ]
        ],
        colWidths=[7.5 * cm, 11.0 * cm],
    )
    membrete.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LINEBELOW", (0, 0), (-1, 0), 1.4, azul_primario),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 6),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )

    res = data["resumen"]
    elementos: list[Any] = [
        membrete,
        Spacer(1, 0.25 * cm),
        Paragraph(f"REPORTE DE AUDITORÍA SEMANAL DE INVENTARIO · {aud.codigo}", st_titulo),
        Paragraph(
            f"Período: <b>{aud.fecha_inicio_periodo.isoformat()} al {aud.fecha_corte.isoformat()}</b> · "
            f"Estado: <b>{aud.estado}</b> · Sede: <b>{data['sucursal']}</b>",
            st_txt,
        ),
        Paragraph(
            f"Realizado por: <b>{data['creado_por']}</b> · "
            f"Aprobado/Cerrado por: <b>{data['cerrado_por'] or 'Pendiente de cierre'}</b>",
            st_txt,
        ),
        Paragraph("1. Resumen Ejecutivo de Cuadre y Flujo Semanal", st_sec),
    ]

    kpi_rows = [
        ["Ítems Auditados", "Confirmados", "Faltantes", "Sobrantes", "Entradas Sem.", "Salidas Sem."],
        [
            f"{res['verificados']}/{res['total_items']}",
            str(res["confirmados"] if res["confirmados"] is not None else "Ciego"),
            str(res["faltantes"] if res["faltantes"] is not None else "Ciego"),
            str(res["sobrantes"] if res["sobrantes"] is not None else "Ciego"),
            f"+{flujo['total_entradas_uds']} uds",
            f"-{flujo['total_salidas_uds']} uds",
        ],
    ]
    t_kpi = Table(kpi_rows, colWidths=[3.1 * cm, 3.0 * cm, 3.0 * cm, 3.0 * cm, 3.2 * cm, 3.2 * cm])
    t_kpi.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), azul_primario),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elementos.append(t_kpi)

    if incluir_costos and not ciego:
        elementos.append(
            Paragraph(
                f"<b>Valorización Teórica:</b> Costo ${res.get('costo_teorico_usd', 0):,.2f} · "
                f"Precio Venta ${res.get('venta_teorica_usd', 0):,.2f} · "
                f"<b>Varianza Cuadre (Costo):</b> ${res.get('varianza_costo_usd', 0):+,.2f}",
                st_txt,
            )
        )

    # 2. Diferencias detectadas (si hay)
    difs = [d for d in data.get("detalles", []) if d.get("estado_verificacion") in ("FALTANTE", "SOBRANTE", "UBICACION_ERRONEA")]
    elementos.append(Paragraph(f"2. Diferencias y Hallazgos Detectados ({len(difs)})", st_sec))
    if not difs:
        elementos.append(Paragraph("Sin diferencias registradas en el conteo físico.", st_txt))
    else:
        filas_dif = [["Tipo", "Serial / SKU", "Descripción", "Teór.", "Cont.", "Dif.", "Estado"]]
        for d in difs[:40]:
            filas_dif.append(
                [
                    d["tipo_item"],
                    d["serial"] or d["sku"],
                    (d["descripcion"] or "")[:36],
                    str(d["cantidad_teorica"] if d["cantidad_teorica"] is not None else "-"),
                    str(d["cantidad_contada"] if d["cantidad_contada"] is not None else "-"),
                    str(d["diferencia"] if d["diferencia"] is not None else "-"),
                    d["estado_verificacion"],
                ]
            )
        t_dif = Table(filas_dif, colWidths=[2.1 * cm, 3.2 * cm, 6.2 * cm, 1.4 * cm, 1.4 * cm, 1.4 * cm, 2.8 * cm])
        t_dif.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), azul_oscuro),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                    ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#CBD5E1")),
                    ("ALIGN", (3, 0), (5, -1), "RIGHT"),
                ]
            )
        )
        elementos.append(t_dif)

    # 3. Antigüedad de Inventario (Aging)
    elementos.append(Paragraph("3. Antigüedad de Inventario (Aging)", st_sec))
    filas_ag = [["Tramo", "Equipos", "% Stock", "Valor Venta USD"] + (["Capital Costo USD"] if incluir_costos else [])]
    for tr in aging["tramos"]:
        row = [tr["etiqueta"], str(tr["cantidad"]), f"{tr['porcentaje_uds']}%", f"${tr['venta_total_usd']:,.2f}"]
        if incluir_costos:
            row.append(f"${tr.get('costo_total_usd', 0):,.2f}")
        filas_ag.append(row)
    col_ag = [6.0 * cm, 2.5 * cm, 2.5 * cm, 3.75 * cm, 3.75 * cm] if incluir_costos else [7.5 * cm, 3.5 * cm, 3.5 * cm, 4.0 * cm]
    t_ag = Table(filas_ag, colWidths=col_ag)
    t_ag.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), azul_primario),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7.8),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#CBD5E1")),
                ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
            ]
        )
    )
    elementos.append(t_ag)

    # 4. Top Pareto 80/20 (Clase A)
    elementos.append(Paragraph("4. Top Pareto 80 / 20 (Productos Más Vendidos — Últimos 30 días)", st_sec))
    top_p = pareto["ranking"][:12]
    if not top_p:
        elementos.append(Paragraph("Sin ventas registradas en los últimos 30 días.", st_txt))
    else:
        filas_p = [["#", "Clase", "Producto", "Uds.", "Ingresos USD", "% Acum.", "Stock"]]
        for r in top_p:
            filas_p.append(
                [
                    str(r["posicion"]),
                    r["clase_abc"],
                    (r["descripcion"] or "")[:40],
                    str(r["unidades_vendidas"]),
                    f"${r['ingresos_usd']:,.2f}",
                    f"{r['acumulado_pct']}%",
                    str(r["stock_actual"]),
                ]
            )
        t_p = Table(filas_p, colWidths=[1.0 * cm, 1.5 * cm, 7.8 * cm, 1.6 * cm, 2.8 * cm, 2.0 * cm, 1.8 * cm])
        t_p.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), azul_primario),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                    ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#CBD5E1")),
                    ("ALIGN", (3, 0), (-1, -1), "RIGHT"),
                ]
            )
        )
        elementos.append(t_p)

    elementos.append(Spacer(1, 0.9 * cm))
    firmas = Table(
        [
            ["______________________", "______________________", "______________________"],
            [
                f"Realizado por:\n{data['creado_por']}",
                "Encargado de Sede:\n(Nombre y Firma)",
                f"Aprobado Dirección:\n{data['cerrado_por'] or '________________'}",
            ],
        ],
        colWidths=[6.1 * cm, 6.1 * cm, 6.1 * cm],
    )
    firmas.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("FONTSIZE", (0, 0), (-1, -1), 8)]))
    elementos.append(firmas)

    doc.build(elementos, onFirstPage=dibujar_marca_de_agua, onLaterPages=dibujar_marca_de_agua)
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="auditoria_inventario_alfa_{aud.codigo}.pdf"'},
    )


# ---------------- Exportación Excel Gerencial Multi-Hoja (5 Pestañas) ----------------

@enrutador.get("/{auditoria_id}/excel")
def descargar_excel_auditoria_semanal(
    auditoria_id: int,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_AUDITORIA_CONTEO)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    aud = (
        bd.query(AuditoriaInventario)
        .options(
            joinedload(AuditoriaInventario.sucursal),
            joinedload(AuditoriaInventario.creado_por),
            joinedload(AuditoriaInventario.cerrado_por),
            joinedload(AuditoriaInventario.detalles).joinedload(AuditoriaInventarioDetalle.sucursal),
        )
        .filter(AuditoriaInventario.id == auditoria_id)
        .first()
    )
    if aud is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Auditoría no encontrada.")

    incluir_costos = _puede_ver_costos_usuario(usuario_actual)
    es_sup = _es_admin_o_logistica(usuario_actual)
    ciego = bool(aud.conteo_ciego and aud.estado == "ABIERTA" and not es_sup)
    data = _serializar_auditoria(aud, incluir_costos=incluir_costos, ocultar_teorico_ciego=ciego, incluir_detalles=True)
    flujo = _calcular_flujo_semanal(bd, aud.fecha_inicio_periodo, aud.fecha_corte, aud.sucursal_id, incluir_costos)
    aging = _calcular_antiguedad_inventario(bd, aud.sucursal_id, incluir_costos)
    pareto = _calcular_pareto_80_20(bd, aud.fecha_corte - timedelta(days=30), aud.fecha_corte, aud.sucursal_id)

    wb = Workbook()
    fill_hdr = PatternFill(start_color="003566", end_color="003566", fill_type="solid")
    font_hdr = Font(color="FFFFFF", bold=True)

    def _estilizar_header(ws: Any) -> None:
        for cell in ws[1]:
            cell.fill = fill_hdr
            cell.font = font_hdr

    # Hoja 1: Resumen Ejecutivo
    ws1 = wb.active
    ws1.title = "1. Resumen Ejecutivo"
    ws1.append(["Indicador — ALFA IMPORTACIONES, C.A.", "Valor"])
    _estilizar_header(ws1)
    res = data["resumen"]
    ws1.append(["Empresa", f"{MARCA_ALFA['razon_social']} ({MARCA_ALFA['rif']})"])
    ws1.append(["Código Auditoría", data["codigo"]])
    ws1.append(["Sucursal", data["sucursal"]])
    ws1.append(["Período", f"{data['fecha_inicio_periodo']} al {data['fecha_corte']}"])
    ws1.append(["Estado", data["estado"]])
    ws1.append(["Ítems Verificados", f"{res['verificados']} / {res['total_items']}"])
    ws1.append(["Confirmados", res["confirmados"]])
    ws1.append(["Faltantes", res["faltantes"]])
    ws1.append(["Sobrantes", res["sobrantes"]])
    ws1.append(["Entradas Período (uds)", flujo["total_entradas_uds"]])
    ws1.append(["Salidas Período (uds)", flujo["total_salidas_uds"]])
    if incluir_costos and not ciego:
        ws1.append(["Costo Total Teórico (USD)", res.get("costo_teorico_usd", 0)])
        ws1.append(["Varianza Cuadre Costo (USD)", res.get("varianza_costo_usd", 0)])
        ws1.append(["Capital Inmovilizado +60 días (USD)", aging.get("capital_inmovilizado_60_mas_usd", 0)])
        ws1.append(["Capital Inmovilizado +90 días (USD)", aging.get("capital_inmovilizado_90_mas_usd", 0)])
    ws1.append(["Valor Venta Teórico (USD)", res.get("venta_teorica_usd", 0)])

    # Hoja 2: Entradas y Salidas
    ws2 = wb.create_sheet("2. Entradas y Salidas")
    hdr2 = ["Fecha", "Dirección", "Tipo", "Sucursal", "Serial", "SKU", "Descripción", "Cantidad", "Documento", "Motivo", "Usuario"]
    if incluir_costos:
        hdr2 += ["Costo Unit. USD", "Costo Total USD"]
    ws2.append(hdr2)
    _estilizar_header(ws2)
    for m in flujo["movimientos"]:
        row = [m["fecha"], m["direccion"], m["tipo"], m["sucursal"], m["serial"], m["sku"], m["descripcion"], m["cantidad"], m["documento_ref"], m["motivo"], m["usuario"]]
        if incluir_costos:
            row += [m.get("costo_unitario_usd", 0), m.get("costo_total_usd", 0)]
        ws2.append(row)

    # Hoja 3: Cuadre Detallado
    ws3 = wb.create_sheet("3. Cuadre Detallado")
    hdr3 = ["Tipo", "Sucursal", "Serial", "SKU", "Descripción", "Categoría", "Estado Eq.", "Teórico", "Contado", "Diferencia", "Verificación", "Precio Venta USD"]
    if incluir_costos:
        hdr3 += ["Costo Unit. USD", "Costo Total USD"]
    hdr3.append("Observación")
    ws3.append(hdr3)
    _estilizar_header(ws3)
    for d in data.get("detalles", []):
        row = [d["tipo_item"], d["sucursal"], d["serial"], d["sku"], d["descripcion"], d["categoria"], d["estado_equipo"], d["cantidad_teorica"], d["cantidad_contada"], d["diferencia"], d["estado_verificacion"], d["precio_venta_usd"]]
        if incluir_costos:
            row += [d.get("costo_unitario_usd", 0), d.get("costo_total_usd", 0)]
        row.append(d["observacion"])
        ws3.append(row)

    # Hoja 4: Antigüedad (Aging)
    ws4 = wb.create_sheet("4. Antiguedad Aging")
    hdr4 = ["Serial", "Modelo", "Configuración", "Sucursal", "Estado", "Fecha Ingreso", "Días Stock", "Tramo", "Estrategia Sugerida", "Precio Venta USD"]
    if incluir_costos:
        hdr4 += ["Costo USD", "Margen Potencial USD"]
    ws4.append(hdr4)
    _estilizar_header(ws4)
    for e in aging["equipos"]:
        row = [e["serial"], e["modelo"], e["configuracion"], e["sucursal"], e["estado"], e["fecha_ingreso"], e["dias_en_inventario"], e["tramo_etiqueta"], e["estrategia_sugerida"], e["precio_venta_usd"]]
        if incluir_costos:
            row += [e.get("costo_usd", 0), e.get("margen_potencial_usd", 0)]
        ws4.append(row)

    # Hoja 5: Pareto 80-20 (ABC)
    ws5 = wb.create_sheet("5. Pareto 80-20 ABC")
    ws5.append(["#", "Clase ABC", "SKU", "Descripción", "Tipo", "Uds. Vendidas", "Ingresos USD", "% Participación", "% Acumulado", "Stock Actual", "Vel. Semanal", "Reposición Prioritaria"])
    _estilizar_header(ws5)
    for p in pareto["ranking"]:
        ws5.append([
            p["posicion"], p["clase_abc"], p["sku"], p["descripcion"], p["tipo"],
            p["unidades_vendidas"], p["ingresos_usd"], p["participacion_pct"],
            p["acumulado_pct"], p["stock_actual"], p["velocidad_semanal_uds"],
            "SI - REPONER" if p["requiere_reposicion_prioritaria"] else "OK",
        ])

    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="auditoria_inventario_alfa_{aud.codigo}.xlsx"'},
    )
