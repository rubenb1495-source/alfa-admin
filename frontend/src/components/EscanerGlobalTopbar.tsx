"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useRouter } from "next/navigation";
import {
  AlertCircle,
  Boxes,
  QrCode,
  RefreshCw,
  ScanBarcode,
  ShoppingCart,
  Smartphone,
  X,
} from "lucide-react";
import {
  EVENTO_ABRIR_MODAL_ESCANER,
  emitirEscaneoMovil,
} from "@/lib/escanerBus";
import { usarSesion } from "@/contexto/SesionContexto";
import { tienePermisoModulo } from "@/lib/permisos";
import { ErrorApi, solicitarApi } from "@/servicios/api";

const CLAVE_ESCANER_ACTIVO = "Alfa_escaner_pc_activo";

interface SesionEscanerPermanente {
  codigo: string;
  url_vincular: string;
  qr_svg: string;
  ultimo_evento_id: number;
  ultimo_serial: string;
}

export default function EscanerGlobalTopbar() {
  const router = useRouter();
  const { usuario } = usarSesion();
  const puedeVentas = tienePermisoModulo(
    usuario?.permisos_efectivos,
    "ventas_pos",
    usuario?.rol !== "TECNICO" && usuario?.rol !== "LOGISTICA"
  );
  const puedeTaller = tienePermisoModulo(
    usuario?.permisos_efectivos,
    "taller_preparaciones",
    usuario?.rol === "TECNICO" || usuario?.rol === "DIRECCION" || usuario?.rol === "ADMINISTRACION"
  );
  const [sesion, setSesion] = useState<SesionEscanerPermanente | null>(null);
  const [activo, setActivo] = useState<boolean>(false);
  const [modalAbierto, setModalAbierto] = useState(false);
  const [cargando, setCargando] = useState(false);
  const [errorModal, setErrorModal] = useState<string | null>(null);
  const [montado, setMontado] = useState(false);
  const [serialPendienteToast, setSerialPendienteToast] = useState<string | null>(
    null
  );
  const ultimoEventoRef = useRef<number>(0);
  const sesionRef = useRef<SesionEscanerPermanente | null>(null);
  sesionRef.current = sesion;

  useEffect(() => {
    setMontado(true);
  }, []);

  const cargarSesion = useCallback(async (regenerar = false) => {
    setCargando(true);
    setErrorModal(null);
    try {
      const ruta = regenerar
        ? "/api/ventas/escaner-sesion?regenerar=true"
        : "/api/ventas/escaner-sesion/mi-sesion";
      const resp = await solicitarApi<SesionEscanerPermanente>(ruta, {
        method: regenerar ? "POST" : "GET",
      });
      ultimoEventoRef.current = resp.ultimo_evento_id || 0;
      setSesion(resp);
      setActivo(true);
      if (typeof window !== "undefined") {
        window.localStorage.setItem(CLAVE_ESCANER_ACTIVO, "1");
      }
    } catch (err) {
      setErrorModal(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo obtener la sesión del escáner. Intenta nuevamente."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  // Reconexión automática UNA SOLA VEZ al montar si el usuario ya había vinculado su móvil
  useEffect(() => {
    if (typeof window === "undefined") return;
    if (window.localStorage.getItem(CLAVE_ESCANER_ACTIVO) === "1") {
      void cargarSesion(false);
    }
  }, [cargarSesion]);

  // Listener global para abrir el modal desde cualquier pantalla (sin bucle)
  useEffect(() => {
    if (typeof window === "undefined") return;
    const abrir = () => {
      setModalAbierto(true);
      if (!sesionRef.current) void cargarSesion(false);
    };
    window.addEventListener(EVENTO_ABRIR_MODAL_ESCANER, abrir);
    return () => window.removeEventListener(EVENTO_ABRIR_MODAL_ESCANER, abrir);
  }, [cargarSesion]);

  // Escucha global en tiempo real mientras esté activo en esta PC
  useEffect(() => {
    if (!activo || !sesion?.codigo) return;
    const intervalo = setInterval(async () => {
      if (typeof document !== "undefined" && document.hidden) return;
      try {
        const est = await solicitarApi<{
          codigo: string;
          ultimo_evento_id: number;
          ultimo_serial: string;
        }>(`/api/ventas/escaner-sesion/${sesion.codigo}/estado`);
        if (
          est.ultimo_evento_id > ultimoEventoRef.current &&
          est.ultimo_serial
        ) {
          ultimoEventoRef.current = est.ultimo_evento_id;
          setModalAbierto(false);
          const codigoRecibido = est.ultimo_serial.trim().toUpperCase();
          const consumido = emitirEscaneoMovil(codigoRecibido);
          if (!consumido) {
            const llenado = (() => {
              if (typeof document === "undefined") return false;
              const esInputBuscable = (el: Element | null): el is HTMLInputElement => {
                if (!(el instanceof HTMLInputElement)) return false;
                if (el.disabled || el.readOnly) return false;
                const tipo = (el.type || "text").toLowerCase();
                if (!["text", "search"].includes(tipo)) return false;
                const rect = el.getBoundingClientRect();
                return rect.width > 0 && rect.height > 0;
              };
              let objetivo: HTMLInputElement | null = null;
              if (esInputBuscable(document.activeElement)) {
                objetivo = document.activeElement;
              } else {
                const raiz = document.querySelector("main") || document.body;
                const candidatos = Array.from(raiz.querySelectorAll("input"));
                const regexBuscador =
                  /buscar|serial|sku|c[oó]digo|componente|accesorio|modelo|equipo|producto|art[ií]culo/i;
                objetivo =
                  candidatos.find(
                    (el) =>
                      esInputBuscable(el) &&
                      (el.type === "search" ||
                        regexBuscador.test(el.placeholder || "") ||
                        regexBuscador.test(el.getAttribute("aria-label") || ""))
                  ) || null;
              }
              if (!objetivo) return false;
              const setter = Object.getOwnPropertyDescriptor(
                window.HTMLInputElement.prototype,
                "value"
              )?.set;
              if (setter) {
                setter.call(objetivo, codigoRecibido);
              } else {
                objetivo.value = codigoRecibido;
              }
              objetivo.dispatchEvent(new Event("input", { bubbles: true }));
              objetivo.dispatchEvent(new Event("change", { bubbles: true }));
              objetivo.focus();
              return true;
            })();
            if (!llenado) {
              setSerialPendienteToast(codigoRecibido);
            }
          }
        }
      } catch {
        // Ignorar micro-cortes
      }
    }, 1800);
    return () => clearInterval(intervalo);
  }, [activo, sesion?.codigo]);

  const toggleActivo = () => {
    const nuevo = !activo;
    setActivo(nuevo);
    if (typeof window !== "undefined") {
      if (nuevo) window.localStorage.setItem(CLAVE_ESCANER_ACTIVO, "1");
      else window.localStorage.removeItem(CLAVE_ESCANER_ACTIVO);
    }
    if (nuevo && !sesion) {
      void cargarSesion(false);
    }
  };

  return (
    <div className="inline-flex items-center gap-1.5">
      <button
        type="button"
        onClick={() =>
          router.push(
            sesion?.codigo
              ? `/escaner?sesion=${encodeURIComponent(sesion.codigo)}`
              : "/escaner"
          )
        }
        title="Abrir el escáner QR con cámara directamente en este dispositivo"
        className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold transition-colors cursor-pointer"
      >
        <ScanBarcode className="w-3.5 h-3.5" />
        <span className="hidden sm:inline">Abrir Escáner</span>
      </button>
      <button
        type="button"
        onClick={() => {
          setModalAbierto(true);
          if (!sesion) void cargarSesion(false);
        }}
        title={
          activo && sesion
            ? `Escáner móvil permanente activo (${sesion.codigo}) · Funciona en todos los módulos`
            : "Vincular tu móvil como escáner QR permanente"
        }
        className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-xs font-bold transition-colors cursor-pointer ${
          activo && sesion
            ? "bg-emerald-50 border-emerald-300 text-emerald-800 hover:bg-emerald-100"
            : "bg-white/80 border-gray-200/80 text-gray-700 hover:border-[#003566]/50 hover:text-[#003566]"
        }`}
      >
        {activo && sesion ? (
          <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
        ) : (
          <QrCode className="w-3.5 h-3.5 text-[#003566]" />
        )}
        <span className="hidden md:inline">
          {activo && sesion ? `Escáner (${sesion.codigo})` : "Vincular Móvil"}
        </span>
      </button>

      {/* Toast flotante en portal (fuera del header con backdrop-blur) */}
      {montado &&
        serialPendienteToast &&
        createPortal(
          <div className="fixed bottom-5 right-5 z-[9998] max-w-sm w-[calc(100vw-2rem)] bg-white rounded-2xl border-2 border-[#003566] shadow-2xl p-4 space-y-3">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2">
                <ScanBarcode className="w-5 h-5 text-[#003566] shrink-0" />
                <div>
                  <p className="text-[11px] font-bold uppercase text-neutral-500">
                    Serial recibido desde móvil
                  </p>
                  <p className="font-mono text-sm font-black text-[#001D3D]">
                    {serialPendienteToast}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setSerialPendienteToast(null)}
                className="p-1 rounded-lg text-neutral-400 hover:bg-neutral-100 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {puedeVentas && (
                <button
                  type="button"
                  onClick={() => {
                    const sn = serialPendienteToast;
                    setSerialPendienteToast(null);
                    router.push(`/dashboard/ventas/nueva?serial=${encodeURIComponent(sn)}`);
                  }}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-[#003566] text-white text-xs font-bold cursor-pointer"
                >
                  <ShoppingCart className="w-3.5 h-3.5" />
                  Cargar en Ventas
                </button>
              )}
              {puedeTaller && (
                <button
                  type="button"
                  onClick={() => {
                    const sn = serialPendienteToast;
                    setSerialPendienteToast(null);
                    router.push(`/dashboard/taller/preparaciones?serial=${encodeURIComponent(sn)}`);
                  }}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-[#001D3D] text-white text-xs font-bold cursor-pointer"
                >
                  Preparaciones
                </button>
              )}
              <button
                type="button"
                onClick={() => {
                  const sn = serialPendienteToast;
                  setSerialPendienteToast(null);
                  router.push(`/dashboard/logistica/inventario?serial=${encodeURIComponent(sn)}`);
                }}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-neutral-300 bg-[#F6F6F6] text-[#001D3D] text-xs font-bold cursor-pointer"
              >
                <Boxes className="w-3.5 h-3.5" />
                Inventario
              </button>
              <button
                type="button"
                onClick={() => {
                  const sn = serialPendienteToast;
                  setSerialPendienteToast(null);
                  router.push(`/dashboard/logistica/trazabilidad?serial=${encodeURIComponent(sn)}`);
                }}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-neutral-300 bg-white text-[#001D3D] text-xs font-bold cursor-pointer"
              >
                Trazabilidad
              </button>
            </div>
          </div>,
          document.body
        )}

      {/* Modal global del Escáner QR permanente en portal centrado sobre toda la pantalla */}
      {montado &&
        modalAbierto &&
        createPortal(
          <div
            className="fixed inset-0 z-[9999] bg-black/55 backdrop-blur-xs flex items-center justify-center p-4"
            onClick={(e) => {
              if (e.target === e.currentTarget) setModalAbierto(false);
            }}
          >
            <div className="bg-white rounded-2xl max-w-md w-full max-h-[90vh] overflow-y-auto p-6 shadow-2xl border border-neutral-200 space-y-4">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h3 className="text-base font-black text-[#001D3D] flex items-center gap-2">
                    <Smartphone className="w-5 h-5 text-[#003566]" />
                    Escáner QR Permanente (Móvil → Windows)
                  </h3>
                  <p className="text-xs text-neutral-500 mt-0.5">
                    Vincula tu teléfono <strong>una sola vez</strong> y úsalo en Ventas, Recepción, Inventario, Preparaciones y Trazabilidad.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setModalAbierto(false)}
                  className="p-1.5 rounded-lg text-neutral-400 hover:bg-neutral-100 cursor-pointer"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>

              {errorModal && (
                <div className="flex items-center gap-2 p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
                  <AlertCircle className="w-4 h-4 shrink-0" />
                  <span>{errorModal}</span>
                </div>
              )}

              {cargando ? (
                <div className="h-52 rounded-2xl bg-neutral-100 animate-pulse" />
              ) : sesion ? (
                <div className="flex flex-col items-center justify-center p-4 rounded-2xl bg-[#F6F6F6] border border-neutral-200 space-y-2">
                  <div className="bg-white p-3 rounded-xl border border-neutral-200 shadow-xs">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(
                        sesion.qr_svg.slice(Math.max(0, sesion.qr_svg.indexOf("<svg")))
                      )}`}
                      alt={`QR vinculación ${sesion.codigo}`}
                      className="w-48 h-48 block"
                    />
                  </div>
                  <span className="font-mono text-xs font-black text-[#001D3D] tracking-wider">
                    TU CÓDIGO PERMANENTE: {sesion.codigo}
                  </span>
                </div>
              ) : (
                <div className="p-6 text-center rounded-2xl bg-[#F6F6F6] border border-neutral-200 space-y-2">
                  <p className="text-xs text-neutral-600">
                    No se pudo cargar el código QR.
                  </p>
                  <button
                    type="button"
                    onClick={() => void cargarSesion(false)}
                    className="px-3.5 py-1.5 rounded-xl bg-[#003566] text-white text-xs font-bold cursor-pointer"
                  >
                    Reintentar
                  </button>
                </div>
              )}

              <div className="rounded-xl bg-emerald-50/70 border border-emerald-200 p-3 text-xs text-emerald-950 space-y-1">
                <p className="font-bold">Cómo dejarlo instalado en tu móvil:</p>
                <ol className="list-decimal list-inside space-y-0.5 text-[11px]">
                  <li>Escanea este QR con la cámara de tu teléfono.</li>
                  <li>
                    En el navegador del teléfono toca <strong>&quot;Agregar a pantalla de inicio&quot;</strong> para tener el ícono siempre a mano.
                  </li>
                  <li>
                    Tu PC recordará esta vinculación automáticamente cada vez que abras Alfa.
                  </li>
                </ol>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={toggleActivo}
                    className={`px-3 py-1.5 rounded-xl text-xs font-bold cursor-pointer border ${
                      activo
                        ? "bg-emerald-100 border-emerald-300 text-emerald-800"
                        : "bg-neutral-100 border-neutral-300 text-neutral-600"
                    }`}
                  >
                    {activo ? "Escucha activa en esta PC" : "Escucha pausada"}
                  </button>
                  <button
                    type="button"
                    onClick={() => void cargarSesion(true)}
                    disabled={cargando}
                    title="Generar un código nuevo para desvincular teléfonos anteriores"
                    className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl border border-neutral-200 text-xs font-semibold text-neutral-600 hover:bg-neutral-100 cursor-pointer"
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                    Regenerar
                  </button>
                </div>
                <button
                  type="button"
                  onClick={() => setModalAbierto(false)}
                  className="px-4 py-2 rounded-xl bg-[#001D3D] text-white text-xs font-bold cursor-pointer"
                >
                  Listo
                </button>
              </div>
            </div>
          </div>,
          document.body
        )}
    </div>
  );
}

