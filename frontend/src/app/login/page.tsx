"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { startAuthentication } from "@simplewebauthn/browser";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  Eye,
  EyeOff,
  Fingerprint,
  Loader2,
  Lock,
  Mail,
  ShieldAlert,
  User,
} from "lucide-react";
import LogoAlfa from "@/components/LogoAlfa";
import ModalRecuperarClave from "@/components/ModalRecuperarClave";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, solicitarApi } from "@/servicios/api";
import type { RespuestaLogin } from "@/tipos/dominio";

const GOOGLE_CLIENT_ID = (process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID || "").trim();

interface GoogleCredentialResponse {
  credential?: string;
}

interface GoogleAccountsId {
  initialize: (config: {
    client_id: string;
    callback: (resp: GoogleCredentialResponse) => void;
    auto_select?: boolean;
    cancel_on_tap_outside?: boolean;
  }) => void;
  renderButton: (
    parent: HTMLElement,
    options: {
      theme?: "outline" | "filled_blue" | "filled_black";
      size?: "large" | "medium" | "small";
      text?: "signin_with" | "signup_with" | "continue_with" | "signin";
      shape?: "rectangular" | "pill" | "circle" | "square";
      logo_alignment?: "left" | "center";
      width?: string | number;
      locale?: string;
    }
  ) => void;
}

declare global {
  interface Window {
    google?: {
      accounts?: {
        id?: GoogleAccountsId;
      };
    };
  }
}

export default function PaginaLogin() {
  const {
    usuario,
    cargandoSesion,
    iniciarSesion,
    iniciarSesionGoogle,
    establecerSesionDesdeRespuesta,
  } = usarSesion();
  const router = useRouter();
  const contenedorGoogleRef = useRef<HTMLDivElement | null>(null);
  const [enviandoGoogle, setEnviandoGoogle] = useState(false);
  const [enviandoPasskey, setEnviandoPasskey] = useState(false);

  const [mostrarMagic, setMostrarMagic] = useState(false);
  const [emailMagic, setEmailMagic] = useState("");
  const [enviandoMagic, setEnviandoMagic] = useState(false);
  const [mensajeMagic, setMensajeMagic] = useState<string | null>(null);

  const [nombreUsuario, setNombreUsuario] = useState("");
  const [clave, setClave] = useState("");
  const [mostrarClave, setMostrarClave] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [bloqueado, setBloqueado] = useState(false);
  const [modalRecuperar, setModalRecuperar] = useState(false);

  useEffect(() => {
    if (!cargandoSesion && usuario) {
      router.replace(
        usuario.rol === "DIRECTOR" ? "/dashboard/direccion" : "/dashboard/tasas"
      );
    }
  }, [usuario, cargandoSesion, router]);

  const manejarCredencialGoogle = useCallback(
    async (resp: GoogleCredentialResponse) => {
      const credencial = (resp?.credential || "").trim();
      if (!credencial) {
        setError("No se recibió la credencial de Google. Intenta nuevamente.");
        return;
      }
      setError(null);
      setBloqueado(false);
      setEnviandoGoogle(true);
      try {
        await iniciarSesionGoogle(credencial);
        router.replace("/dashboard/tasas");
      } catch (err) {
        if (err instanceof ErrorApi) {
          if (err.estado === 423) {
            setBloqueado(true);
          }
          setError(err.message);
        } else {
          setError("No se pudo validar el acceso con Google.");
        }
      } finally {
        setEnviandoGoogle(false);
      }
    },
    [iniciarSesionGoogle, router]
  );

  useEffect(() => {
    if (!GOOGLE_CLIENT_ID) return;

    const inicializarBoton = () => {
      const gsi = window.google?.accounts?.id;
      const nodo = contenedorGoogleRef.current;
      if (!gsi || !nodo) return;
      gsi.initialize({
        client_id: GOOGLE_CLIENT_ID,
        callback: (r) => {
          void manejarCredencialGoogle(r);
        },
        auto_select: false,
        cancel_on_tap_outside: true,
      });
      nodo.innerHTML = "";
      gsi.renderButton(nodo, {
        theme: "outline",
        size: "large",
        text: "continue_with",
        shape: "rectangular",
        logo_alignment: "left",
        width: 340,
        locale: "es",
      });
    };

    if (window.google?.accounts?.id) {
      inicializarBoton();
      return;
    }

    const existente = document.querySelector<HTMLScriptElement>(
      'script[src="https://accounts.google.com/gsi/client"]'
    );
    if (existente) {
      existente.addEventListener("load", inicializarBoton);
      return () => existente.removeEventListener("load", inicializarBoton);
    }

    const script = document.createElement("script");
    script.src = "https://accounts.google.com/gsi/client";
    script.async = true;
    script.defer = true;
    script.onload = inicializarBoton;
    document.head.appendChild(script);
    return () => {
      script.onload = null;
    };
  }, [manejarCredencialGoogle]);

  const manejarAccesoPasskey = async () => {
    setError(null);
    setBloqueado(false);
    setEnviandoPasskey(true);
    try {
      const { options, challenge_token } = await solicitarApi<{
        options: Parameters<typeof startAuthentication>[0]["optionsJSON"];
        challenge_token: string;
      }>("/api/auth/passkey/login/options", {
        method: "POST",
        body: JSON.stringify({
          email: nombreUsuario.includes("@") ? nombreUsuario.trim() : undefined,
        }),
      });
      const assertion = await startAuthentication({ optionsJSON: options });
      const resp = await solicitarApi<RespuestaLogin>("/api/auth/passkey/login/verify", {
        method: "POST",
        body: JSON.stringify({ challenge_token, credential: assertion }),
      });
      await establecerSesionDesdeRespuesta(resp);
      router.replace("/dashboard/tasas");
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : err instanceof Error
          ? err.message
          : "No se pudo completar el acceso biométrico con Passkey."
      );
    } finally {
      setEnviandoPasskey(false);
    }
  };

  const manejarSolicitarMagicLink = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!emailMagic.trim()) return;
    setError(null);
    setMensajeMagic(null);
    setEnviandoMagic(true);
    try {
      const resp = await solicitarApi<{ mensaje: string }>("/api/auth/magic-link/solicitar", {
        method: "POST",
        body: JSON.stringify({ email: emailMagic.trim() }),
      });
      setMensajeMagic(resp.mensaje);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo solicitar el enlace mágico."
      );
    } finally {
      setEnviandoMagic(false);
    }
  };

  const manejarEnvio = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setBloqueado(false);

    if (!nombreUsuario.trim() || !clave) {
      setError("Ingresa tu nombre de usuario y tu clave de acceso.");
      return;
    }

    setEnviando(true);
    try {
      await iniciarSesion(nombreUsuario.trim(), clave);
      router.replace("/dashboard/tasas");
    } catch (err) {
      if (err instanceof ErrorApi) {
        if (err.estado === 423) {
          setBloqueado(true);
        }
        setError(err.message);
      } else {
        setError("Ocurrió un error inesperado al iniciar sesión.");
      }
    } finally {
      setEnviando(false);
    }
  };

  return (
    <div className="min-h-screen relative flex items-center justify-center p-4 sm:p-8 overflow-hidden">
      <div
        aria-hidden="true"
        className="pointer-events-none select-none fixed inset-0 flex items-center justify-center opacity-[0.04]"
      >
        <img
          src="/brand/alfa-isotipo.png"
          alt=""
          className="w-[460px] h-[460px] object-contain"
        />
      </div>

      <div className="relative z-10 w-full max-w-md rounded-3xl bg-white/90 backdrop-blur-xl border border-slate-200/80 shadow-xl overflow-hidden">
        <div className="h-1.5 w-full bg-[#003566]" />

        <div className="p-7 sm:p-9 space-y-6">
          <div className="text-center space-y-3">
            <div className="flex justify-center">
              <LogoAlfa variante="horizontal" tema="claro" tamano="lg" />
            </div>
            <div className="space-y-1">
              <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-[#EDF3FA] text-[#003566] text-[11px] font-bold uppercase tracking-wider">
                Sistema Administrativo
              </span>
              <p className="text-xs font-medium text-neutral-500">
                ALFA IMPORTACIONES, C.A. · RIF J-50793794-1
              </p>
            </div>
          </div>

          <form onSubmit={manejarEnvio} className="space-y-4">
            {bloqueado ? (
              <div className="rounded-xl bg-red-600 text-white p-4 space-y-1.5 shadow-sm">
                <div className="flex items-center gap-2 font-bold text-sm">
                  <ShieldAlert className="w-5 h-5 shrink-0" />
                  <span>Acceso Bloqueado por Seguridad</span>
                </div>
                <p className="text-xs text-red-50 leading-relaxed">
                  {error ||
                    "Acceso bloqueado tras 5 intentos fallidos. Se ha notificado al Administrador para su desbloqueo."}
                </p>
              </div>
            ) : error ? (
              <div className="flex items-start gap-2.5 rounded-xl bg-red-50/90 border border-red-200 p-3.5 text-sm text-red-700">
                <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
                <span>{error}</span>
              </div>
            ) : null}

            <div className="space-y-1.5">
              <label
                htmlFor="usuario"
                className="block text-xs font-bold text-[#000814] uppercase tracking-wider"
              >
                Usuario (Nombre)
              </label>
              <div className="relative">
                <User className="w-4 h-4 text-neutral-400 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  id="usuario"
                  type="text"
                  required
                  autoComplete="username"
                  value={nombreUsuario}
                  onChange={(e) => setNombreUsuario(e.target.value)}
                  placeholder="Ej. Carlos Mendoza o Dirección General Alfa"
                  className="w-full pl-10 pr-3.5 py-2.5 rounded-xl border border-neutral-200 bg-white/95 text-sm text-[#000814] placeholder:text-neutral-400"
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="clave"
                className="block text-xs font-bold text-[#000814] uppercase tracking-wider"
              >
                Clave de acceso
              </label>
              <div className="relative">
                <Lock className="w-4 h-4 text-neutral-400 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  id="clave"
                  type={mostrarClave ? "text" : "password"}
                  required
                  autoComplete="current-password"
                  value={clave}
                  onChange={(e) => setClave(e.target.value)}
                  placeholder="••••••••"
                  className="w-full pl-10 pr-10 py-2.5 rounded-xl border border-neutral-200 bg-white/95 text-sm text-[#000814] placeholder:text-neutral-400"
                />
                <button
                  type="button"
                  onClick={() => setMostrarClave((v) => !v)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-neutral-400 hover:text-neutral-700"
                  aria-label="Mostrar u ocultar clave"
                >
                  {mostrarClave ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                </button>
              </div>
            </div>

            <button
              type="submit"
              disabled={enviando}
              className="w-full flex items-center justify-center gap-2 py-3 px-4 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white font-bold text-sm transition-colors shadow-sm disabled:opacity-60 cursor-pointer"
            >
              <span>{enviando ? "Verificando acceso..." : "Ingresar al sistema"}</span>
              <ArrowRight className="w-4 h-4" />
            </button>

            <div className="text-center pt-1">
              <button
                type="button"
                onClick={() => setModalRecuperar(true)}
                className="text-xs font-bold text-[#003566] hover:underline cursor-pointer"
              >
                ¿Olvidaste tu contraseña?
              </button>
            </div>
          </form>

          {/* Acceso rápido sin contraseña: Passkey Biométrico + Google + Magic Link */}
          <div className="space-y-3 pt-1">
            <div className="relative flex items-center justify-center">
              <div className="w-full border-t border-neutral-200" />
              <span className="px-3 bg-white/90 text-[11px] font-semibold text-neutral-400 uppercase tracking-wider shrink-0">
                Acceso sin contraseña
              </span>
              <div className="w-full border-t border-neutral-200" />
            </div>

            <button
              type="button"
              disabled={enviandoPasskey}
              onClick={() => void manejarAccesoPasskey()}
              className="w-full flex items-center justify-center gap-2 py-2.5 px-4 rounded-xl border-2 border-[#003566]/30 bg-[#EDF3FA]/60 hover:bg-[#EDF3FA] text-[#001D3D] font-bold text-xs transition-colors disabled:opacity-60 cursor-pointer"
            >
              {enviandoPasskey ? (
                <Loader2 className="w-4 h-4 animate-spin text-[#003566]" />
              ) : (
                <Fingerprint className="w-4 h-4 text-[#003566]" />
              )}
              <span>
                {enviandoPasskey
                  ? "Verificando biometría..."
                  : "Acceso con Huella / FaceID (Passkey)"}
              </span>
            </button>

            {GOOGLE_CLIENT_ID && (
              <div className="flex flex-col items-center gap-2">
                <div
                  ref={contenedorGoogleRef}
                  className={`flex justify-center w-full min-h-[44px] ${
                    enviandoGoogle ? "opacity-60 pointer-events-none" : ""
                  }`}
                />
                {enviandoGoogle && (
                  <p className="text-xs font-semibold text-[#003566]">
                    Validando cuenta de Google...
                  </p>
                )}
              </div>
            )}

            <div className="text-center pt-1">
              <button
                type="button"
                onClick={() => {
                  setMostrarMagic((v) => !v);
                  setMensajeMagic(null);
                }}
                className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-slate-500 hover:text-[#003566] cursor-pointer"
              >
                <Mail className="w-3.5 h-3.5" />
                Enviar enlace mágico a mi correo
              </button>
            </div>

            {mostrarMagic && (
              <form
                onSubmit={manejarSolicitarMagicLink}
                className="rounded-xl border border-slate-200 bg-slate-50/80 p-3 space-y-2"
              >
                <input
                  type="email"
                  required
                  value={emailMagic}
                  onChange={(e) => setEmailMagic(e.target.value)}
                  placeholder="Tu correo autorizado..."
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-[#000814]"
                />
                <button
                  type="submit"
                  disabled={enviandoMagic}
                  className="w-full rounded-lg bg-[#003566] hover:bg-[#001D3D] disabled:opacity-60 py-2 text-xs font-bold text-white cursor-pointer"
                >
                  {enviandoMagic ? "Enviando..." : "Enviar enlace (válido 5 min)"}
                </button>
                {mensajeMagic && (
                  <div className="flex items-start gap-1.5 rounded-lg bg-emerald-50 border border-emerald-200 p-2 text-[11px] font-semibold text-emerald-700">
                    <CheckCircle2 className="w-3.5 h-3.5 mt-0.5 shrink-0" />
                    <span>{mensajeMagic}</span>
                  </div>
                )}
              </form>
            )}
          </div>
        </div>
      </div>

      <ModalRecuperarClave
        abierto={modalRecuperar}
        alCerrar={() => setModalRecuperar(false)}
        colorPrimario="#003566"
        colorHover="#001D3D"
      />
    </div>
  );
}
