"use client";

import React, { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  AlertCircle,
  Camera,
  CameraOff,
  CheckCircle2,
  Laptop,
  QrCode,
  Send,
  Smartphone,
  Wrench,
} from "lucide-react";
import { URL_BASE_API } from "@/servicios/api";

const CLAVE_SESION_LOCAL = "Alfa_escaner_sesion_codigo";

interface ResultadoEnvioEscaner {
  ok?: boolean;
  tipo_item?: "EQUIPO" | "ARTICULO" | "DESCONOCIDO" | string;
  serial: string;
  sku?: string;
  encontrado: boolean;
  listo_para_venta: boolean;
  estado: string;
  motivo_bloqueo: string;
  equipo?: {
    marca?: string;
    modelo?: string;
    ubicacion?: string;
    precio_promo_usd?: number;
  } | null;
  articulo?: {
    id?: number;
    sku?: string;
    descripcion?: string;
    tipo?: string;
    categoria?: string;
    precio_promo_usd?: number;
    stock_total?: number;
  } | null;
}

function ContenidoEscanerMovil() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const sesionQuery = (searchParams.get("sesion") || "").trim().toUpperCase();
  const serialQuery = (
    searchParams.get("serial") ||
    searchParams.get("sku") ||
    ""
  ).trim();

  const [codigoSesion, setCodigoSesion] = useState<string>("");
  const [inputCodigoManual, setInputCodigoManual] = useState<string>("");
  const [serialManual, setSerialManual] = useState<string>("");
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [ultimoResultado, setUltimoResultado] =
    useState<ResultadoEnvioEscaner | null>(null);

  // Cámara nativa (BarcodeDetector)
  const [camaraActiva, setCamaraActiva] = useState(false);
  const [soportaDetector, setSoportaDetector] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const timerScanRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const ultimoLeidoRef = useRef<{ valor: string; ts: number }>({
    valor: "",
    ts: 0,
  });
  const serialInicialEnviadoRef = useRef(false);

  useEffect(() => {
    if (typeof window === "undefined") return;
    setSoportaDetector("BarcodeDetector" in window);
    if (sesionQuery) {
      window.localStorage.setItem(CLAVE_SESION_LOCAL, sesionQuery);
      setCodigoSesion(sesionQuery);
    } else {
      const guardada = window.localStorage.getItem(CLAVE_SESION_LOCAL) || "";
      if (guardada) setCodigoSesion(guardada.toUpperCase());
    }
  }, [sesionQuery]);

  const enviarSerialAPc = useCallback(
    async (serialRaw: string, sesionDestino?: string) => {
      const sesion = (sesionDestino || codigoSesion).trim().toUpperCase();
      const limpio = serialRaw.trim();
      if (!limpio) return;
      if (!sesion) {
        setError(
          "Primero vincula este teléfono escaneando el QR desde Ventas en Windows (o ingresa el código SCN-...)."
        );
        return;
      }
      setEnviando(true);
      setError(null);
      try {
        const resp = await fetch(
          `${URL_BASE_API}/api/ventas/escaner-sesion/${encodeURIComponent(sesion)}/enviar`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ serial: limpio }),
          }
        );
        const data = await resp.json().catch(() => null);
        if (!resp.ok) {
          throw new Error(
            data?.detail || "No se pudo enviar el serial a la PC Windows."
          );
        }
        setUltimoResultado(data as ResultadoEnvioEscaner);
        setSerialManual("");
      } catch (err) {
        setError(
          err instanceof Error
            ? err.message
            : "Error de conexión al enviar el serial."
        );
      } finally {
        setEnviando(false);
      }
    },
    [codigoSesion]
  );

  // Si abrió la etiqueta QR con la cámara nativa (?serial=...) y tiene PC vinculada, enviar automáticamente
  useEffect(() => {
    if (!serialQuery || !codigoSesion || serialInicialEnviadoRef.current) return;
    serialInicialEnviadoRef.current = true;
    void enviarSerialAPc(serialQuery, codigoSesion);
  }, [serialQuery, codigoSesion, enviarSerialAPc]);

  const detenerCamara = useCallback(() => {
    if (timerScanRef.current) {
      clearInterval(timerScanRef.current);
      timerScanRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    setCamaraActiva(false);
  }, []);

  useEffect(() => {
    return () => detenerCamara();
  }, [detenerCamara]);

  const iniciarCamara = async () => {
    setError(null);
    if (typeof window === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      setError("Este navegador no permite acceso directo a la cámara.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment" },
        audio: false,
      });
      streamRef.current = stream;
      setCamaraActiva(true);
      setTimeout(() => {
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          void videoRef.current.play();
        }
      }, 100);

      const BarcodeDetectorCtor = (
        window as unknown as {
          BarcodeDetector?: new (opts?: { formats?: string[] }) => {
            detect: (
              source: HTMLVideoElement
            ) => Promise<Array<{ rawValue?: string }>>;
          };
        }
      ).BarcodeDetector;

      if (BarcodeDetectorCtor) {
        const detector = new BarcodeDetectorCtor({
          formats: ["qr_code", "code_128", "code_39"],
        });
        timerScanRef.current = setInterval(async () => {
          if (!videoRef.current || videoRef.current.readyState < 2) return;
          try {
            const encontrados = await detector.detect(videoRef.current);
            const raw = encontrados?.[0]?.rawValue?.trim();
            if (!raw) return;
            const ahora = Date.now();
            if (
              ultimoLeidoRef.current.valor === raw &&
              ahora - ultimoLeidoRef.current.ts < 2500
            ) {
              return;
            }
            ultimoLeidoRef.current = { valor: raw, ts: ahora };
            void enviarSerialAPc(raw);
          } catch {
            // Ignorar frames sin código
          }
        }, 400);
      }
    } catch {
      setError(
        "No se pudo abrir la cámara. Verifica los permisos del navegador o escanea con la cámara nativa del teléfono."
      );
    }
  };

  return (
    <div className="min-h-screen bg-[#F6F6F6] text-[#001D3D] px-4 py-6 flex flex-col items-center">
      <div className="w-full max-w-md space-y-4">
        {/* Cabecera */}
        <div className="bg-white rounded-2xl border border-neutral-200 p-4 shadow-xs flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="w-10 h-10 rounded-xl bg-[#EDF3FA] text-[#003566] flex items-center justify-center">
              <QrCode className="w-5 h-5" />
            </div>
            <div>
              <h1 className="text-base font-black text-[#001D3D]">
                Escáner Móvil Alfa
              </h1>
              <p className="text-xs text-neutral-500">
                Permanente · Funciona en Ventas, Recepción, Inventario, Taller y Trazabilidad
              </p>
            </div>
          </div>
          {codigoSesion && (
            <span className="px-2.5 py-1 rounded-full bg-emerald-100 text-emerald-800 font-mono text-[11px] font-black">
              {codigoSesion}
            </span>
          )}
        </div>

        {/* Estado de vinculación */}
        {codigoSesion ? (
          <div className="bg-emerald-50 border border-emerald-200 rounded-2xl p-3.5 flex items-center justify-between gap-2 text-xs text-emerald-900">
            <div className="flex items-center gap-2">
              <Laptop className="w-4 h-4 text-emerald-700 shrink-0" />
              <span>
                Vinculado a PC Windows (<strong>{codigoSesion}</strong>). Cada QR que escanees se cargará al instante.
              </span>
            </div>
            <button
              type="button"
              onClick={() => {
                window.localStorage.removeItem(CLAVE_SESION_LOCAL);
                setCodigoSesion("");
              }}
              className="text-[11px] font-bold underline text-emerald-800 shrink-0 cursor-pointer"
            >
              Cambiar
            </button>
          </div>
        ) : (
          <div className="bg-white rounded-2xl border border-neutral-200 p-4 space-y-3 shadow-xs">
            <p className="text-xs font-bold text-[#001D3D] flex items-center gap-1.5">
              <Smartphone className="w-4 h-4 text-[#003566]" />
              Vincular con PC Windows
            </p>
            <p className="text-xs text-neutral-600">
              En tu PC abre <strong>Ventas → Nueva Venta</strong> y pulsa{" "}
              <strong>Vincular Móvil (Escáner QR)</strong>, o ingresa aquí el código de sesión:
            </p>
            <div className="flex gap-2">
              <input
                type="text"
                value={inputCodigoManual}
                onChange={(e) => setInputCodigoManual(e.target.value.toUpperCase())}
                placeholder="Ej: SCN-A1B2C3"
                className="flex-1 px-3 py-2 rounded-xl border border-neutral-300 font-mono text-xs font-bold uppercase"
              />
              <button
                type="button"
                onClick={() => {
                  const c = inputCodigoManual.trim().toUpperCase();
                  if (!c) return;
                  window.localStorage.setItem(CLAVE_SESION_LOCAL, c);
                  setCodigoSesion(c);
                  if (serialQuery) void enviarSerialAPc(serialQuery, c);
                }}
                className="px-4 py-2 rounded-xl bg-[#003566] text-white text-xs font-bold cursor-pointer"
              >
                Vincular
              </button>
            </div>
            {serialQuery && (
              <button
                type="button"
                onClick={() =>
                  router.push(
                    `/dashboard/ventas/nueva?serial=${encodeURIComponent(serialQuery)}`
                  )
                }
                className="w-full py-2.5 rounded-xl border border-neutral-300 bg-[#F6F6F6] text-xs font-bold text-[#001D3D] cursor-pointer"
              >
                O abrir {serialQuery} directo en Ventas aquí
              </button>
            )}
          </div>
        )}

        {error && (
          <div className="flex items-center gap-2 p-3.5 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* Resultado del último escaneo */}
        {ultimoResultado && (
          <div
            className={`rounded-2xl p-4 border-2 space-y-2 shadow-xs ${
              ultimoResultado.listo_para_venta
                ? "bg-emerald-50 border-emerald-400 text-emerald-950"
                : "bg-red-50 border-red-400 text-red-950"
            }`}
          >
            <div className="flex items-center gap-2">
              {ultimoResultado.listo_para_venta ? (
                <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" />
              ) : (
                <Wrench className="w-5 h-5 text-red-600 shrink-0" />
              )}
              <p className="text-sm font-black">
                {ultimoResultado.listo_para_venta
                  ? "Enviado a Windows · LISTO para venta"
                  : `NO listo para venta (${ultimoResultado.estado})`}
              </p>
            </div>
            <p className="font-mono text-xs font-bold">
              Serial: {ultimoResultado.serial}
              {ultimoResultado.equipo?.modelo
                ? ` · ${ultimoResultado.equipo.modelo}`
                : ""}
            </p>
            {!ultimoResultado.listo_para_venta && (
              <p className="text-xs font-semibold leading-relaxed">
                {ultimoResultado.motivo_bloqueo}
              </p>
            )}
          </div>
        )}

        {/* Escáner con cámara web + envío manual */}
        {codigoSesion && (
          <div className="bg-white rounded-2xl border border-neutral-200 p-4 space-y-3 shadow-xs">
            <div className="flex items-center justify-between gap-2">
              <p className="text-xs font-black text-[#001D3D]">
                Escanear etiqueta (Serial de equipo o SKU de componente/accesorio)
              </p>
              {soportaDetector && (
                <button
                  type="button"
                  onClick={() =>
                    camaraActiva ? detenerCamara() : void iniciarCamara()
                  }
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-bold cursor-pointer ${
                    camaraActiva
                      ? "bg-red-100 text-red-700"
                      : "bg-[#003566] text-white"
                  }`}
                >
                  {camaraActiva ? (
                    <>
                      <CameraOff className="w-3.5 h-3.5" />
                      Apagar cámara
                    </>
                  ) : (
                    <>
                      <Camera className="w-3.5 h-3.5" />
                      Activar Cámara QR
                    </>
                  )}
                </button>
              )}
            </div>

            {camaraActiva && (
              <div className="relative rounded-xl overflow-hidden bg-black aspect-[4/3]">
                <video
                  ref={videoRef}
                  playsInline
                  muted
                  className="w-full h-full object-cover"
                />
                <div className="absolute inset-0 border-2 border-[#003566]/70 m-8 rounded-xl pointer-events-none" />
              </div>
            )}

            {!soportaDetector && (
              <p className="text-[11px] text-neutral-600 bg-[#F6F6F6] p-2.5 rounded-xl">
                <strong>Tip iPhone / Safari:</strong> ya estás vinculado a Windows. Solo apunta la{" "}
                <strong>cámara normal de tu teléfono</strong> al QR de la etiqueta del equipo y toca el enlace: se enviará automáticamente a tu PC.
              </p>
            )}

            <form
              onSubmit={(e) => {
                e.preventDefault();
                void enviarSerialAPc(serialManual);
              }}
              className="flex gap-2 pt-1"
            >
              <input
                type="text"
                value={serialManual}
                onChange={(e) => setSerialManual(e.target.value.toUpperCase())}
                placeholder="O escribe el serial manual..."
                className="flex-1 px-3 py-2 rounded-xl border border-neutral-300 font-mono text-xs font-bold uppercase"
              />
              <button
                type="submit"
                disabled={enviando || !serialManual.trim()}
                className="inline-flex items-center gap-1 px-3.5 py-2 rounded-xl bg-[#001D3D] disabled:opacity-50 text-white text-xs font-bold cursor-pointer"
              >
                <Send className="w-3.5 h-3.5" />
                Enviar
              </button>
            </form>
          </div>
        )}
      </div>
    </div>
  );
}

export default function PaginaEscanerMovil() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-[#F6F6F6] flex items-center justify-center text-sm text-neutral-500">
          Cargando escáner Alfa...
        </div>
      }
    >
      <ContenidoEscanerMovil />
    </Suspense>
  );
}

