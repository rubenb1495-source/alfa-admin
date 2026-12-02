"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AlertCircle, CheckCircle2, Loader2, ArrowLeft } from "lucide-react";
import LogoAlfa from "@/components/LogoAlfa";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, solicitarApi } from "@/servicios/api";
import type { RespuestaLogin } from "@/tipos/dominio";

export default function PaginaMagicLink() {
  const router = useRouter();
  const { establecerSesionDesdeRespuesta } = usarSesion();
  const [estado, setEstado] = useState<"validando" | "ok" | "error">("validando");
  const [mensaje, setMensaje] = useState("Validando tu enlace mágico de acceso seguro...");

  useEffect(() => {
    const verificar = async () => {
      if (typeof window === "undefined") return;
      const params = new URLSearchParams(window.location.search);
      const token = (params.get("token") || "").trim();
      if (!token) {
        setEstado("error");
        setMensaje("El enlace mágico está incompleto o no contiene un token válido.");
        return;
      }

      try {
        const resp = await solicitarApi<RespuestaLogin>("/api/auth/magic-link/verificar", {
          method: "POST",
          body: JSON.stringify({ token }),
        });
        await establecerSesionDesdeRespuesta(resp);
        setEstado("ok");
        setMensaje("Acceso verificado correctamente. Redirigiendo al panel...");
        router.replace("/dashboard/tasas");
      } catch (err) {
        setEstado("error");
        setMensaje(
          err instanceof ErrorApi
            ? err.message
            : "El enlace mágico es inválido, ya fue utilizado o ha expirado."
        );
      }
    };
    void verificar();
  }, [establecerSesionDesdeRespuesta, router]);

  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-50 p-4">
      <div className="w-full max-w-md rounded-3xl bg-white border border-slate-200 shadow-xl overflow-hidden">
        <div className="h-1.5 w-full bg-[#003566]" />
        <div className="p-8 text-center space-y-5">
          <div className="flex justify-center">
            <LogoAlfa variante="horizontal" tema="claro" tamano="md" />
          </div>

          {estado === "validando" && (
            <div className="space-y-3 py-4">
              <Loader2 className="h-10 w-10 text-[#003566] animate-spin mx-auto" />
              <p className="text-sm font-bold text-[#001D3D]">{mensaje}</p>
            </div>
          )}

          {estado === "ok" && (
            <div className="space-y-3 py-4">
              <CheckCircle2 className="h-10 w-10 text-emerald-600 mx-auto" />
              <p className="text-sm font-bold text-emerald-800">{mensaje}</p>
            </div>
          )}

          {estado === "error" && (
            <div className="space-y-4 py-2">
              <AlertCircle className="h-10 w-10 text-red-600 mx-auto" />
              <div className="rounded-xl border border-red-200 bg-red-50 p-3.5 text-xs font-semibold text-red-700">
                {mensaje}
              </div>
              <Link
                href="/login"
                className="inline-flex items-center justify-center gap-2 w-full rounded-xl bg-[#003566] hover:bg-[#001D3D] px-4 py-2.5 text-xs font-bold text-white"
              >
                <ArrowLeft className="h-4 w-4" />
                Volver al inicio de sesión
              </Link>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
