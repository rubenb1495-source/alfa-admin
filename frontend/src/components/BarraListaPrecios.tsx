"use client";

import React, { useEffect, useState } from "react";
import { Check, Copy, FileDown, Loader2 } from "lucide-react";
import {
  copiarTextoPortapapeles,
  formatearWhatsAppListaPrecios,
} from "@/lib/whatsapp";
import {
  descargarPdfApi,
  esRolAdministrativo,
  solicitarApi,
} from "@/servicios/api";
import { usarSesion } from "@/contexto/SesionContexto";
import type { Sucursal } from "@/tipos/dominio";
import type {
  AsesoraContactoLista,
  ListaPreciosRespuesta,
  TipoPrecioLista,
} from "@/tipos/operaciones";

interface BarraListaPreciosProps {
  sucursalInicialId?: string;
  categoria?: string;
}

export default function BarraListaPrecios({
  sucursalInicialId = "",
  categoria = "",
}: BarraListaPreciosProps) {
  const { usuario } = usarSesion();
  const puedeElegirAsesora = Boolean(
    usuario && (esRolAdministrativo(usuario.rol) || usuario.rol === "DIRECTOR")
  );
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [asesoras, setAsesoras] = useState<AsesoraContactoLista[]>([]);
  const [sucursalId, setSucursalId] = useState(sucursalInicialId);
  const [asesoraId, setAsesoraId] = useState("");
  const [tipoPrecio, setTipoPrecio] = useState<TipoPrecioLista>("PROMO");
  const [descargandoPdf, setDescargandoPdf] = useState(false);
  const [copiandoWa, setCopiandoWa] = useState(false);
  const [copiadoOk, setCopiadoOk] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    solicitarApi<Sucursal[]>("/api/sucursales")
      .then((res) => setSucursales(res))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!puedeElegirAsesora) return;
    const qs = sucursalId ? `?sucursal_id=${encodeURIComponent(sucursalId)}` : "";
    solicitarApi<AsesoraContactoLista[]>(`/api/catalogo/asesoras-contacto${qs}`)
      .then((res) => setAsesoras(res))
      .catch(() => setAsesoras([]));
  }, [puedeElegirAsesora, sucursalId]);

  useEffect(() => {
    setSucursalId(sucursalInicialId);
  }, [sucursalInicialId]);

  const construirQuery = () => {
    const params = new URLSearchParams();
    params.set("tipo_precio", tipoPrecio);
    if (sucursalId) params.set("sucursal_id", sucursalId);
    if (categoria.trim()) params.set("categoria", categoria.trim());
    if (puedeElegirAsesora && asesoraId) params.set("asesora_id", asesoraId);
    return `?${params.toString()}`;
  };

  const descargarPdf = async () => {
    setDescargandoPdf(true);
    setErrorMsg(null);
    try {
      const sufijo = tipoPrecio === "REGULAR" ? "Regular" : "Promo";
      await descargarPdfApi(
        `/api/catalogo/lista-precios-pdf${construirQuery()}`,
        `Lista_Precios_Alfa_${sufijo}.pdf`
      );
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Error al descargar el PDF."
      );
    } finally {
      setDescargandoPdf(false);
    }
  };

  const copiarWhatsApp = async () => {
    setCopiandoWa(true);
    setErrorMsg(null);
    try {
      const lista = await solicitarApi<ListaPreciosRespuesta>(
        `/api/catalogo/lista-precios${construirQuery()}`
      );
      const texto = formatearWhatsAppListaPrecios(lista);
      const ok = await copiarTextoPortapapeles(texto);
      if (ok) {
        setCopiadoOk(true);
        setTimeout(() => setCopiadoOk(false), 2500);
      }
    } catch {
      setErrorMsg("No se pudo obtener la lista de precios para WhatsApp.");
    } finally {
      setCopiandoWa(false);
    }
  };

  return (
    <div className="bg-white/75 backdrop-blur-md border border-white/60 shadow-[0_8px_30px_rgb(0,0,0,0.04)] rounded-2xl px-4 py-3 flex flex-wrap items-center justify-between gap-3">
      <div className="min-w-0">
        <p className="text-xs font-semibold uppercase tracking-wide text-alfa-azul">
          Lista de Precios · Equipos Disponibles (LISTO)
        </p>
        <p className="text-xs text-neutral-500">
          Agrupada por Modelo y Características (sin seriales ni costos internos). Elige el tipo de precio:
        </p>
        {errorMsg && (
          <p className="text-xs text-red-600 mt-1 font-medium">{errorMsg}</p>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {/* Selector de Tipo de Precio (Promo o Regular) */}
        <div
          className="inline-flex rounded-xl border border-neutral-200 bg-neutral-100/80 p-0.5"
          role="group"
          aria-label="Tipo de precio de la lista"
        >
          <button
            type="button"
            onClick={() => setTipoPrecio("PROMO")}
            className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
              tipoPrecio === "PROMO"
                ? "bg-alfa-azul text-white shadow-xs"
                : "text-neutral-600 hover:text-alfa-marino"
            }`}
          >
            Precio Promo (USD)
          </button>
          <button
            type="button"
            onClick={() => setTipoPrecio("REGULAR")}
            className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
              tipoPrecio === "REGULAR"
                ? "bg-alfa-marino text-white shadow-xs"
                : "text-neutral-600 hover:text-alfa-marino"
            }`}
          >
            Precio Regular (USD / Bs)
          </button>
        </div>

        <select
          value={sucursalId}
          onChange={(e) => {
            setSucursalId(e.target.value);
            setAsesoraId("");
          }}
          className="rounded-xl border border-neutral-200 bg-white/90 px-3 py-2 text-xs font-medium text-alfa-marino focus:outline-none focus:ring-2 focus:ring-alfa-azul/40"
          aria-label="Sucursal para lista de precios"
        >
          <option value="">Todas las sucursales</option>
          {sucursales.map((s) => (
            <option key={s.id} value={String(s.id)}>
              {s.nombre}
            </option>
          ))}
        </select>

        {puedeElegirAsesora && (
          <select
            value={asesoraId}
            onChange={(e) => setAsesoraId(e.target.value)}
            className="rounded-xl border border-neutral-200 bg-white/90 px-3 py-2 text-xs font-medium text-alfa-marino focus:outline-none focus:ring-2 focus:ring-alfa-azul/40"
            aria-label="Asesora de contacto para lista de precios"
          >
            <option value="">Asesora: Todas / Sede</option>
            {asesoras.map((a) => (
              <option key={a.id} value={String(a.id)}>
                {a.nombre} ({a.telefono})
              </option>
            ))}
          </select>
        )}

        <button
          type="button"
          onClick={descargarPdf}
          disabled={descargandoPdf}
          className="inline-flex items-center gap-1.5 rounded-xl bg-alfa-azul hover:bg-alfa-azul-hover text-white px-3.5 py-2 text-xs font-semibold transition-colors disabled:opacity-60"
        >
          {descargandoPdf ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <FileDown className="w-3.5 h-3.5" />
          )}
          Descargar Lista de Precios
        </button>

        <button
          type="button"
          onClick={copiarWhatsApp}
          disabled={copiandoWa}
          className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 px-3.5 py-2 text-xs font-semibold transition-colors disabled:opacity-60"
        >
          {copiadoOk ? (
            <Check className="w-3.5 h-3.5 text-emerald-600" />
          ) : copiandoWa ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <Copy className="w-3.5 h-3.5" />
          )}
          {copiadoOk ? "Lista copiada" : "Copiar Lista WhatsApp"}
        </button>
      </div>
    </div>
  );
}
