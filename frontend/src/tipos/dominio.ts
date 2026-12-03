export type RolUsuario =
  | "DIRECCION"
  | "ADMINISTRACION"
  | "DIRECTOR"
  | "LIDER_VENTAS"
  | "LOGISTICA"
  | "LIDER"
  | "ENCARGADO_TIENDA"
  | "ASESORA"
  | "TECNICO"
  | "OTRO";

export type ModalidadPersonal = "PRESENCIAL" | "ONLINE";

export type EstadoSucursal = "ACTIVA" | "CERRADA";

export type TipoArticulo = "EQUIPO" | "COMPONENTE" | "ACCESORIO" | "SERVICIO";

export type OrigenTasa = "AUTOMATICO" | "MANUAL";

export interface Sucursal {
  id: number;
  nombre: string;
  direccion: string;
  estado: EstadoSucursal;
  fecha_cierre: string | null;
}

export interface Usuario {
  id: number;
  nombre: string;
  usuario?: string | null;
  correo: string | null;
  rol: RolUsuario;
  modalidad?: ModalidadPersonal;
  telefono?: string;
  cedula?: string;
  tiene_acceso?: boolean;
  debe_cambiar_clave?: boolean;
  intentos_fallidos?: number;
  cuenta_bloqueada?: boolean;
  fecha_bloqueo?: string | null;
  activo: boolean;
  motivo_estado: string | null;
  creado_en: string;
  sucursal: Sucursal | null;
  equipo_venta_id?: number | null;
  meta_mensual_usd?: number;
  permisos?: string[];
  permisos_efectivos?: string[];
  es_permisos_personalizados?: boolean;
}

export interface RespuestaLogin {
  token: string;
  debe_cambiar_clave?: boolean;
  usuario: Usuario;
}

export interface TasaHoy {
  fecha: string;
  fecha_operacion?: string | null;
  fecha_valor_bcv?: string | null;
  es_fin_de_semana?: boolean;
  etiqueta_vigencia_bcv?: string | null;
  requiere_verificacion_bcv?: boolean;
  permite_bolivares: boolean;
  alerta: string | null;
  tasa_bcv: number | null;
  tasa_usdt: number | null;
  recargo_porcentaje: number | null;
  porcentaje_recargo?: number | null;
  recargo_confirmado: boolean;
  fuente_tasa?: "API_VIVO" | "RESPALDO_MANUAL" | "MANUAL" | string;
  ultimo_recargo_usado?: number | null;
  brecha_porcentaje: number | null;
  origen: OrigenTasa | null;
  nota: string;
  actualizado_por?: string | null;
  actualizado_en: string | null;
}

export interface TasaDiaria {
  id: number;
  fecha: string;
  fecha_operacion?: string | null;
  fecha_valor_bcv?: string | null;
  es_fin_de_semana?: boolean;
  etiqueta_vigencia_bcv?: string | null;
  tasa_bcv: number;
  tasa_usdt: number;
  recargo_porcentaje: number;
  brecha_porcentaje: number;
  origen: OrigenTasa;
  nota: string;
  publicado_por: string | null;
  actualizado_en: string;
}

export interface TasasPaginadas {
  elementos: TasaDiaria[];
  total: number;
  pagina: number;
  por_pagina: number;
}

export interface ArticuloCatalogo {
  id: number;
  sku: string;
  descripcion: string;
  tipo: TipoArticulo;
  categoria: string;
  activo: boolean;
  precio_promo_usd: number;
  precio_regular_fijo_usd: number | null;
  precio_regular_usd: number;
  precio_regular_bs: number | null;
  fecha_vigencia: string | null;
  creado_en: string;
  costo_referencia_usd?: number | null;
}

export interface CatalogoPaginado {
  elementos: ArticuloCatalogo[];
  total: number;
  pagina: number;
  por_pagina: number;
  recargo_aplicado_porcentaje: number;
  tasa_bcv_aplicada: number | null;
}

export interface PrecioHistorial {
  id: number;
  precio_promo_usd: number;
  precio_regular_fijo_usd: number | null;
  fecha_vigencia: string;
  creado_por: string | null;
  creado_en: string;
  costo_referencia_usd?: number | null;
}
