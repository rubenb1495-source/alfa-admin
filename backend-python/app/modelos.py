from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.base_datos import Base


class EstadoSucursal(str, Enum):
    ACTIVA = "ACTIVA"
    CERRADA = "CERRADA"


class RolUsuario(str, Enum):
    DIRECCION = "DIRECCION"
    ADMINISTRACION = "ADMINISTRACION"
    DIRECTOR = "DIRECTOR"
    LIDER_VENTAS = "LIDER_VENTAS"
    LOGISTICA = "LOGISTICA"
    LIDER = "LIDER"
    ENCARGADO_TIENDA = "ENCARGADO_TIENDA"
    ASESORA = "ASESORA"
    TECNICO = "TECNICO"
    OTRO = "OTRO"


class ModalidadPersonal(str, Enum):
    PRESENCIAL = "PRESENCIAL"
    ONLINE = "ONLINE"


class OrigenTasa(str, Enum):
    AUTOMATICO = "AUTOMATICO"
    MANUAL = "MANUAL"


class TipoArticulo(str, Enum):
    EQUIPO = "EQUIPO"
    COMPONENTE = "COMPONENTE"
    ACCESORIO = "ACCESORIO"
    SERVICIO = "SERVICIO"


class Sucursal(Base):
    __tablename__ = "sucursales"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    nombre: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    direccion: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    estado: Mapped[str] = mapped_column(String(20), default=EstadoSucursal.ACTIVA.value, nullable=False)
    fecha_cierre: Mapped[date | None] = mapped_column(Date, nullable=True)

    usuarios: Mapped[list["Usuario"]] = relationship("Usuario", back_populates="sucursal")


class EquipoVenta(Base):
    __tablename__ = "equipos_venta"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    nombre: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    meta_mensual_usd: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), nullable=False)
    meta_diaria_usd: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), nullable=False)
    activo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    miembros: Mapped[list["Usuario"]] = relationship("Usuario", back_populates="equipo_venta")


class Usuario(Base):
    __tablename__ = "usuarios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    nombre: Mapped[str] = mapped_column(String(150), nullable=False)
    usuario: Mapped[str | None] = mapped_column(String(120), unique=True, index=True, nullable=True)
    correo: Mapped[str | None] = mapped_column(String(180), unique=True, index=True, nullable=True)
    clave_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    rol: Mapped[str] = mapped_column(String(30), nullable=False)
    modalidad: Mapped[str] = mapped_column(String(20), default=ModalidadPersonal.PRESENCIAL.value, nullable=False)
    telefono: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    cedula: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    tiene_acceso: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    debe_cambiar_clave: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    intentos_fallidos: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cuenta_bloqueada: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    fecha_bloqueo: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    google_sub: Mapped[str | None] = mapped_column(String(255), unique=True, index=True, nullable=True)
    ultimo_acceso_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fecha_ingreso: Mapped[date | None] = mapped_column(Date, nullable=True)
    fecha_egreso: Mapped[date | None] = mapped_column(Date, nullable=True)
    horas_jornada_diaria: Mapped[Decimal] = mapped_column(Numeric(4, 2), default=Decimal("8.00"), nullable=False)
    cargo: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    salario_base_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"), nullable=False)
    bono_alimentacion_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"), nullable=False)
    bonos_fijos_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"), nullable=False)
    tipo_contrato: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    cuenta_bancaria_pago: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    categoria_laboral: Mapped[str] = mapped_column(String(40), default="ASESOR", nullable=False)
    esquema_comision: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    porcentaje_comision: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"), nullable=False)
    comision_pasillo_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0.00"), nullable=False)
    comision_leads_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0.00"), nullable=False)
    comision_liderazgo_pct: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0.0000"), nullable=False)
    notas_laborales: Mapped[str] = mapped_column(Text, default="", nullable=False)
    sucursal_id: Mapped[int | None] = mapped_column(ForeignKey("sucursales.id"), nullable=True)
    equipo_venta_id: Mapped[int | None] = mapped_column(ForeignKey("equipos_venta.id"), index=True, nullable=True)
    meta_mensual_usd: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), nullable=False)
    activo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    motivo_estado: Mapped[str | None] = mapped_column(String(255), nullable=True)
    permisos_personalizados: Mapped[list[str] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=True
    )
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    sucursal: Mapped[Sucursal | None] = relationship("Sucursal", back_populates="usuarios")
    equipo_venta: Mapped[EquipoVenta | None] = relationship("EquipoVenta", back_populates="miembros")
    passkeys: Mapped[list["UsuarioPasskey"]] = relationship(
        "UsuarioPasskey", back_populates="usuario", cascade="all, delete-orphan"
    )

    @property
    def permisos_efectivos(self) -> list[str]:
        from app.utils.permisos import obtener_permisos_efectivos

        return obtener_permisos_efectivos(self)

    @property
    def es_permisos_personalizados(self) -> bool:
        from app.utils.permisos import parsear_permisos_personalizados

        return parsear_permisos_personalizados(self.permisos_personalizados) is not None


class UsuarioPasskey(Base):
    __tablename__ = "usuario_passkeys"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"), nullable=False, index=True)
    credential_id: Mapped[str] = mapped_column(String(512), unique=True, index=True, nullable=False)
    public_key: Mapped[str] = mapped_column(String(2048), nullable=False)
    sign_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    nombre_dispositivo: Mapped[str] = mapped_column(String(140), default="Dispositivo", nullable=False)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    ultimo_uso_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    usuario: Mapped[Usuario] = relationship("Usuario", back_populates="passkeys")


class AuthMagicLink(Base):
    __tablename__ = "auth_magic_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(180), index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    expira_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    usado: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class TasaDiaria(Base):
    __tablename__ = "tasas_diarias"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    fecha: Mapped[date] = mapped_column(Date, unique=True, index=True, nullable=False)
    fecha_valor_bcv: Mapped[date | None] = mapped_column(Date, nullable=True)
    tasa_bcv: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    tasa_usdt: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    recargo_porcentaje: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    recargo_confirmado: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    origen: Mapped[str] = mapped_column(String(20), default=OrigenTasa.MANUAL.value, nullable=False)
    fuente_tasa: Mapped[str] = mapped_column(String(30), default="MANUAL", nullable=False)
    publicado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    nota: Mapped[str] = mapped_column(Text, default="", nullable=False)
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    publicado_por: Mapped[Usuario | None] = relationship("Usuario")


class CatalogoArticulo(Base):
    __tablename__ = "catalogo_articulos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    sku: Mapped[str] = mapped_column(String(80), unique=True, index=True, nullable=False)
    descripcion: Mapped[str] = mapped_column(String(255), nullable=False)
    tipo: Mapped[str] = mapped_column(String(20), nullable=False)
    categoria: Mapped[str] = mapped_column(String(100), default="General", nullable=False)
    stock_minimo: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    activo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    precios: Mapped[list["CatalogoPrecio"]] = relationship(
        "CatalogoPrecio",
        back_populates="articulo",
        order_by="desc(CatalogoPrecio.fecha_vigencia), desc(CatalogoPrecio.id)",
    )


class CatalogoPrecio(Base):
    __tablename__ = "catalogo_precios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    articulo_id: Mapped[int] = mapped_column(ForeignKey("catalogo_articulos.id"), index=True, nullable=False)
    precio_promo_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    precio_regular_fijo_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    costo_referencia_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    fecha_vigencia: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    creado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    articulo: Mapped[CatalogoArticulo] = relationship("CatalogoArticulo", back_populates="precios")
    creado_por: Mapped[Usuario | None] = relationship("Usuario")
