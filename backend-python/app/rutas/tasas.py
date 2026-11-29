from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.configuracion import configuracion
from app.esquemas import (
    TasaActualizarHoyEntrada,
    TasaConfirmarHoyEntrada,
    TasaCrearEntrada,
    TasaHoySalida,
    TasaSalida,
    TasasPaginadasSalida,
)
from app.modelos import OrigenTasa, TasaDiaria, Usuario
from app.seguridad import ROLES_ADMINISTRATIVOS, obtener_usuario_actual, requerir_roles
from app.servicios.tasas_externas import (
    calcular_fecha_valor_bcv,
    consultar_tasas_automaticas,
    es_dia_habil_bancario,
    formatear_etiqueta_vigencia_bcv,
)


enrutador = APIRouter(prefix="/api/tasas", tags=["Tasas Diarias"])


def obtener_fecha_hoy() -> date:
    """Obtiene la fecha actual en la zona horaria de Venezuela (America/Caracas)."""
    return datetime.now(ZoneInfo(configuracion.ZONA_HORARIA)).date()


def obtener_tasa_vigente_bd(
    bd: Session,
    fecha_operacion: date,
    feriados: set[date] | None = None,
) -> TasaDiaria | None:
    """
    Resuelve la tasa vigente en BD para `fecha_operacion`:
    - Lunes a Viernes (hábil): busca la tasa de `fecha_operacion`.
    - Sábado y Domingo: prioriza la tasa con `fecha_valor_bcv` del próximo día hábil
      (o precargada en `fecha == fecha_valor_obj`) en lugar de congelar la del viernes.
    """
    fecha_valor_obj = calcular_fecha_valor_bcv(fecha_operacion, feriados)
    tasa_dia = (
        bd.query(TasaDiaria)
        .options(joinedload(TasaDiaria.publicado_por))
        .filter(TasaDiaria.fecha == fecha_operacion)
        .first()
    )
    if fecha_operacion.weekday() < 5 and es_dia_habil_bancario(fecha_operacion, feriados):
        return tasa_dia

    # Fin de semana o feriado: si la tasa del día ya tiene fecha_valor del próximo día hábil, usarla
    if tasa_dia is not None and (
        tasa_dia.fecha_valor_bcv is None or tasa_dia.fecha_valor_bcv >= fecha_valor_obj
    ):
        return tasa_dia

    # Buscar tasa precargada para el próximo día hábil (por fecha == fecha_valor_obj o fecha_valor_bcv == fecha_valor_obj)
    tasa_prox = (
        bd.query(TasaDiaria)
        .options(joinedload(TasaDiaria.publicado_por))
        .filter(
            (TasaDiaria.fecha == fecha_valor_obj)
            | (TasaDiaria.fecha_valor_bcv == fecha_valor_obj)
        )
        .order_by(TasaDiaria.fecha.desc())
        .first()
    )
    if tasa_prox is not None:
        return tasa_prox
    return tasa_dia


def calcular_brecha_porcentaje(tasa_bcv: Decimal, tasa_usdt: Decimal) -> float:
    if tasa_bcv <= 0:
        return 0.0
    brecha = ((tasa_usdt - tasa_bcv) / tasa_bcv) * Decimal("100")
    return float(round(brecha, 2))


def serializar_tasa(tasa: TasaDiaria) -> TasaSalida:
    fv = getattr(tasa, "fecha_valor_bcv", None) or calcular_fecha_valor_bcv(tasa.fecha)
    return TasaSalida(
        id=tasa.id,
        fecha=tasa.fecha,
        fecha_operacion=tasa.fecha,
        fecha_valor_bcv=fv,
        es_fin_de_semana=tasa.fecha.weekday() >= 5,
        etiqueta_vigencia_bcv=formatear_etiqueta_vigencia_bcv(tasa.fecha, fv),
        tasa_bcv=float(tasa.tasa_bcv),
        tasa_usdt=float(tasa.tasa_usdt),
        recargo_porcentaje=float(tasa.recargo_porcentaje),
        recargo_confirmado=bool(getattr(tasa, "recargo_confirmado", True)),
        brecha_porcentaje=calcular_brecha_porcentaje(tasa.tasa_bcv, tasa.tasa_usdt),
        origen=OrigenTasa(tasa.origen),
        fuente_tasa=getattr(tasa, "fuente_tasa", "MANUAL") or "MANUAL",
        nota=tasa.nota or "",
        publicado_por=tasa.publicado_por.nombre if tasa.publicado_por else None,
        actualizado_en=tasa.actualizado_en,
    )


def obtener_ultima_tasa_anterior(bd: Session, fecha_ref: date) -> TasaDiaria | None:
    return (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha < fecha_ref)
        .order_by(TasaDiaria.fecha.desc())
        .first()
    )


def obtener_ultimo_recargo(bd: Session, fecha_ref: date | None = None) -> Decimal | None:
    if fecha_ref is not None:
        anterior = obtener_ultima_tasa_anterior(bd, fecha_ref)
        if anterior is not None:
            return anterior.recargo_porcentaje
    ultima = bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()
    return ultima.recargo_porcentaje if ultima else None


def _construir_tasa_hoy_salida(
    tasa: TasaDiaria,
    ultimo_recargo_usado: Decimal | None,
    alerta_extra: str | None = None,
    requiere_verificacion_bcv: bool = False,
) -> TasaHoySalida:
    confirmado = bool(getattr(tasa, "recargo_confirmado", False))
    recargo_val = float(tasa.recargo_porcentaje) if confirmado else None
    es_finde = tasa.fecha.weekday() >= 5
    fecha_valor = getattr(tasa, "fecha_valor_bcv", None) or calcular_fecha_valor_bcv(tasa.fecha)
    etiqueta_vig = formatear_etiqueta_vigencia_bcv(tasa.fecha, fecha_valor)

    alerta = alerta_extra
    if requiere_verificacion_bcv and not alerta:
        alerta = "Verificar tasa BCV del próximo día hábil"
    if not confirmado and not alerta:
        alerta = "Apertura del día pendiente — Confirma el porcentaje de recargo"

    actualizado_por: str | None = None
    if tasa.publicado_por is not None:
        actualizado_por = f"{tasa.publicado_por.nombre} ({tasa.publicado_por.rol})"

    return TasaHoySalida(
        fecha=tasa.fecha,
        fecha_operacion=tasa.fecha,
        fecha_valor_bcv=fecha_valor,
        es_fin_de_semana=es_finde,
        etiqueta_vigencia_bcv=etiqueta_vig,
        requiere_verificacion_bcv=requiere_verificacion_bcv,
        permite_bolivares=bool(tasa.tasa_bcv > 0 and confirmado),
        alerta=alerta,
        tasa_bcv=float(tasa.tasa_bcv),
        tasa_usdt=float(tasa.tasa_usdt),
        recargo_porcentaje=recargo_val if recargo_val is not None else float(tasa.recargo_porcentaje),
        porcentaje_recargo=recargo_val,
        recargo_confirmado=confirmado,
        fuente_tasa=getattr(tasa, "fuente_tasa", "MANUAL") or "MANUAL",
        ultimo_recargo_usado=float(ultimo_recargo_usado) if ultimo_recargo_usado is not None else None,
        brecha_porcentaje=calcular_brecha_porcentaje(tasa.tasa_bcv, tasa.tasa_usdt),
        origen=OrigenTasa(tasa.origen),
        nota=tasa.nota or "",
        actualizado_por=actualizado_por,
        actualizado_en=tasa.actualizado_en,
    )


@enrutador.get("/hoy", response_model=TasaHoySalida)
def obtener_tasa_hoy(
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> TasaHoySalida:
    hoy = obtener_fecha_hoy()
    es_finde = hoy.weekday() >= 5
    fecha_valor_obj = calcular_fecha_valor_bcv(hoy)
    ultimo_recargo = obtener_ultimo_recargo(bd, hoy)
    tasa = (
        bd.query(TasaDiaria)
        .options(joinedload(TasaDiaria.publicado_por))
        .filter(TasaDiaria.fecha == hoy)
        .first()
    )

    if tasa is None:
        # En sábado/domingo, si ya existe precargada la tasa del próximo día hábil (ej. lunes/martes), activarla automáticamente
        if es_finde:
            tasa_prox = (
                bd.query(TasaDiaria)
                .filter(
                    (TasaDiaria.fecha == fecha_valor_obj)
                    | (TasaDiaria.fecha_valor_bcv == fecha_valor_obj)
                )
                .order_by(TasaDiaria.fecha.desc())
                .first()
            )
            if tasa_prox is not None:
                tasa = TasaDiaria(
                    fecha=hoy,
                    fecha_valor_bcv=fecha_valor_obj,
                    tasa_bcv=tasa_prox.tasa_bcv,
                    tasa_usdt=tasa_prox.tasa_usdt,
                    recargo_porcentaje=tasa_prox.recargo_porcentaje,
                    recargo_confirmado=bool(getattr(tasa_prox, "recargo_confirmado", False)),
                    origen=tasa_prox.origen,
                    fuente_tasa=getattr(tasa_prox, "fuente_tasa", "API_VIVO") or "API_VIVO",
                    nota=f"Tasa BCV activada automáticamente para fin de semana (próximo día hábil {fecha_valor_obj.isoformat()}).",
                )
                bd.add(tasa)
                bd.commit()
                bd.refresh(tasa)
                return _construir_tasa_hoy_salida(tasa, ultimo_recargo)

        externas = consultar_tasas_automaticas(timeout_segundos=5.0)
        if externas is not None:
            fv_ext = externas.get("fecha_valor_bcv") or fecha_valor_obj
            req_verif = bool(externas.get("requiere_verificacion_bcv", False))
            tasa = TasaDiaria(
                fecha=hoy,
                fecha_valor_bcv=fv_ext,
                tasa_bcv=externas["tasa_bcv"],
                tasa_usdt=externas["tasa_usdt"],
                recargo_porcentaje=ultimo_recargo if ultimo_recargo is not None else Decimal("0"),
                recargo_confirmado=False,
                origen=OrigenTasa.AUTOMATICO.value,
                fuente_tasa="API_VIVO",
                nota=(
                    f"Tasas cargadas automáticamente (BCV próximo día hábil {fv_ext.isoformat()})."
                    if es_finde
                    else "Tasas cargadas automáticamente al iniciar jornada."
                ),
            )
            bd.add(tasa)
            bd.commit()
            bd.refresh(tasa)
            return _construir_tasa_hoy_salida(
                tasa,
                ultimo_recargo,
                alerta_extra="Verificar tasa BCV del próximo día hábil" if req_verif else None,
                requiere_verificacion_bcv=req_verif,
            )

        # Fallback si la API externa falla: usar la última tasa registrada en BD
        respaldo = obtener_ultima_tasa_anterior(bd, hoy)
        if respaldo is not None:
            tasa = TasaDiaria(
                fecha=hoy,
                fecha_valor_bcv=fecha_valor_obj,
                tasa_bcv=respaldo.tasa_bcv,
                tasa_usdt=respaldo.tasa_usdt,
                recargo_porcentaje=respaldo.recargo_porcentaje,
                recargo_confirmado=False,
                origen=OrigenTasa.MANUAL.value,
                fuente_tasa="RESPALDO_MANUAL",
                nota="Respaldo automático con última tasa registrada (API externa no disponible).",
            )
            bd.add(tasa)
            bd.commit()
            bd.refresh(tasa)
            return _construir_tasa_hoy_salida(
                tasa,
                ultimo_recargo,
                alerta_extra=(
                    "Verificar tasa BCV del próximo día hábil — API externa no disponible; ingresa la tasa del lunes/próximo día hábil."
                    if es_finde
                    else "API externa no disponible — Usando última tasa de respaldo. Verifica y confirma el recargo."
                ),
                requiere_verificacion_bcv=es_finde,
            )

        return TasaHoySalida(
            fecha=hoy,
            fecha_operacion=hoy,
            fecha_valor_bcv=fecha_valor_obj,
            es_fin_de_semana=es_finde,
            etiqueta_vigencia_bcv=formatear_etiqueta_vigencia_bcv(hoy, fecha_valor_obj),
            requiere_verificacion_bcv=es_finde,
            permite_bolivares=False,
            alerta=(
                "Verificar tasa BCV del próximo día hábil — No se pudieron obtener las tasas automáticas."
                if es_finde
                else "No se pudieron obtener las tasas automáticas. Ingresa las tasas y confirma el porcentaje de recargo."
            ),
            tasa_bcv=None,
            tasa_usdt=None,
            recargo_porcentaje=float(ultimo_recargo) if ultimo_recargo is not None else None,
            porcentaje_recargo=None,
            recargo_confirmado=False,
            fuente_tasa="RESPALDO_MANUAL",
            ultimo_recargo_usado=float(ultimo_recargo) if ultimo_recargo is not None else None,
        )

    return _construir_tasa_hoy_salida(tasa, ultimo_recargo)


@enrutador.post("/hoy/confirmar", response_model=TasaHoySalida)
def confirmar_tasa_hoy(
    datos: TasaConfirmarHoyEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> TasaHoySalida:
    hoy = obtener_fecha_hoy()
    ultimo_recargo = obtener_ultimo_recargo(bd, hoy)
    tasa = (
        bd.query(TasaDiaria)
        .options(joinedload(TasaDiaria.publicado_por))
        .filter(TasaDiaria.fecha == hoy)
        .first()
    )

    fecha_valor_ef = datos.fecha_valor_bcv or calcular_fecha_valor_bcv(hoy)
    if tasa is None:
        if datos.tasa_bcv is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Debes indicar una tasa BCV válida mayor a 0 para abrir la jornada.",
            )
        tasa_usdt_val = datos.tasa_usdt if datos.tasa_usdt is not None else datos.tasa_bcv
        tasa = TasaDiaria(
            fecha=hoy,
            fecha_valor_bcv=fecha_valor_ef,
            tasa_bcv=datos.tasa_bcv,
            tasa_usdt=tasa_usdt_val,
            recargo_porcentaje=datos.porcentaje_recargo,
            recargo_confirmado=True,
            origen=OrigenTasa.MANUAL.value,
            fuente_tasa="MANUAL",
            publicado_por_id=usuario_actual.id,
            nota=(datos.nota or "").strip(),
        )
        bd.add(tasa)
    else:
        ajuste_manual = False
        if datos.tasa_bcv is not None and datos.tasa_bcv != tasa.tasa_bcv:
            tasa.tasa_bcv = datos.tasa_bcv
            ajuste_manual = True
        if datos.tasa_usdt is not None and datos.tasa_usdt != tasa.tasa_usdt:
            tasa.tasa_usdt = datos.tasa_usdt
            ajuste_manual = True
        if ajuste_manual:
            tasa.origen = OrigenTasa.MANUAL.value
            tasa.fuente_tasa = "MANUAL"
        tasa.fecha_valor_bcv = fecha_valor_ef
        tasa.recargo_porcentaje = datos.porcentaje_recargo
        tasa.recargo_confirmado = True
        tasa.publicado_por_id = usuario_actual.id
        if datos.nota is not None:
            tasa.nota = datos.nota.strip()

    bd.commit()
    tasa_actualizada = (
        bd.query(TasaDiaria)
        .options(joinedload(TasaDiaria.publicado_por))
        .filter(TasaDiaria.fecha == hoy)
        .first()
    )
    return _construir_tasa_hoy_salida(tasa_actualizada, ultimo_recargo)


@enrutador.post("/sincronizar", response_model=TasaHoySalida)
def sincronizar_tasas_hoy(
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> TasaHoySalida:
    """Refresca BCV y USDT desde la API externa sin borrar ni desconfirmar el recargo del día."""
    hoy = obtener_fecha_hoy()
    ultimo_recargo = obtener_ultimo_recargo(bd, hoy)
    tasa = (
        bd.query(TasaDiaria)
        .options(joinedload(TasaDiaria.publicado_por))
        .filter(TasaDiaria.fecha == hoy)
        .first()
    )

    externas = consultar_tasas_automaticas(timeout_segundos=5.0)
    fecha_valor_obj = calcular_fecha_valor_bcv(hoy)
    if externas is not None:
        fv_ext = externas.get("fecha_valor_bcv") or fecha_valor_obj
        req_verif = bool(externas.get("requiere_verificacion_bcv", False))
        if tasa is None:
            tasa = TasaDiaria(
                fecha=hoy,
                fecha_valor_bcv=fv_ext,
                tasa_bcv=externas["tasa_bcv"],
                tasa_usdt=externas["tasa_usdt"],
                recargo_porcentaje=ultimo_recargo if ultimo_recargo is not None else Decimal("0"),
                recargo_confirmado=False,
                origen=OrigenTasa.AUTOMATICO.value,
                fuente_tasa="API_VIVO",
                publicado_por_id=usuario_actual.id,
                nota="Sincronizado desde BCV oficial y API externa.",
            )
            bd.add(tasa)
        else:
            tasa.tasa_bcv = externas["tasa_bcv"]
            tasa.tasa_usdt = externas["tasa_usdt"]
            tasa.fecha_valor_bcv = fv_ext
            tasa.fuente_tasa = "API_VIVO"
            # Preserva intactos recargo_porcentaje y recargo_confirmado
        bd.commit()
        tasa_refrescada = (
            bd.query(TasaDiaria)
            .options(joinedload(TasaDiaria.publicado_por))
            .filter(TasaDiaria.fecha == hoy)
            .first()
        )
        return _construir_tasa_hoy_salida(
            tasa_refrescada,
            ultimo_recargo,
            alerta_extra="Verificar tasa BCV del próximo día hábil" if req_verif else None,
            requiere_verificacion_bcv=req_verif,
        )

    # Si falla la API externa, nunca romper la app
    if tasa is not None:
        tasa.fuente_tasa = "RESPALDO_MANUAL"
        bd.commit()
        bd.refresh(tasa)
        return _construir_tasa_hoy_salida(
            tasa,
            ultimo_recargo,
            alerta_extra="No se pudo conectar con la API externa — Se mantienen las tasas de respaldo.",
        )

    respaldo = obtener_ultima_tasa_anterior(bd, hoy)
    if respaldo is not None:
        tasa = TasaDiaria(
            fecha=hoy,
            tasa_bcv=respaldo.tasa_bcv,
            tasa_usdt=respaldo.tasa_usdt,
            recargo_porcentaje=respaldo.recargo_porcentaje,
            recargo_confirmado=False,
            origen=OrigenTasa.MANUAL.value,
            fuente_tasa="RESPALDO_MANUAL",
            nota="Respaldo con última tasa registrada (API externa no disponible).",
        )
        bd.add(tasa)
        bd.commit()
        bd.refresh(tasa)
        return _construir_tasa_hoy_salida(
            tasa,
            ultimo_recargo,
            alerta_extra="API externa no disponible — Usando última tasa de respaldo.",
        )

    return TasaHoySalida(
        fecha=hoy,
        permite_bolivares=False,
        alerta="No se pudo conectar con la API externa y no hay tasas previas en respaldo.",
        tasa_bcv=None,
        tasa_usdt=None,
        recargo_porcentaje=None,
        porcentaje_recargo=None,
        recargo_confirmado=False,
        fuente_tasa="RESPALDO_MANUAL",
        ultimo_recargo_usado=float(ultimo_recargo) if ultimo_recargo is not None else None,
    )


@enrutador.get("", response_model=TasasPaginadasSalida)
def listar_tasas(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    pagina: int = Query(default=1, ge=1),
    por_pagina: int = Query(default=50, ge=1, le=500),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> TasasPaginadasSalida:
    consulta = bd.query(TasaDiaria).options(joinedload(TasaDiaria.publicado_por))
    if desde is not None:
        consulta = consulta.filter(TasaDiaria.fecha >= desde)
    if hasta is not None:
        consulta = consulta.filter(TasaDiaria.fecha <= hasta)

    total = consulta.count()
    filas = (
        consulta.order_by(TasaDiaria.fecha.desc())
        .offset((pagina - 1) * por_pagina)
        .limit(por_pagina)
        .all()
    )

    return TasasPaginadasSalida(
        elementos=[serializar_tasa(f) for f in filas],
        total=total,
        pagina=pagina,
        por_pagina=por_pagina,
    )


@enrutador.post("", response_model=TasaSalida, status_code=status.HTTP_201_CREATED)
def crear_tasa(
    datos: TasaCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> TasaSalida:
    hoy = obtener_fecha_hoy()
    if datos.fecha < hoy:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No está permitido registrar ni modificar tasas de fechas pasadas.",
        )

    existente = bd.query(TasaDiaria).filter(TasaDiaria.fecha == datos.fecha).first()
    if existente is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ya existe una tasa registrada para esa fecha.",
        )

    recargo = datos.recargo_porcentaje
    if recargo is None:
        recargo = obtener_ultimo_recargo(bd)
        if recargo is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Debes indicar el porcentaje de recargo al registrar la primera tasa.",
            )

    nueva = TasaDiaria(
        fecha=datos.fecha,
        fecha_valor_bcv=datos.fecha_valor_bcv or calcular_fecha_valor_bcv(datos.fecha),
        tasa_bcv=datos.tasa_bcv,
        tasa_usdt=datos.tasa_usdt,
        recargo_porcentaje=recargo,
        recargo_confirmado=True,
        origen=OrigenTasa.MANUAL.value,
        fuente_tasa="MANUAL",
        publicado_por_id=usuario_actual.id,
        nota=datos.nota.strip(),
    )
    bd.add(nueva)
    bd.commit()
    bd.refresh(nueva)

    tasa_completa = (
        bd.query(TasaDiaria)
        .options(joinedload(TasaDiaria.publicado_por))
        .filter(TasaDiaria.id == nueva.id)
        .first()
    )
    return serializar_tasa(tasa_completa)


@enrutador.put("/hoy", response_model=TasaSalida)
def actualizar_tasa_hoy(
    datos: TasaActualizarHoyEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> TasaSalida:
    hoy = obtener_fecha_hoy()
    tasa = (
        bd.query(TasaDiaria)
        .options(joinedload(TasaDiaria.publicado_por))
        .filter(TasaDiaria.fecha == hoy)
        .first()
    )

    if tasa is None:
        if datos.tasa_bcv is None or datos.tasa_usdt is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No existe tasa registrada para hoy. Debes indicar tasa_bcv y tasa_usdt.",
            )
        recargo = datos.recargo_porcentaje
        if recargo is None:
            recargo = obtener_ultimo_recargo(bd)
            if recargo is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Debes indicar el porcentaje de recargo para crear la primera tasa del día.",
                )
        tasa = TasaDiaria(
            fecha=hoy,
            fecha_valor_bcv=datos.fecha_valor_bcv or calcular_fecha_valor_bcv(hoy),
            tasa_bcv=datos.tasa_bcv,
            tasa_usdt=datos.tasa_usdt,
            recargo_porcentaje=recargo,
            recargo_confirmado=True,
            origen=OrigenTasa.MANUAL.value,
            fuente_tasa="MANUAL",
            publicado_por_id=usuario_actual.id,
            nota=(datos.nota or "").strip(),
        )
        bd.add(tasa)
    else:
        if datos.tasa_bcv is not None:
            tasa.tasa_bcv = datos.tasa_bcv
        if datos.tasa_usdt is not None:
            tasa.tasa_usdt = datos.tasa_usdt
        if datos.recargo_porcentaje is not None:
            tasa.recargo_porcentaje = datos.recargo_porcentaje
        if datos.fecha_valor_bcv is not None:
            tasa.fecha_valor_bcv = datos.fecha_valor_bcv
        elif tasa.fecha_valor_bcv is None:
            tasa.fecha_valor_bcv = calcular_fecha_valor_bcv(hoy)
        if datos.nota is not None:
            tasa.nota = datos.nota.strip()
        tasa.recargo_confirmado = True
        tasa.origen = OrigenTasa.MANUAL.value
        tasa.fuente_tasa = "MANUAL"
        tasa.publicado_por_id = usuario_actual.id

    bd.commit()
    tasa_actualizada = (
        bd.query(TasaDiaria)
        .options(joinedload(TasaDiaria.publicado_por))
        .filter(TasaDiaria.fecha == hoy)
        .first()
    )
    return serializar_tasa(tasa_actualizada)
