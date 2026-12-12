from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.modelos_finanzas import EstadoReingresoNC, OrigenVenta


class ItemVentaEntrada(BaseModel):
    equipo_id: int | None = None
    articulo_id: int | None = None
    cantidad: int = Field(default=1, gt=0)
    precio_pactado_usd: Decimal | None = Field(default=None, ge=0)
    descripcion_servicio: str = Field(default="", max_length=500)


class PagoVentaEntrada(BaseModel):
    instrumento_id: int
    monto_moneda_origen: Decimal = Field(gt=0)
    referencia: str = Field(default="", max_length=120)
    titular: str = Field(default="", max_length=120)
    # Obligatorios solo cuando el instrumento es "Equipo como parte de pago"
    parte_pago_serial: str | None = None
    parte_pago_modelo: str | None = None


class VentaSimularEntrada(BaseModel):
    sucursal_id: int
    items: list[ItemVentaEntrada] = Field(min_length=1)
    pagos: list[PagoVentaEntrada] = Field(default_factory=list)
    recargo_especial: Decimal | None = Field(default=None, ge=0, le=500)
    vuelto_usd: Decimal = Field(default=Decimal("0"), ge=0)


class VueltoPagoMovilEntrada(BaseModel):
    activo: bool = True
    monto_recibido_usd: Decimal | None = Field(default=None, gt=0)
    vuelto_usd: Decimal | None = Field(default=None, gt=0)
    tipo_tasa: Literal["USDT", "BCV", "BS_EXACTO"] = "USDT"
    monto_bs: Decimal | None = Field(default=None, gt=0)
    tasa_usdt_aplicada: Decimal | None = Field(default=None, gt=0)
    metodo_recibido: str = Field(default="", max_length=120)
    cliente_banco: str = Field(min_length=2, max_length=100)
    cliente_telefono: str = Field(min_length=7, max_length=40)
    cliente_cedula: str = Field(min_length=4, max_length=40)
    cliente_titular: str = Field(min_length=2, max_length=150)


class VentaCrearEntrada(BaseModel):
    sucursal_id: int
    fecha: date | None = None
    cliente_id: int | None = None
    asesor_id: int | None = None
    tecnico_id: int | None = None
    canal_visita: str = Field(default="Tienda", max_length=60)
    origen_venta: OrigenVenta = OrigenVenta.PASILLO
    entrega: str = Field(default="Tienda", max_length=60)
    datos_entrega: dict[str, Any] | None = None
    origen_equipo: str = Field(default="Propio", max_length=60)
    es_factura: bool = False
    numero_control: str = Field(default="", max_length=60)
    recargo_especial: Decimal | None = Field(default=None, ge=0, le=500)
    items: list[ItemVentaEntrada] = Field(min_length=1)
    pagos: list[PagoVentaEntrada] = Field(default_factory=list)
    vuelto_usd: Decimal = Field(default=Decimal("0"), ge=0)
    vuelto_pago_movil: VueltoPagoMovilEntrada | None = None
    queda_con_saldo: bool = False
    numero_orden_cashea: str | None = Field(default=None, max_length=80)
    sin_cargador: bool = False
    motivo_sin_cargador: str = Field(default="", max_length=255)
    nota: str = Field(default="", max_length=1000)
    cotizacion_id: int | None = None


class VentaAnularEntrada(BaseModel):
    motivo: str = Field(min_length=3, max_length=500)


class DevolucionCrearEntrada(BaseModel):
    venta_original_id: int
    equipo_id: int | None = None
    articulo_id: int | None = None
    cantidad: int = Field(default=1, gt=0)
    motivo: str = Field(min_length=3, max_length=255)
    estado_reingreso: EstadoReingresoNC = EstadoReingresoNC.POR_PREPARAR


class PagoConfirmarEntrada(BaseModel):
    aprobado: bool
    nota: str = Field(default="", max_length=300)


class AbonoPagoItem(BaseModel):
    instrumento_id: int
    monto_moneda_origen: Decimal = Field(gt=0)
    referencia: str = Field(default="", max_length=120)


class AbonoCxcEntrada(BaseModel):
    instrumento_id: int | None = None
    monto_moneda_origen: Decimal | None = Field(default=None, gt=0)
    referencia: str = Field(default="", max_length=120)
    fecha: date | None = None
    pagos: list[AbonoPagoItem] | None = None


class CasheaLiquidarEntrada(BaseModel):
    cuentas_cashea_ids: list[int] = Field(min_length=1)
    instrumento_destino_id: int
    fecha_pago: date
    comision_usd: Decimal = Field(default=Decimal("0"), ge=0)
    impuestos_usd: Decimal = Field(default=Decimal("0"), ge=0)
    referencia: str = Field(default="", max_length=120)


class CruceManualEntrada(BaseModel):
    pago_id: int
    extracto_id: int


class CierreMensualEntrada(BaseModel):
    anio: int = Field(ge=2020, le=2100)
    mes: int = Field(ge=1, le=12)


class LiquidacionCrearEntrada(BaseModel):
    personal_id: int
    venta_ids: list[int] = Field(min_length=1)
    fecha_inicio: date
    fecha_fin: date
    instrumento_pago_id: int | None = None
    metodo_pago: str = Field(default="", max_length=40)
    tasa_bcv_aplicada: Decimal | None = Field(default=None, gt=0)
    referencia: str = Field(default="", max_length=120)
    observaciones: str = Field(default="", max_length=500)


class LiquidacionAnularEntrada(BaseModel):
    motivo: str = Field(min_length=3, max_length=500)
