from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.modelos import EstadoSucursal, ModalidadPersonal, OrigenTasa, RolUsuario, TipoArticulo


def normalizar_sku(valor: str) -> str:
    """Normaliza SKU: elimina espacios extremos, convierte a MAYÚSCULAS y reemplaza espacios internos por guiones."""
    limpio = re.sub(r"\s+", "-", valor.strip()).upper()
    if not limpio:
        raise ValueError("El SKU no puede estar vacío.")
    return limpio


# ---------------- Sucursales ----------------

class SucursalSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nombre: str
    direccion: str
    estado: EstadoSucursal
    fecha_cierre: date | None = None


# ---------------- Autenticación y Usuarios ----------------

class LoginEntrada(BaseModel):
    usuario: str | None = Field(default=None, max_length=180)
    correo: str | None = Field(default=None, max_length=180)
    email: str | None = Field(default=None, max_length=180)
    clave: str | None = Field(default=None, max_length=128)
    password: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def validar_credenciales(self) -> "LoginEntrada":
        ident = (self.usuario or self.correo or self.email or "").strip()
        pwd = self.clave if self.clave is not None else (self.password or "")
        if not ident:
            raise ValueError("Ingresa tu nombre de usuario.")
        if not pwd:
            raise ValueError("Ingresa tu clave de acceso.")
        self.usuario = ident
        self.clave = pwd
        return self


class UsuarioSalida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nombre: str
    usuario: str | None = None
    correo: str | None = None
    rol: RolUsuario
    modalidad: str = ModalidadPersonal.PRESENCIAL.value
    telefono: str = ""
    cedula: str = ""
    tiene_acceso: bool = True
    debe_cambiar_clave: bool = False
    intentos_fallidos: int = 0
    cuenta_bloqueada: bool = False
    fecha_bloqueo: datetime | None = None
    cargo: str = ""
    salario_base_usd: Decimal = Decimal("0")
    bono_alimentacion_usd: Decimal = Decimal("0")
    bonos_fijos_usd: Decimal = Decimal("0")
    comision_pasillo_pct: Decimal = Decimal("0")
    comision_leads_pct: Decimal = Decimal("0")
    comision_liderazgo_pct: Decimal = Decimal("0.0000")
    fecha_ingreso: date | None = None
    fecha_egreso: date | None = None
    horas_jornada_diaria: Decimal = Decimal("8.00")
    activo: bool
    motivo_estado: str | None = None
    ultimo_acceso_en: datetime | None = None
    creado_en: datetime
    sucursal: SucursalSalida | None = None
    equipo_venta_id: int | None = None
    meta_mensual_usd: Decimal = Decimal("0")
    permisos: list[str] = Field(default_factory=list)
    permisos_efectivos: list[str] = Field(default_factory=list)
    es_permisos_personalizados: bool = False


class LoginSalida(BaseModel):
    token: str
    access_token: str | None = None
    token_type: str = "bearer"
    debe_cambiar_clave: bool = False
    usuario: UsuarioSalida


class GoogleLoginEntrada(BaseModel):
    credential: str = Field(min_length=10)


class UsuarioCrearEntrada(BaseModel):
    nombre: str = Field(min_length=2, max_length=150)
    usuario: str | None = Field(default=None, max_length=120)
    rol: RolUsuario
    modalidad: ModalidadPersonal = ModalidadPersonal.PRESENCIAL
    telefono: str = Field(default="", max_length=40)
    cedula: str = Field(default="", max_length=40)
    tiene_acceso: bool | None = None
    debe_cambiar_clave: bool | None = None
    correo: EmailStr | None = None
    clave: str | None = Field(default=None, max_length=128)
    sucursal_id: int | None = None
    equipo_venta_id: int | None = None
    meta_mensual_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    cargo: str = Field(default="", max_length=120)
    salario_base_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    bono_alimentacion_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    bonos_fijos_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    comision_pasillo_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    comision_leads_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    comision_liderazgo_pct: Decimal = Field(default=Decimal("0.0000"), ge=Decimal("0"), le=Decimal("100"))

    @field_validator("usuario", "correo", "clave", mode="before")
    @classmethod
    def vacio_a_none(cls, valor: object) -> object:
        if isinstance(valor, str) and not valor.strip():
            return None
        return valor

    @field_validator("nombre")
    @classmethod
    def limpiar_nombre(cls, valor: str) -> str:
        limpio = " ".join(valor.split())
        if len(limpio) < 2:
            raise ValueError("El nombre debe tener al menos 2 caracteres.")
        return limpio

    @model_validator(mode="after")
    def validar_acceso_sistema(self) -> "UsuarioCrearEntrada":
        acceso = self.tiene_acceso if self.tiene_acceso is not None else bool(self.usuario or self.correo or self.clave)
        self.tiene_acceso = acceso
        if acceso:
            self.usuario = " ".join((self.usuario or self.nombre).split())
            if not self.clave or len(self.clave) < 6:
                raise ValueError("La contraseña (mínimo 6 caracteres) es obligatoria al dar acceso al sistema.")
        else:
            self.usuario = None
            self.correo = None
            self.clave = None
        return self


class UsuarioActualizarEntrada(BaseModel):
    nombre: str = Field(min_length=2, max_length=150)
    usuario: str | None = Field(default=None, max_length=120)
    rol: RolUsuario
    modalidad: ModalidadPersonal = ModalidadPersonal.PRESENCIAL
    telefono: str = Field(default="", max_length=40)
    cedula: str = Field(default="", max_length=40)
    tiene_acceso: bool = False
    correo: EmailStr | None = None
    clave: str | None = Field(default=None, max_length=128)
    sucursal_id: int | None = None
    equipo_venta_id: int | None = None
    meta_mensual_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    cargo: str = Field(default="", max_length=120)
    salario_base_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    bono_alimentacion_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    bonos_fijos_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    comision_pasillo_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    comision_leads_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    comision_liderazgo_pct: Decimal = Field(default=Decimal("0.0000"), ge=Decimal("0"), le=Decimal("100"))

    @field_validator("usuario", "correo", "clave", mode="before")
    @classmethod
    def vacio_a_none(cls, valor: object) -> object:
        if isinstance(valor, str) and not valor.strip():
            return None
        return valor

    @field_validator("nombre")
    @classmethod
    def limpiar_nombre(cls, valor: str) -> str:
        limpio = " ".join(valor.split())
        if len(limpio) < 2:
            raise ValueError("El nombre debe tener al menos 2 caracteres.")
        return limpio

    @model_validator(mode="after")
    def validar_acceso_edicion(self) -> "UsuarioActualizarEntrada":
        if self.tiene_acceso:
            self.usuario = " ".join((self.usuario or self.nombre).split())
            if self.clave is not None and len(self.clave) < 6:
                raise ValueError("La contraseña debe tener al menos 6 caracteres.")
        else:
            self.usuario = None
            self.correo = None
            self.clave = None
        return self


class UsuarioEstadoEntrada(BaseModel):
    activo: bool
    motivo: str = Field(min_length=3, max_length=255)

    @field_validator("motivo")
    @classmethod
    def limpiar_motivo(cls, valor: str) -> str:
        limpio = valor.strip()
        if len(limpio) < 3:
            raise ValueError("Debes indicar un motivo de al menos 3 caracteres.")
        return limpio


# ---------------- Tasas Diarias ----------------

class TasaCrearEntrada(BaseModel):
    fecha: date
    fecha_valor_bcv: date | None = None
    tasa_bcv: Decimal = Field(gt=0)
    tasa_usdt: Decimal = Field(gt=0)
    recargo_porcentaje: Decimal | None = Field(default=None, ge=0, le=500)
    nota: str = Field(default="", max_length=500)


class TasaActualizarHoyEntrada(BaseModel):
    tasa_bcv: Decimal | None = Field(default=None, gt=0)
    tasa_usdt: Decimal | None = Field(default=None, gt=0)
    recargo_porcentaje: Decimal | None = Field(default=None, ge=0, le=500)
    fecha_valor_bcv: date | None = None
    nota: str | None = Field(default=None, max_length=500)


class TasaConfirmarHoyEntrada(BaseModel):
    porcentaje_recargo: Decimal = Field(ge=0, le=500)
    tasa_bcv: Decimal | None = Field(default=None, gt=0)
    tasa_usdt: Decimal | None = Field(default=None, gt=0)
    fecha_valor_bcv: date | None = None
    nota: str | None = Field(default=None, max_length=500)


class TasaSalida(BaseModel):
    id: int
    fecha: date
    fecha_operacion: date | None = None
    fecha_valor_bcv: date | None = None
    es_fin_de_semana: bool = False
    etiqueta_vigencia_bcv: str | None = None
    tasa_bcv: float
    tasa_usdt: float
    recargo_porcentaje: float
    recargo_confirmado: bool = True
    brecha_porcentaje: float
    origen: OrigenTasa
    fuente_tasa: str = "MANUAL"
    nota: str
    publicado_por: str | None = None
    actualizado_en: datetime


class TasaHoySalida(BaseModel):
    fecha: date
    fecha_operacion: date | None = None
    fecha_valor_bcv: date | None = None
    es_fin_de_semana: bool = False
    etiqueta_vigencia_bcv: str | None = None
    requiere_verificacion_bcv: bool = False
    permite_bolivares: bool
    alerta: str | None = None
    tasa_bcv: float | None = None
    tasa_usdt: float | None = None
    recargo_porcentaje: float | None = None
    porcentaje_recargo: float | None = None
    recargo_confirmado: bool = False
    fuente_tasa: str = "RESPALDO_MANUAL"
    ultimo_recargo_usado: float | None = None
    brecha_porcentaje: float | None = None
    origen: OrigenTasa | None = None
    nota: str = ""
    actualizado_por: str | None = None
    actualizado_en: datetime | None = None


class TasasPaginadasSalida(BaseModel):
    elementos: list[TasaSalida]
    total: int
    pagina: int
    por_pagina: int


# ---------------- Catálogo y Precios ----------------

class ArticuloCrearEntrada(BaseModel):
    sku: str | None = Field(default=None, max_length=80)
    descripcion: str = Field(min_length=2, max_length=255)
    tipo: TipoArticulo
    categoria: str = Field(default="General", min_length=1, max_length=100)
    precio_promo_usd: Decimal = Field(ge=0)
    precio_regular_fijo_usd: Decimal | None = Field(default=None, ge=0)
    costo_referencia_usd: Decimal | None = Field(default=None, ge=0)
    fecha_vigencia: date | None = None

    @field_validator("sku", mode="before")
    @classmethod
    def validar_sku(cls, valor: str | None) -> str | None:
        if valor is None:
            return None
        texto = str(valor).strip()
        if not texto:
            return None
        return normalizar_sku(texto)

    @field_validator("descripcion", "categoria")
    @classmethod
    def limpiar_texto(cls, valor: str) -> str:
        return valor.strip()


class PrecioCrearEntrada(BaseModel):
    precio_promo_usd: Decimal = Field(ge=0)
    precio_regular_fijo_usd: Decimal | None = Field(default=None, ge=0)
    costo_referencia_usd: Decimal | None = Field(default=None, ge=0)
    fecha_vigencia: date


class ArticuloEstadoEntrada(BaseModel):
    activo: bool


class PrecioHistorialPublicoSalida(BaseModel):
    id: int
    precio_promo_usd: float
    precio_regular_fijo_usd: float | None = None
    fecha_vigencia: date
    creado_por: str | None = None
    creado_en: datetime


class PrecioHistorialConCostoSalida(PrecioHistorialPublicoSalida):
    costo_referencia_usd: float | None = None


class ArticuloCatalogoPublicoSalida(BaseModel):
    id: int
    sku: str
    descripcion: str
    tipo: TipoArticulo
    categoria: str
    activo: bool
    precio_promo_usd: float
    precio_regular_fijo_usd: float | None = None
    precio_regular_usd: float
    precio_regular_bs: float | None = None
    fecha_vigencia: date | None = None
    creado_en: datetime


class ArticuloCatalogoConCostoSalida(ArticuloCatalogoPublicoSalida):
    costo_referencia_usd: float | None = None


class CatalogoPaginadoPublicoSalida(BaseModel):
    elementos: list[ArticuloCatalogoPublicoSalida]
    total: int
    pagina: int
    por_pagina: int
    recargo_aplicado_porcentaje: float
    tasa_bcv_aplicada: float | None = None


class CatalogoPaginadoConCostoSalida(BaseModel):
    elementos: list[ArticuloCatalogoConCostoSalida]
    total: int
    pagina: int
    por_pagina: int
    recargo_aplicado_porcentaje: float
    tasa_bcv_aplicada: float | None = None
