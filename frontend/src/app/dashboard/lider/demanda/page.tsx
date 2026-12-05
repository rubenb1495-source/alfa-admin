"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowLeft,
  Check,
  CheckCircle2,
  Copy,
  FileSpreadsheet,
  FileText,
  Loader2,
  MessageCircle,
  PackageX,
  Plus,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, obtenerToken, solicitarApi } from "@/servicios/api";

import { usarAutoRefresco } from "@/lib/autoSync";
interface DemandaItem {
  id: number;
  fecha: string | null;
  sucursal: string;
  categoria: string;
  producto_solicitado: string;
  especificaciones_o_nota: string;
  cantidad_solicitada: number;
  medio_contacto: string;
  telefono_cliente: string;
  registrado_por: string;
}

interface ReporteDemandaResp {
  total_solicitudes: number;
  total_unidades: number;
  resumen_medios: Record<string, number>;
  items: Array<{
    ranking: number;
    producto_solicitado: string;
    categoria: string;
    veces_pedido: number;
    unidades_totales: number;
    desglose_medios: Record<string, number>;
    ultima_fecha: string | null;
    sucursales: string[];
    telefonos_interesados: string[];
  }>;
  texto_whatsapp: string;
}

const CATEGORIAS = [
  { value: "LAPTOP", label: "Laptop / Equipo" },
  { value: "IPAD_TABLET", label: "iPad / Tablet" },
  { value: "COMPONENTE", label: "Componente (RAM / SSD / Bat.)" },
  { value: "ACCESORIO", label: "Accesorio / Cargador" },
  { value: "OTRO", label: "Otro" },
];

const MEDIOS = [
  { value: "WHATSAPP", label: "WhatsApp" },
  { value: "PASILLO_TIENDA", label: "Pasillo / Tienda" },
  { value: "INSTAGRAM", label: "Instagram" },
  { value: "TIKTOK", label: "TikTok" },
  { value: "FACEBOOK", label: "Facebook" },
  { value: "LLAMADA", label: "Llamada" },
  { value: "REFERIDO", label: "Referido" },
  { value: "OTRO", label: "Otro" },
];

const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

export default function PaginaDemandaSinStock() {
  const { usuario } = usarSesion();
  const rol = (usuario?.rol || "").toUpperCase();
  const puedeVerReporte = ["DIRECCION", "ADMINISTRACION", "LIDER_VENTAS", "DIRECTOR"].includes(rol);

  const [categoria, setCategoria] = useState("LAPTOP");
  const [producto, setProducto] = useState("");
  const [cantidad, setCantidad] = useState("1");
  const [medio, setMedio] = useState("WHATSAPP");
  const [nota, setNota] = useState("");
  const [telefono, setTelefono] = useState("");
  const [guardando, setGuardando] = useState(false);

  const [sugerencias, setSugerencias] = useState<string[]>([]);
  const [historial, setHistorial] = useState<DemandaItem[]>([]);
  const [reporte, setReporte] = useState<ReporteDemandaResp | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [copiado, setCopiado] = useState(false);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [histResp, repResp] = await Promise.all([
        solicitarApi<{ sugerencias: string[]; items: DemandaItem[] }>("/api/ventas/demanda-sin-stock"),
        puedeVerReporte
          ? solicitarApi<ReporteDemandaResp>("/api/ventas/demanda-sin-stock/reporte").catch(() => null)
          : Promise.resolve(null),
      ]);
      setSugerencias(histResp.sugerencias || []);
      setHistorial(histResp.items || []);
      setReporte(repResp);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo cargar la demanda insatisfecha.");
    } finally {
      setCargando(false);
    }
  }, [puedeVerReporte]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar);

  async function manejarRegistrar(e: React.FormEvent) {
    e.preventDefault();
    if (producto.trim().length < 2) {
      setError("Indica el producto o modelo que solicitó el cliente.");
      return;
    }
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      await solicitarApi("/api/ventas/demanda-sin-stock", {
        method: "POST",
        body: JSON.stringify({
          categoria,
          producto_solicitado: producto.trim(),
          cantidad_solicitada: Math.max(1, Number(cantidad) || 1),
          medio_contacto: medio,
          especificaciones_o_nota: nota.trim(),
          telefono_cliente: telefono.trim(),
        }),
      });
      setExito(`Solicitud registrada: "${producto.trim()}" (${medio}).`);
      setProducto("");
      setCantidad("1");
      setNota("");
      setTelefono("");
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo guardar el registro.");
    } finally {
      setGuardando(false);
    }
  }

  async function descargarArchivo(tipo: "pdf" | "excel") {
    try {
      const token = obtenerToken();
      const resp = await fetch(`${URL_BASE_API}/api/ventas/demanda-sin-stock/reporte/${tipo}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!resp.ok) throw new Error();
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `reporte_demanda_sin_stock.${tipo === "pdf" ? "pdf" : "xlsx"}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      setError(`No se pudo descargar el ${tipo.toUpperCase()}.`);
    }
  }

  function copiarWhatsApp() {
    if (!reporte?.texto_whatsapp) return;
    void navigator.clipboard.writeText(reporte.texto_whatsapp);
    setCopiado(true);
    setTimeout(() => setCopiado(false), 2000);
  }

  const maxVeces = reporte?.items[0]?.veces_pedido || 1;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          {puedeVerReporte && (
            <Link
              href="/dashboard/lider"
              className="mb-1 inline-flex items-center gap-1 text-xs font-bold text-[#003566] hover:underline"
            >
              <ArrowLeft className="h-3.5 w-3.5" /> Volver al Panel del Líder
            </Link>
          )}
          <h1 className="flex items-center gap-2 text-2xl font-black text-[#001D3D]">
            <PackageX className="h-6 w-6 text-amber-600" />
            Demanda Insatisfecha (Productos Pedidos sin Stock)
          </h1>
          <p className="text-xs text-slate-500">
            Registra en 10 segundos lo que piden los clientes cuando no hay stock para guiar las próximas compras e importaciones.
          </p>
        </div>

        {puedeVerReporte && reporte && (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={copiarWhatsApp}
              className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-300 bg-emerald-50 px-3 py-2 text-xs font-bold text-emerald-800 hover:bg-emerald-100 cursor-pointer"
            >
              {copiado ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
              {copiado ? "Copiado" : "Copiar WhatsApp"}
            </button>
            <a
              href={`https://wa.me/?text=${encodeURIComponent(reporte.texto_whatsapp)}`}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-2 text-xs font-bold text-white hover:bg-emerald-700"
            >
              <MessageCircle className="h-4 w-4" /> WhatsApp
            </a>
            <button
              type="button"
              onClick={() => void descargarArchivo("pdf")}
              className="inline-flex items-center gap-1.5 rounded-xl bg-[#003566] px-3 py-2 text-xs font-bold text-white hover:bg-[#001D3D] cursor-pointer"
            >
              <FileText className="h-4 w-4" /> PDF
            </button>
            <button
              type="button"
              onClick={() => void descargarArchivo("excel")}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
            >
              <FileSpreadsheet className="h-4 w-4 text-emerald-700" /> Excel
            </button>
          </div>
        )}
      </div>

      {/* Formulario rápido de 10 segundos */}
      <form
        onSubmit={manejarRegistrar}
        className="rounded-2xl border border-[#003566]/20 bg-white p-5 shadow-xs space-y-4"
      >
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-black text-[#001D3D] flex items-center gap-1.5">
            <Plus className="h-4 w-4 text-[#003566]" /> Registro Rápido de Pedido sin Stock
          </h2>
          <span className="text-[11px] font-semibold text-slate-400">Autocompletado activo para evitar duplicados</span>
        </div>

        {error && (
          <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700">
            <AlertCircle className="h-4 w-4 shrink-0" /> {error}
          </div>
        )}
        {exito && (
          <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-700">
            <CheckCircle2 className="h-4 w-4 shrink-0" /> {exito}
          </div>
        )}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-12 text-xs">
          <div className="sm:col-span-5">
            <label className="mb-1 block font-bold text-slate-700">Producto / Modelo Solicitado *</label>
            <input
              type="text"
              list="sugerencias-demanda"
              required
              value={producto}
              onChange={(e) => setProducto(e.target.value)}
              placeholder="Ej. Lenovo ThinkPad T14 i5 16GB"
              className="w-full rounded-xl border border-slate-300 px-3 py-2 font-semibold focus:border-[#003566] focus:outline-none"
            />
            <datalist id="sugerencias-demanda">
              {sugerencias.map((s) => (
                <option key={s} value={s} />
              ))}
            </datalist>
          </div>
          <div className="sm:col-span-3">
            <label className="mb-1 block font-bold text-slate-700">Categoría</label>
            <select
              value={categoria}
              onChange={(e) => setCategoria(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2"
            >
              {CATEGORIAS.map((c) => (
                <option key={c.value} value={c.value}>
                  {c.label}
                </option>
              ))}
            </select>
          </div>
          <div className="sm:col-span-3">
            <label className="mb-1 block font-bold text-slate-700">Medio de Contacto</label>
            <select
              value={medio}
              onChange={(e) => setMedio(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2"
            >
              {MEDIOS.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </select>
          </div>
          <div className="sm:col-span-1">
            <label className="mb-1 block font-bold text-slate-700">Cant.</label>
            <input
              type="number"
              min="1"
              value={cantidad}
              onChange={(e) => setCantidad(e.target.value)}
              className="w-full rounded-xl border border-slate-300 px-2.5 py-2 font-bold text-center"
            />
          </div>
          <div className="sm:col-span-7">
            <label className="mb-1 block font-bold text-slate-700">Especificaciones / Presupuesto (opcional)</label>
            <input
              type="text"
              value={nota}
              onChange={(e) => setNota(e.target.value)}
              placeholder="Ej. Busca 16GB RAM, SSD 512GB, presupuesto ~$380"
              className="w-full rounded-xl border border-slate-300 px-3 py-2"
            />
          </div>
          <div className="sm:col-span-3">
            <label className="mb-1 block font-bold text-slate-700">Teléfono Cliente (opcional)</label>
            <input
              type="text"
              value={telefono}
              onChange={(e) => setTelefono(e.target.value)}
              placeholder="0414-1234567"
              className="w-full rounded-xl border border-slate-300 px-3 py-2"
            />
          </div>
          <div className="sm:col-span-2 flex items-end">
            <button
              type="submit"
              disabled={guardando}
              className="w-full inline-flex items-center justify-center gap-1.5 rounded-xl bg-[#003566] px-4 py-2 font-bold text-white hover:bg-[#001D3D] disabled:opacity-60 cursor-pointer"
            >
              {guardando ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
              Anotar
            </button>
          </div>
        </div>
      </form>

      {cargando ? (
        <div className="flex items-center justify-center gap-2 py-12 text-sm text-slate-500">
          <Loader2 className="h-5 w-5 animate-spin text-[#003566]" /> Cargando reporte...
        </div>
      ) : (
        <>
          {/* Reporte de Compras Futuras */}
          {puedeVerReporte && reporte && (
            <div className="space-y-4">
              {/* Distribución por medio */}
              <div className="rounded-2xl border border-slate-200 bg-white p-4">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-xs font-black uppercase text-[#003566]">
                    Distribución por Medio de Contacto ({reporte.total_solicitudes} solicitudes · {reporte.total_unidades} unds)
                  </h3>
                </div>
                <div className="flex flex-wrap gap-2">
                  {Object.entries(reporte.resumen_medios).length === 0 ? (
                    <span className="text-xs text-slate-400">Aún no hay solicitudes registradas.</span>
                  ) : (
                    Object.entries(reporte.resumen_medios).map(([k, v]) => (
                      <div
                        key={k}
                        className="rounded-xl border border-slate-200 bg-[#EDF3FA]/60 px-3 py-1.5 text-xs"
                      >
                        <span className="font-bold text-[#001D3D]">{k}: </span>
                        <span className="font-black text-[#003566]">{v}</span>
                      </div>
                    ))
                  )}
                </div>
              </div>

              {/* Tabla Reporte Compras Futuras */}
              <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
                <div className="border-b border-slate-100 bg-slate-50 px-4 py-3 text-xs font-black uppercase text-[#003566]">
                  Reporte de Compras Futuras — Productos Más Pedidos sin Stock
                </div>
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>
                      <th className="px-4 py-2.5">#</th>
                      <th className="px-4 py-2.5">Producto Solicitado</th>
                      <th className="px-4 py-2.5 text-center">Veces Pedido</th>
                      <th className="px-4 py-2.5 text-center">Unidades</th>
                      <th className="px-4 py-2.5">Desglose por Medio</th>
                      <th className="px-4 py-2.5">Última Solicitud</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {reporte.items.length === 0 ? (
                      <tr>
                        <td colSpan={6} className="px-4 py-8 text-center text-slate-400">
                          Aún no hay demanda sin stock registrada.
                        </td>
                      </tr>
                    ) : (
                      reporte.items.map((it) => {
                        const pctBar = Math.max(10, Math.round((it.veces_pedido / maxVeces) * 100));
                        return (
                          <tr key={it.ranking} className="hover:bg-slate-50">
                            <td className="px-4 py-2.5 font-black text-[#003566]">#{it.ranking}</td>
                            <td className="px-4 py-2.5">
                              <div className="font-bold text-[#001D3D]">{it.producto_solicitado}</div>
                              <div className="mt-1 h-1.5 w-44 overflow-hidden rounded-full bg-slate-100">
                                <div className="h-full rounded-full bg-[#003566]" style={{ width: `${pctBar}%` }} />
                              </div>
                            </td>
                            <td className="px-4 py-2.5 text-center font-black text-amber-700">
                              {it.veces_pedido}
                            </td>
                            <td className="px-4 py-2.5 text-center font-bold">{it.unidades_totales}</td>
                            <td className="px-4 py-2.5">
                              <div className="flex flex-wrap gap-1">
                                {Object.entries(it.desglose_medios).map(([m, c]) => (
                                  <span
                                    key={m}
                                    className="rounded-full bg-[#EDF3FA] px-2 py-0.5 text-[10px] font-bold text-[#003566]"
                                  >
                                    {m}: {c}
                                  </span>
                                ))}
                              </div>
                            </td>
                            <td className="px-4 py-2.5 text-slate-500">
                              {(it.ultima_fecha || "").slice(0, 10)}
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Historial reciente */}
          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
            <div className="border-b border-slate-100 bg-slate-50 px-4 py-3 text-xs font-black uppercase text-slate-600">
              Últimas Solicitudes Registradas ({historial.length})
            </div>
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-500">
                <tr>
                  <th className="px-3 py-2">Fecha</th>
                  <th className="px-3 py-2">Producto</th>
                  <th className="px-3 py-2">Medio</th>
                  <th className="px-3 py-2 text-center">Cant.</th>
                  <th className="px-3 py-2">Nota / Teléfono</th>
                  <th className="px-3 py-2">Registró</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {historial.slice(0, 25).map((h) => (
                  <tr key={h.id}>
                    <td className="px-3 py-2 font-mono text-[11px]">{(h.fecha || "").slice(0, 10)}</td>
                    <td className="px-3 py-2 font-bold text-[#001D3D]">{h.producto_solicitado}</td>
                    <td className="px-3 py-2">
                      <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] font-bold">
                        {h.medio_contacto}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-center font-bold">{h.cantidad_solicitada}</td>
                    <td className="px-3 py-2 text-slate-600">
                      {h.especificaciones_o_nota || "—"}
                      {h.telefono_cliente && (
                        <span className="ml-1.5 font-mono text-[#003566]">({h.telefono_cliente})</span>
                      )}
                    </td>
                    <td className="px-3 py-2 text-slate-500">{h.registrado_por}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
