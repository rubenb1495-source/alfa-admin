"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  Ban,
  CheckCircle2,
  Copy,
  FileDown,
  Plus,
  Receipt,
  RotateCcw,
} from "lucide-react";
import BuscadorTabla from "@/componentes/BuscadorTabla";
import PanelApartadosCobros from "@/componentes/PanelApartadosCobros";
import { usarSesion } from "@/contexto/SesionContexto";
import {
  copiarTextoPortapapeles,
  formatearWhatsAppVenta,
} from "@/lib/whatsapp";
import {
  ErrorApi,
  descargarPdfApi,
  esRolAdministrativo,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { VentaResumen } from "@/tipos/finanzas";

import { usarAutoRefresco } from "@/lib/autoSync";
export default function PaginaHistorialVentas() {
  const { usuario } = usarSesion();
  const esAdmin = usuario ? esRolAdministrativo(usuario.rol) : false;
  const [tabActiva, setTabActiva] = useState<"historial" | "apartados">("historial");
  const [conteoApartados, setConteoApartados] = useState<number>(0);
  const [ventas, setVentas] = useState<VentaResumen[]>([]);
  const [busqueda, setBusqueda] = useState("");
  const [copiadoId, setCopiadoId] = useState<number | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const [ventaAnular, setVentaAnular] = useState<VentaResumen | null>(null);
  const [motivo, setMotivo] = useState("");
  const [procesando, setProcesando] = useState(false);

  const cargarVentas = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [lista, cxcPend] = await Promise.all([
        solicitarApi<VentaResumen[]>("/api/ventas"),
        solicitarApi<unknown[]>(
          "/api/finanzas/cuentas-por-cobrar?tipo=CLIENTE&estado=PENDIENTE"
        ).catch(() => []),
      ]);
      setVentas(lista);
      setConteoApartados(Array.isArray(cxcPend) ? cxcPend.length : 0);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el historial de ventas."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargarVentas();
  }, [cargarVentas]);

  usarAutoRefresco(cargarVentas);

  const manejarAnular = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!ventaAnular) return;
    setError(null);
    setExito(null);
    setProcesando(true);
    try {
      await solicitarApi(`/api/ventas/${ventaAnular.id}/anular`, {
        method: "POST",
        body: JSON.stringify({ motivo: motivo.trim() }),
      });
      setVentaAnular(null);
      setMotivo("");
      setExito("Venta anulada correctamente. Seriales y stock revertidos.");
      await cargarVentas();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo anular la venta."
      );
    } finally {
      setProcesando(false);
    }
  };

  const ventasFiltradas = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    if (!q) return ventas;
    return ventas.filter((v) => {
      const seriales = (v.detalles || [])
        .map((d) => `${d.serial || ""} ${d.descripcion} ${d.descripcion_servicio || ""}`)
        .join(" ");
      const refs = (v.pagos || [])
        .map((p) => `${p.referencia || ""} ${p.instrumento || ""}`)
        .join(" ");
      const texto = [
        v.numero_venta,
        v.numero_orden_cashea || "",
        v.cliente,
        v.asesor,
        v.tecnico || "",
        v.sucursal || "",
        v.estado,
        v.fecha,
        seriales,
        refs,
      ]
        .join(" ")
        .toLowerCase();
      return texto.includes(q);
    });
  }, [ventas, busqueda]);

  const copiarWhatsApp = async (v: VentaResumen) => {
    const txt = formatearWhatsAppVenta(v);
    await copiarTextoPortapapeles(txt);
    setCopiadoId(v.id);
    setExito(`Reporte completo de ${v.numero_venta} copiado para WhatsApp.`);
    setTimeout(() => setCopiadoId((prev) => (prev === v.id ? null : prev)), 2500);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-slate-900">
            Historial de Ventas
          </h2>
          <p className="text-sm text-slate-500">
            Descarga Notas de Entrega en PDF, copia reportes WhatsApp o anula
            con motivo obligatorio.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Link
            href="/dashboard/lider/demanda"
            className="inline-flex items-center gap-2 px-3.5 py-2.5 rounded-xl border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-900 text-xs font-bold"
          >
            Pedido sin Stock
          </Link>
          <Link
            href="/dashboard/ventas/nueva"
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-sm font-bold"
          >
            <Plus className="w-4 h-4" />
            Nueva venta POS
          </Link>
        </div>
      </div>

      {/* Pestañas: Historial vs Apartados y Cobros Pendientes */}
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 pb-2">
        <button
          type="button"
          onClick={() => setTabActiva("historial")}
          className={`px-4 py-2 rounded-xl text-sm font-bold transition ${
            tabActiva === "historial"
              ? "bg-[#003566] text-white shadow-xs"
              : "bg-white text-slate-600 border border-slate-200 hover:bg-slate-50"
          }`}
        >
          Historial de Ventas
        </button>
        <button
          type="button"
          onClick={() => setTabActiva("apartados")}
          className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-bold transition ${
            tabActiva === "apartados"
              ? "bg-[#003566] text-white shadow-xs"
              : "bg-white text-slate-600 border border-slate-200 hover:bg-slate-50"
          }`}
        >
          <span>Apartados y Cobros Pendientes</span>
          {conteoApartados > 0 && (
            <span
              className={`px-2 py-0.5 rounded-full text-xs font-black ${
                tabActiva === "apartados"
                  ? "bg-white text-[#003566]"
                  : "bg-blue-100 text-[#003566]"
              }`}
            >
              {conteoApartados}
            </span>
          )}
        </button>
      </div>

      {tabActiva === "apartados" ? (
        <PanelApartadosCobros
          alActualizarConteo={setConteoApartados}
          alRegistrarCobro={cargarVentas}
        />
      ) : (
        <>

      {error && (
        <div className="flex items-center gap-2.5 p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2.5 p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-sm text-emerald-700">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      <div className="bg-white rounded-2xl border border-slate-200 p-4">
        <BuscadorTabla
          valor={busqueda}
          alCambiar={setBusqueda}
          placeholder="Buscar por nro. de venta, cliente, serial, asesor, sucursal, estado o referencia..."
          totalRegistros={ventas.length}
          totalFiltrados={ventasFiltradas.length}
        />
      </div>

      <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
        {cargando ? (
          <div className="p-6 space-y-3">
            {[1, 2, 3].map((i) => (
              <div key={i} className="h-12 rounded-xl bg-slate-100 animate-pulse" />
            ))}
          </div>
        ) : ventasFiltradas.length === 0 ? (
          <div className="p-10 text-center space-y-2">
            <Receipt className="w-10 h-10 text-slate-300 mx-auto" />
            <p className="text-sm font-semibold text-slate-600">
              {busqueda
                ? "No hay ventas que coincidan con la búsqueda."
                : "No hay ventas registradas todavía."}
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Nota</th>
                  <th className="px-4 py-3">Fecha / Sucursal</th>
                  <th className="px-4 py-3">Cliente / Asesor</th>
                  <th className="px-4 py-3 text-right">Promo USD</th>
                  <th className="px-4 py-3">Estado</th>
                  <th className="px-4 py-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {ventasFiltradas.map((v) => (
                  <tr key={v.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3 font-mono font-bold text-slate-900">
                      <div>{v.numero_venta}</div>
                      {v.numero_orden_cashea && (
                        <span className="inline-block mt-1 px-1.5 py-0.5 rounded bg-purple-50 border border-purple-200 text-purple-800 text-[10px] font-mono font-bold">
                          Cashea: {v.numero_orden_cashea}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-xs">
                      <p className="font-semibold">{v.fecha}</p>
                      <p className="text-slate-500">{v.sucursal}</p>
                    </td>
                    <td className="px-4 py-3 text-xs">
                      <p className="font-semibold text-slate-800">{v.cliente}</p>
                      <div className="flex flex-wrap items-center gap-1.5 mt-0.5 text-slate-500">
                        <span>
                          {v.asesor}
                          {v.tecnico ? ` · Téc: ${v.tecnico}` : ""}
                        </span>
                        <span
                          className={`px-1.5 py-0.5 rounded-md text-[10px] font-bold ${
                            v.origen_venta === "LEAD"
                              ? "bg-[#EDF3FA] text-[#003566]"
                              : "bg-slate-100 text-slate-600"
                          }`}
                        >
                          {v.origen_venta === "LEAD"
                            ? "Lead"
                            : "Pasillo"}
                        </span>
                      </div>
                    </td>
                    <td className="px-4 py-3 text-right font-bold text-emerald-700">
                      {formatearUsd(v.total_promo_usd)}
                    </td>
                    <td className="px-4 py-3 space-y-1">
                      <span
                        className={`inline-block px-2 py-0.5 rounded-full text-xs font-bold ${
                          v.estado === "CUADRADA"
                            ? "bg-emerald-50 text-emerald-700"
                            : v.estado === "ANULADA"
                            ? "bg-red-50 text-red-700"
                            : "bg-amber-50 text-amber-800"
                        }`}
                      >
                        {v.estado}
                      </span>
                      {v.vuelto_pago_movil && (
                        <div>
                          <span
                            className={`inline-block px-2 py-0.5 rounded-full text-[10px] font-bold ${
                              v.vuelto_pago_movil.estado === "PAGADO"
                                ? "bg-sky-50 text-sky-800 border border-sky-200"
                                : v.vuelto_pago_movil.esta_vencido
                                ? "bg-red-600 text-white"
                                : "bg-amber-100 text-amber-900 border border-amber-200"
                            }`}
                          >
                            {v.vuelto_pago_movil.estado === "PAGADO"
                              ? `Vuelto Bs: Pagado · Ref ${v.vuelto_pago_movil.referencia_pago}`
                              : `Vuelto Bs: Pendiente (Bs ${v.vuelto_pago_movil.vuelto_bs.toFixed(2)})`}
                          </span>
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right space-x-1.5 whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() =>
                          void descargarPdfApi(
                            `/api/ventas/${v.id}/nota-pdf`,
                            `Nota_${v.numero_venta}.pdf`
                          )
                        }
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#003566] text-white text-xs font-bold cursor-pointer"
                      >
                        <FileDown className="w-3.5 h-3.5" />
                        PDF
                      </button>
                      {(v.tipo_entrega?.toLowerCase().includes("deliv") ||
                        v.tipo_entrega?.toLowerCase().includes("env")) && (
                        <button
                          type="button"
                          onClick={() =>
                            void descargarPdfApi(
                              `/api/ventas/${v.id}/etiqueta-envio`,
                              `Etiqueta_Envio_${v.numero_venta}.pdf`
                            )
                          }
                          title="Descargar Etiqueta de Envío FRÁGIL (Carta PDF)"
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold cursor-pointer"
                        >
                          <FileDown className="w-3.5 h-3.5" />
                          FRÁGIL
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => void copiarWhatsApp(v)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-emerald-300 bg-emerald-50 text-emerald-800 text-xs font-bold cursor-pointer"
                      >
                        <Copy className="w-3.5 h-3.5" />
                        {copiadoId === v.id ? "¡Copiado!" : "WhatsApp"}
                      </button>
                      {v.estado !== "ANULADA" && v.estado !== "DEVUELTA" && (
                        <>
                          <Link
                            href={`/dashboard/ventas/devoluciones?venta_id=${v.id}`}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-amber-300 bg-amber-50 text-amber-800 text-xs font-bold"
                          >
                            <RotateCcw className="w-3.5 h-3.5" />
                            Garantía / Cambio
                          </Link>
                          {esAdmin && (
                            <button
                              type="button"
                              onClick={() => {
                                setMotivo("");
                                setVentaAnular(v);
                              }}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-red-300 text-red-700 text-xs font-bold cursor-pointer"
                            >
                              <Ban className="w-3.5 h-3.5" />
                              Anular
                            </button>
                          )}
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {ventaAnular && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <h3 className="text-lg font-black text-slate-900">
              Anular venta {ventaAnular.numero_venta}
            </h3>
            <form onSubmit={manejarAnular} className="space-y-3">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Motivo obligatorio
                </label>
                <input
                  type="text"
                  required
                  minLength={3}
                  value={motivo}
                  onChange={(e) => setMotivo(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setVentaAnular(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={procesando}
                  className="px-4 py-2 rounded-xl bg-red-600 text-white text-sm font-bold cursor-pointer"
                >
                  Confirmar anulación
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
        </>
      )}
    </div>
  );
}
