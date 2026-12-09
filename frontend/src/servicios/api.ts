import { parsearErrorApi } from "@/lib/apiErrors";
import { notificarCambioLocal } from "@/lib/autoSync";
import type { RolUsuario } from "@/tipos/dominio";

const CLAVE_TOKEN = "Alfa_admin_token";
export const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

export function fechaHoyCaracas(): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Caracas",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

export class ErrorApi extends Error {
  readonly estado: number;
  readonly fieldErrors: Record<string, string>;

  constructor(
    mensaje: string,
    estado: number,
    fieldErrors: Record<string, string> = {}
  ) {
    super(mensaje);
    this.name = "ErrorApi";
    this.estado = estado;
    this.fieldErrors = fieldErrors;
  }
}

export function obtenerToken(): string | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage.getItem(CLAVE_TOKEN);
  } catch {
    return null;
  }
}

export function guardarToken(token: string | null): void {
  if (typeof window === "undefined") return;
  try {
    if (token) {
      window.localStorage.setItem(CLAVE_TOKEN, token);
    } else {
      window.localStorage.removeItem(CLAVE_TOKEN);
    }
  } catch {
    // Ignorar errores de almacenamiento privado
  }
}

export function esRolAdministrativo(rol: RolUsuario): boolean {
  return rol === "DIRECCION" || rol === "ADMINISTRACION";
}

export function puedeGestionarCatalogo(rol: RolUsuario): boolean {
  return (
    rol === "DIRECCION" ||
    rol === "ADMINISTRACION" ||
    rol === "LOGISTICA" ||
    rol === "LIDER"
  );
}

export function puedeVerCostos(rol: RolUsuario): boolean {
  return (
    rol === "DIRECCION" ||
    rol === "ADMINISTRACION" ||
    rol === "DIRECTOR" ||
    rol === "LOGISTICA"
  );
}

export function normalizarSkuCliente(valor: string): string {
  return valor.trim().replace(/\s+/g, "-").toUpperCase();
}

export async function solicitarApi<T>(
  ruta: string,
  opciones: RequestInit = {}
): Promise<T> {
  const token = obtenerToken();
  const cabeceras = new Headers(opciones.headers);
  cabeceras.set("Accept", "application/json");
  if (opciones.body && !cabeceras.has("Content-Type")) {
    cabeceras.set("Content-Type", "application/json");
  }
  if (token) {
    cabeceras.set("Authorization", `Bearer ${token}`);
  }

  const metodo = (opciones.method || "GET").toUpperCase();

  let respuesta: Response;
  try {
    respuesta = await fetch(`${URL_BASE_API}${ruta}`, {
      ...opciones,
      cache: opciones.cache ?? (metodo === "GET" ? "no-store" : undefined),
      headers: cabeceras,
    });
  } catch {
    throw new ErrorApi(
      "No se pudo conectar con el servidor. Verifica que la API de FastAPI esté activa.",
      0
    );
  }

  const cuerpo = await respuesta.json().catch(() => null);

  if (!respuesta.ok) {
    if (respuesta.status === 401) {
      guardarToken(null);
    }
    const { message, fieldErrors } = parsearErrorApi(cuerpo, respuesta.status);
    throw new ErrorApi(message, respuesta.status, fieldErrors);
  }

  if (
    (metodo === "POST" ||
      metodo === "PUT" ||
      metodo === "PATCH" ||
      metodo === "DELETE") &&
    !ruta.startsWith("/api/auth")
  ) {
    notificarCambioLocal(ruta, metodo);
  }

  return cuerpo as T;
}

export async function subirArchivoApi<T>(
  ruta: string,
  formulario: FormData
): Promise<T> {
  const token = obtenerToken();
  const cabeceras = new Headers();
  cabeceras.set("Accept", "application/json");
  if (token) {
    cabeceras.set("Authorization", `Bearer ${token}`);
  }

  let respuesta: Response;
  try {
    respuesta = await fetch(`${URL_BASE_API}${ruta}`, {
      method: "POST",
      headers: cabeceras,
      body: formulario,
    });
  } catch {
    throw new ErrorApi(
      "No se pudo conectar con el servidor para validar el archivo.",
      0
    );
  }

  const cuerpo = await respuesta.json().catch(() => null);
  if (!respuesta.ok) {
    const { message, fieldErrors } = parsearErrorApi(cuerpo, respuesta.status);
    throw new ErrorApi(message, respuesta.status, fieldErrors);
  }
  notificarCambioLocal(ruta, "POST");
  return cuerpo as T;
}

export async function descargarPdfApi(
  ruta: string,
  nombreArchivo: string
): Promise<void> {
  const token = obtenerToken();
  const cabeceras = new Headers();
  if (token) {
    cabeceras.set("Authorization", `Bearer ${token}`);
  }
  const respuesta = await fetch(`${URL_BASE_API}${ruta}`, {
    headers: cabeceras,
  });
  if (!respuesta.ok) {
    throw new ErrorApi("No se pudo descargar el PDF de la Nota de Entrega.", respuesta.status);
  }
  const blob = await respuesta.blob();
  const url = window.URL.createObjectURL(blob);
  const enlace = document.createElement("a");
  enlace.href = url;
  enlace.download = nombreArchivo;
  document.body.appendChild(enlace);
  enlace.click();
  enlace.remove();
  window.URL.revokeObjectURL(url);
}

export async function abrirPdfEnPestanaApi(ruta: string): Promise<void> {
  const token = obtenerToken();
  const cabeceras = new Headers();
  if (token) {
    cabeceras.set("Authorization", `Bearer ${token}`);
  }
  const respuesta = await fetch(`${URL_BASE_API}${ruta}`, {
    headers: cabeceras,
  });
  if (!respuesta.ok) {
    throw new ErrorApi(
      "No se pudo abrir el PDF de la Nota de Entrega.",
      respuesta.status
    );
  }
  const blob = await respuesta.blob();
  const url = window.URL.createObjectURL(blob);
  const ventana = window.open(url, "_blank", "noopener,noreferrer");
  if (!ventana) {
    const enlace = document.createElement("a");
    enlace.href = url;
    enlace.target = "_blank";
    enlace.rel = "noopener noreferrer";
    document.body.appendChild(enlace);
    enlace.click();
    enlace.remove();
  }
  setTimeout(() => window.URL.revokeObjectURL(url), 60000);
}

export function formatearUsd(valor: number | null | undefined): string {
  if (valor === null || valor === undefined || Number.isNaN(valor)) return "—";
  return `$${valor.toLocaleString("es-VE", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export function formatearBs(valor: number | null | undefined): string {
  if (valor === null || valor === undefined || Number.isNaN(valor)) return "—";
  return `Bs ${valor.toLocaleString("es-VE", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export function formatearPorcentaje(valor: number | null | undefined): string {
  if (valor === null || valor === undefined || Number.isNaN(valor)) return "—";
  return `${valor.toLocaleString("es-VE", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}%`;
}

export function esInstrumentoLiquido(inst: {
  nombre?: string | null;
  es_liquido?: boolean;
}): boolean {
  if (inst.es_liquido === false) return false;
  const n = (inst.nombre || "").trim().toLowerCase();
  return (
    !n.includes("cashea") &&
    !n.includes("cuenta por cobrar") &&
    !n.includes("cxc") &&
    !n.includes("equipo como parte de pago")
  );
}

export function extraerMensajeError(err: unknown, fallback = "Ocurrió un error inesperado."): string {
  if (err instanceof ErrorApi) return err.message;
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}
