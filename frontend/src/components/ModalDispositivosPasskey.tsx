"use client";

import React, { useCallback, useEffect, useState } from "react";
import { startRegistration } from "@simplewebauthn/browser";
import {
  AlertCircle,
  CheckCircle2,
  Fingerprint,
  Loader2,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import { ErrorApi, solicitarApi } from "@/servicios/api";

interface DispositivoPasskey {
  id: number;
  nombre_dispositivo: string;
  sign_count: number;
  creado_en: string | null;
  ultimo_uso_en: string | null;
}

interface Props {
  abierto: boolean;
  alCerrar: () => void;
}

export default function ModalDispositivosPasskey({ abierto, alCerrar }: Props) {
  const [dispositivos, setDispositivos] = useState<DispositivoPasskey[]>([]);
  const [cargando, setCargando] = useState(false);
  const [registrando, setRegistrando] = useState(false);
  const [nombreDisp, setNombreDisp] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const lista = await solicitarApi<DispositivoPasskey[]>(
        "/api/auth/passkey/dispositivos"
      );
      setDispositivos(lista);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron cargar tus dispositivos Passkey."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    if (abierto) {
      void cargar();
      setExito(null);
    }
  }, [abierto, cargar]);

  if (!abierto) return null;

  const registrarEsteDispositivo = async () => {
    setError(null);
    setExito(null);
    setRegistrando(true);
    try {
      const { options, challenge_token } = await solicitarApi<{
        options: Parameters<typeof startRegistration>[0]["optionsJSON"];
        challenge_token: string;
      }>("/api/auth/passkey/register/options", { method: "POST" });

      const attResp = await startRegistration({ optionsJSON: options });
      const nombreFinal =
        nombreDisp.trim() ||
        (typeof navigator !== "undefined"
          ? navigator.platform || "Este Dispositivo"
          : "Este Dispositivo");

      const res = await solicitarApi<{ mensaje: string }>(
        "/api/auth/passkey/register/verify",
        {
          method: "POST",
          body: JSON.stringify({
            challenge_token,
            credential: attResp,
            nombre_dispositivo: nombreFinal,
          }),
        }
      );
      setExito(res.mensaje || "Dispositivo Passkey registrado correctamente.");
      setNombreDisp("");
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : err instanceof Error
          ? err.message
          : "No se pudo registrar el Passkey en este dispositivo."
      );
    } finally {
      setRegistrando(false);
    }
  };

  const eliminarDispositivo = async (d: DispositivoPasskey) => {
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{ mensaje: string }>(
        `/api/auth/passkey/dispositivos/${d.id}`,
        { method: "DELETE" }
      );
      setExito(res.mensaje || "Dispositivo revocado.");
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo revocar el dispositivo."
      );
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-xs p-4">
      <div className="w-full max-w-lg rounded-2xl bg-white border border-slate-200 shadow-2xl overflow-hidden">
        <div className="px-5 py-4 bg-[#001D3D] text-white flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Fingerprint className="h-5 w-5 text-sky-300" />
            <div>
              <h3 className="text-sm font-black">Mis Dispositivos Passkey</h3>
              <p className="text-[11px] text-sky-200">
                Acceso biométrico sin contraseña (FaceID, Huella, Windows Hello)
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={alCerrar}
            className="rounded-lg p-1 text-sky-200 hover:bg-white/10 hover:text-white cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="p-5 space-y-4">
          {error && (
            <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-semibold text-red-700">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}
          {exito && (
            <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs font-semibold text-emerald-700">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{exito}</span>
            </div>
          )}

          {/* Registrar nuevo dispositivo */}
          <div className="rounded-xl border border-slate-200 bg-[#EDF3FA]/60 p-3.5 space-y-2.5">
            <label className="block text-[11px] font-bold uppercase text-[#003566]">
              Nombre del dispositivo (ej. iPhone Rubén, Laptop Oficina)
            </label>
            <div className="flex flex-wrap gap-2">
              <input
                type="text"
                value={nombreDisp}
                onChange={(e) => setNombreDisp(e.target.value)}
                placeholder="Ej. Laptop Oficina"
                className="flex-1 min-w-[180px] rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold"
              />
              <button
                type="button"
                disabled={registrando}
                onClick={() => void registrarEsteDispositivo()}
                className="inline-flex items-center gap-1.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] disabled:opacity-60 px-4 py-2 text-xs font-bold text-white cursor-pointer"
              >
                {registrando ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Plus className="h-3.5 w-3.5" />
                )}
                Registrar este dispositivo
              </button>
            </div>
          </div>

          {/* Lista de dispositivos */}
          <div className="space-y-2">
            <h4 className="text-xs font-bold uppercase text-slate-500">
              Dispositivos vinculados ({dispositivos.length})
            </h4>
            {cargando ? (
              <div className="py-6 text-center text-xs text-slate-500 flex items-center justify-center gap-2">
                <Loader2 className="h-4 w-4 animate-spin text-[#003566]" />
                Cargando dispositivos...
              </div>
            ) : dispositivos.length === 0 ? (
              <p className="py-6 text-center text-xs text-slate-500 rounded-xl border border-dashed border-slate-200">
                Aún no tienes dispositivos Passkey registrados.
              </p>
            ) : (
              <div className="divide-y divide-slate-100 rounded-xl border border-slate-200">
                {dispositivos.map((d) => (
                  <div
                    key={d.id}
                    className="px-3.5 py-2.5 flex items-center justify-between gap-2"
                  >
                    <div>
                      <p className="text-xs font-bold text-[#001D3D]">
                        {d.nombre_dispositivo}
                      </p>
                      <p className="text-[10px] text-slate-500">
                        Usos: {d.sign_count} · Último uso:{" "}
                        {d.ultimo_uso_en
                          ? new Date(d.ultimo_uso_en).toLocaleString("es-VE")
                          : "—"}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => void eliminarDispositivo(d)}
                      title="Revocar dispositivo"
                      className="rounded-lg p-1.5 text-slate-400 hover:bg-red-50 hover:text-red-600 cursor-pointer"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
