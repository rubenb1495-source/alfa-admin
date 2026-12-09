"use client";

export const EVENTO_ESCANER_SERIAL = "Alfa:escaner-serial";
export const EVENTO_ABRIR_MODAL_ESCANER = "Alfa:abrir-modal-escaner";

export interface DetalleEscaneoSerial {
  serial: string;
  consumido: boolean;
}

/**
 * Emite un serial escaneado desde el móvil hacia el módulo activo en Windows.
 * Retorna true si algún módulo abierto lo procesó directamente.
 */
export function emitirEscaneoMovil(serial: string): boolean {
  if (typeof window === "undefined") return false;
  const limpio = (serial || "").trim().toUpperCase();
  if (!limpio) return false;
  const detalle: DetalleEscaneoSerial = { serial: limpio, consumido: false };
  window.dispatchEvent(
    new CustomEvent<DetalleEscaneoSerial>(EVENTO_ESCANER_SERIAL, {
      detail: detalle,
    })
  );
  return detalle.consumido;
}

/**
 * Suscribe una pantalla/módulo a los escaneos provenientes del móvil vinculado.
 */
export function suscribirEscaneoMovil(
  manejador: (serial: string) => void
): () => void {
  if (typeof window === "undefined") return () => {};
  const listener = (ev: Event) => {
    const custom = ev as CustomEvent<DetalleEscaneoSerial>;
    const sn = custom.detail?.serial;
    if (!sn) return;
    custom.detail.consumido = true;
    manejador(sn);
  };
  window.addEventListener(EVENTO_ESCANER_SERIAL, listener);
  return () => window.removeEventListener(EVENTO_ESCANER_SERIAL, listener);
}

/** Permite a cualquier página (ej. Ventas) abrir el modal global de QR permanente. */
export function abrirModalEscanerGlobal(): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent(EVENTO_ABRIR_MODAL_ESCANER));
}

export function suscribirEscaner(
  manejador: (ev: { serial: string }) => void
): () => void {
  return suscribirEscaneoMovil((serial) => manejador({ serial }));
}

