"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Award,
  Briefcase,
  CheckCircle2,
  CreditCard,
  Edit3,
  FileText,
  Loader2,
  Lock,
  UserCheck,
  X,
} from "lucide-react";
import { ErrorApi, obtenerToken, solicitarApi } from "@/servicios/api";
import type { DatosInicialesPersonal } from "@/components/ModalNuevoIngresoPersonal";

interface FichaIntegral {
  colaborador: {
    usuario_id: number;
    nombre: string;
    cedula: string;
    telefono: string;
    correo: string;
    usuario: string;
    tiene_acceso: boolean;
    activo: boolean;
    rol: string;
    modalidad: string;
    sucursal_id: number | null;
    sucursal: string;
    cargo: string;
    categoria_laboral: string;
    fecha_ingreso: string | null;
    fecha_egreso?: string | null;
    horas_jornada_diaria?: number;
    tipo_contrato: string;
    cuenta_bancaria_pago: string;
    salario_base_usd: number;
    bono_alimentacion_usd: number;
    bonos_fijos_usd: number;
    total_mensual_usd: number;
    quincena_base_usd: number;
    esquema_comision: string;
    porcentaje_comision: number;
    comision_pasillo_pct?: number;
    comision_leads_pct?: number;
    meta_mensual_usd: number;
    notas_laborales: string;
  };
  estado_quincena: {
    quincena_codigo: string;
    etiqueta_quincena: string;
    quincena_base_usd: number;
    pagado_quincena_usd: number;
    adelantos_quincena_usd: number;
    disponible_quincena_usd: number;
    saldo_deudas_pendientes_usd: number;
    quincena_pagada: boolean;
    bloqueado_doble_pago: boolean;
  };
  deudas_y_prestamos: Array<{
    id: number;
    tipo: string;
    fecha: string;
    monto_original_usd: number;
    saldo_pendiente_usd: number;
    estado: string;
    referencia: string;
    nota: string;
  }>;
  historial_nomina: Array<{
    nomina_id: number;
    detalle_id: number;
    codigo: string;
    tipo_periodo: string;
    fecha_inicio: string;
    fecha_fin: string;
    estado: string;
    bruto_usd: number;
    deducciones_usd: number;
    neto_pagar_usd: number;
    neto_pagar_bs: number;
    instrumento: string;
    referencia_pago: string;
    comprobante_pdf_url: string;
  }>;
  comisiones: {
    total_liquidado_usd: number;
    cantidad_ventas_completadas: number;
    volumen_ventas_usd: number;
    liquidaciones_recientes: Array<{
      id: number;
      codigo: string;
      periodo: string;
      total_comision_usd: number;
      estado: string;
    }>;
  };
}

interface Props {
  usuarioId: number | null;
  alCerrar: () => void;
  alEditar?: (datos: DatosInicialesPersonal) => void;
}

const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

export default function ModalFichaEmpleado({ usuarioId, alCerrar, alEditar }: Props) {
  const [ficha, setFicha] = useState<FichaIntegral | null>(null);
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"resumen" | "nomina" | "deudas" | "comisiones">("resumen");

  const cargar = useCallback(async () => {
    if (!usuarioId) return;
    setCargando(true);
    setError(null);
    try {
      const data = await solicitarApi<FichaIntegral>(`/api/admin/nominas/ficha-empleado/${usuarioId}`);
      setFicha(data);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo cargar la ficha integral.");
    } finally {
      setCargando(false);
    }
  }, [usuarioId]);

  useEffect(() => {
    if (usuarioId) {
      setTab("resumen");
      void cargar();
    } else {
      setFicha(null);
    }
  }, [usuarioId, cargar]);

  async function descargarPdf(rutaRelativa: string, nombreArchivo: string) {
    try {
      const token = obtenerToken();
      const resp = await fetch(`${URL_BASE_API}${rutaRelativa}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!resp.ok) throw new Error("No se pudo descargar el PDF.");
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = nombreArchivo;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      setError("No se pudo generar el comprobante PDF.");
    }
  }

  if (!usuarioId) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm">
      <div className="flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-[#003566]/20 bg-white shadow-2xl">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 bg-gradient-to-r from-[#001D3D] to-[#003566] px-6 py-4 text-white">
          <div className="flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-white/15 text-lg font-bold">
              {ficha ? ficha.colaborador.nombre.charAt(0).toUpperCase() : "F"}
            </div>
            <div>
              <h2 className="text-lg font-bold">
                {ficha ? ficha.colaborador.nombre : "Ficha Integral del Colaborador"}
              </h2>
              {ficha && (
                <p className="text-xs text-blue-100">
                  {ficha.colaborador.cargo} · {ficha.colaborador.sucursal} · C.I.{" "}
                  {ficha.colaborador.cedula || "Sin cédula"}
                </p>
              )}
            </div>
          </div>
          <div className="flex items-center gap-2">
            {ficha && alEditar && (
              <button
                type="button"
                onClick={() => alEditar(ficha.colaborador)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-white/15 px-3 py-1.5 text-xs font-semibold text-white hover:bg-white/25"
              >
                <Edit3 className="h-3.5 w-3.5" /> Editar Ficha
              </button>
            )}
            <button
              type="button"
              onClick={alCerrar}
              className="rounded-lg p-1.5 text-white/80 hover:bg-white/15 hover:text-white"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-6">
          {cargando ? (
            <div className="flex items-center justify-center gap-2 py-16 text-sm text-slate-500">
              <Loader2 className="h-5 w-5 animate-spin text-[#003566]" /> Cargando ficha integral...
            </div>
          ) : error ? (
            <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
              <AlertCircle className="h-4 w-4" /> {error}
            </div>
          ) : ficha ? (
            <div className="space-y-5">
              {/* KPIs superiores */}
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-xl border border-slate-200 bg-[#EDF3FA]/60 p-3">
                  <p className="text-[11px] font-semibold uppercase text-slate-500">Salario Mensual</p>
                  <p className="mt-1 text-lg font-bold text-[#001D3D]">
                    ${ficha.colaborador.total_mensual_usd.toFixed(2)}
                  </p>
                  <p className="text-[11px] text-slate-500">
                    Quincena: ${ficha.colaborador.quincena_base_usd.toFixed(2)}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-3">
                  <p className="text-[11px] font-semibold uppercase text-slate-500">
                    {ficha.estado_quincena.quincena_codigo}
                  </p>
                  <p className="mt-1 text-lg font-bold text-emerald-700">
                    ${ficha.estado_quincena.pagado_quincena_usd.toFixed(2)}
                  </p>
                  <p className="text-[11px] text-slate-500">
                    Disp.: ${ficha.estado_quincena.disponible_quincena_usd.toFixed(2)}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-3">
                  <p className="text-[11px] font-semibold uppercase text-slate-500">Deudas / Préstamos</p>
                  <p
                    className={`mt-1 text-lg font-bold ${
                      ficha.estado_quincena.saldo_deudas_pendientes_usd > 0
                        ? "text-amber-700"
                        : "text-slate-700"
                    }`}
                  >
                    ${ficha.estado_quincena.saldo_deudas_pendientes_usd.toFixed(2)}
                  </p>
                  <p className="text-[11px] text-slate-500">Saldo pendiente</p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-3">
                  <p className="text-[11px] font-semibold uppercase text-slate-500">Comisiones Pagadas</p>
                  <p className="mt-1 text-lg font-bold text-[#003566]">
                    ${ficha.comisiones.total_liquidado_usd.toFixed(2)}
                  </p>
                  <p className="text-[11px] text-slate-500">
                    {ficha.comisiones.cantidad_ventas_completadas} ventas (${ficha.comisiones.volumen_ventas_usd.toFixed(0)})
                  </p>
                </div>
              </div>

              {/* Estado Quincena Banner */}
              <div
                className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border px-4 py-2.5 text-xs ${
                  ficha.estado_quincena.bloqueado_doble_pago
                    ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                    : "border-blue-200 bg-blue-50 text-[#003566]"
                }`}
              >
                <div className="flex items-center gap-2 font-semibold">
                  {ficha.estado_quincena.bloqueado_doble_pago ? (
                    <Lock className="h-4 w-4" />
                  ) : (
                    <CheckCircle2 className="h-4 w-4" />
                  )}
                  <span>
                    {ficha.estado_quincena.etiqueta_quincena}:{" "}
                    {ficha.estado_quincena.bloqueado_doble_pago
                      ? "Quincena pagada (bloqueo anti-doble pago activo)."
                      : `Saldo disponible por pagar: $${ficha.estado_quincena.disponible_quincena_usd.toFixed(2)} USD.`}
                  </span>
                </div>
                {ficha.estado_quincena.adelantos_quincena_usd > 0 && (
                  <span className="rounded-full bg-amber-100 px-2.5 py-0.5 font-bold text-amber-800">
                    Adelantos en quincena: ${ficha.estado_quincena.adelantos_quincena_usd.toFixed(2)}
                  </span>
                )}
              </div>

              {/* Tabs */}
              <div className="flex flex-wrap gap-1.5 border-b border-slate-200 pb-2">
                {[
                  { id: "resumen", label: "Resumen Laboral", icon: UserCheck },
                  { id: "nomina", label: `Pagos de Nómina (${ficha.historial_nomina.length})`, icon: FileText },
                  { id: "deudas", label: `Préstamos / Adelantos (${ficha.deudas_y_prestamos.length})`, icon: CreditCard },
                  { id: "comisiones", label: "Comisiones y Ventas", icon: Award },
                ].map((t) => {
                  const Icon = t.icon;
                  const active = tab === t.id;
                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setTab(t.id as typeof tab)}
                      className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                        active
                          ? "bg-[#003566] text-white"
                          : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                      }`}
                    >
                      <Icon className="h-3.5 w-3.5" /> {t.label}
                    </button>
                  );
                })}
              </div>

              {/* Tab Content */}
              {tab === "resumen" && (
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div className="space-y-2 rounded-xl border border-slate-200 p-4 text-sm">
                    <h4 className="flex items-center gap-1.5 text-xs font-bold uppercase text-[#003566]">
                      <Briefcase className="h-3.5 w-3.5" /> Perfil y Acceso
                    </h4>
                    <div className="grid grid-cols-2 gap-y-1.5 text-xs">
                      <span className="text-slate-500">Rol RBAC:</span>
                      <span className="font-semibold text-slate-800">{ficha.colaborador.rol}</span>
                      <span className="text-slate-500">Categoría Laboral:</span>
                      <span className="font-semibold text-slate-800">{ficha.colaborador.categoria_laboral}</span>
                      <span className="text-slate-500">Acceso al sistema:</span>
                      <span className="font-semibold text-slate-800">
                        {ficha.colaborador.tiene_acceso ? "Sí (Habilitado)" : "Solo RRHH / Nómina"}
                      </span>
                      <span className="text-slate-500">Correo:</span>
                      <span className="font-semibold text-slate-800">{ficha.colaborador.correo || "—"}</span>
                      <span className="text-slate-500">Teléfono:</span>
                      <span className="font-semibold text-slate-800">{ficha.colaborador.telefono || "—"}</span>
                      <span className="text-slate-500">Fecha Ingreso:</span>
                      <span className="font-semibold text-slate-800">{ficha.colaborador.fecha_ingreso || "—"}</span>
                      <span className="text-slate-500">Fecha Egreso:</span>
                      <span className="font-semibold text-slate-800">{ficha.colaborador.fecha_egreso || "Activo"}</span>
                      <span className="text-slate-500">Jornada Diaria:</span>
                      <span className="font-semibold text-slate-800">{ficha.colaborador.horas_jornada_diaria ?? 8} hrs</span>
                    </div>
                  </div>
                  <div className="space-y-2 rounded-xl border border-slate-200 p-4 text-sm">
                    <h4 className="flex items-center gap-1.5 text-xs font-bold uppercase text-[#003566]">
                      <CreditCard className="h-3.5 w-3.5" /> Remuneración y Banco
                    </h4>
                    <div className="grid grid-cols-2 gap-y-1.5 text-xs">
                      <span className="text-slate-500">Salario Base:</span>
                      <span className="font-semibold text-slate-800">${ficha.colaborador.salario_base_usd.toFixed(2)}</span>
                      <span className="text-slate-500">Cestaticket:</span>
                      <span className="font-semibold text-slate-800">${ficha.colaborador.bono_alimentacion_usd.toFixed(2)}</span>
                      <span className="text-slate-500">Bonos Fijos:</span>
                      <span className="font-semibold text-slate-800">${ficha.colaborador.bonos_fijos_usd.toFixed(2)}</span>
                      <span className="text-slate-500">Esquema Comisión:</span>
                      <span className="font-semibold text-slate-800">
                        {ficha.colaborador.esquema_comision} ({ficha.colaborador.porcentaje_comision}%)
                      </span>
                      <span className="text-slate-500">Comisión Pasillo:</span>
                      <span className="font-bold text-[#003566]">
                        {ficha.colaborador.comision_pasillo_pct ?? 0}%
                      </span>
                      <span className="text-slate-500">Comisión Leads:</span>
                      <span className="font-bold text-emerald-700">
                        {ficha.colaborador.comision_leads_pct ?? 0}%
                      </span>
                      <span className="text-slate-500">Cuenta / Pago Móvil:</span>
                      <span className="font-semibold text-slate-800">
                        {ficha.colaborador.cuenta_bancaria_pago || "No registrada"}
                      </span>
                    </div>
                  </div>
                  {ficha.colaborador.notas_laborales && (
                    <div className="sm:col-span-2 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
                      <span className="font-bold text-[#003566]">Notas del expediente: </span>
                      {ficha.colaborador.notas_laborales}
                    </div>
                  )}
                </div>
              )}

              {tab === "nomina" && (
                <div className="overflow-x-auto rounded-xl border border-slate-200">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 text-slate-600">
                      <tr>
                        <th className="px-3 py-2">Código</th>
                        <th className="px-3 py-2">Período</th>
                        <th className="px-3 py-2 text-right">Bruto</th>
                        <th className="px-3 py-2 text-right">Deducciones</th>
                        <th className="px-3 py-2 text-right">Neto USD</th>
                        <th className="px-3 py-2">Referencia</th>
                        <th className="px-3 py-2 text-center">PDF</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {ficha.historial_nomina.length === 0 ? (
                        <tr>
                          <td colSpan={7} className="px-3 py-6 text-center text-slate-400">
                            Sin pagos de nómina registrados aún.
                          </td>
                        </tr>
                      ) : (
                        ficha.historial_nomina.map((p) => (
                          <tr key={p.detalle_id} className="hover:bg-slate-50">
                            <td className="px-3 py-2 font-mono font-semibold text-[#003566]">{p.codigo}</td>
                            <td className="px-3 py-2">
                              {p.fecha_inicio} al {p.fecha_fin}
                            </td>
                            <td className="px-3 py-2 text-right">${p.bruto_usd.toFixed(2)}</td>
                            <td className="px-3 py-2 text-right text-amber-700">-${p.deducciones_usd.toFixed(2)}</td>
                            <td className="px-3 py-2 text-right font-bold text-emerald-700">
                              ${p.neto_pagar_usd.toFixed(2)}
                            </td>
                            <td className="px-3 py-2 text-slate-500">{p.referencia_pago || "—"}</td>
                            <td className="px-3 py-2 text-center">
                              <button
                                type="button"
                                onClick={() =>
                                  void descargarPdf(p.comprobante_pdf_url, `recibo_${p.codigo}_${p.detalle_id}.pdf`)
                                }
                                className="inline-flex items-center gap-1 rounded-lg bg-[#EDF3FA] px-2.5 py-1 font-semibold text-[#003566] hover:bg-[#003566] hover:text-white"
                              >
                                <FileText className="h-3.5 w-3.5" /> PDF
                              </button>
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              )}

              {tab === "deudas" && (
                <div className="overflow-x-auto rounded-xl border border-slate-200">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 text-slate-600">
                      <tr>
                        <th className="px-3 py-2">Fecha</th>
                        <th className="px-3 py-2">Tipo</th>
                        <th className="px-3 py-2 text-right">Original</th>
                        <th className="px-3 py-2 text-right">Saldo Pendiente</th>
                        <th className="px-3 py-2">Estado</th>
                        <th className="px-3 py-2">Nota</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {ficha.deudas_y_prestamos.length === 0 ? (
                        <tr>
                          <td colSpan={6} className="px-3 py-6 text-center text-slate-400">
                            Sin préstamos ni adelantos registrados.
                          </td>
                        </tr>
                      ) : (
                        ficha.deudas_y_prestamos.map((d) => (
                          <tr key={d.id}>
                            <td className="px-3 py-2">{d.fecha}</td>
                            <td className="px-3 py-2 font-semibold">{d.tipo}</td>
                            <td className="px-3 py-2 text-right">${d.monto_original_usd.toFixed(2)}</td>
                            <td className="px-3 py-2 text-right font-bold text-amber-700">
                              ${d.saldo_pendiente_usd.toFixed(2)}
                            </td>
                            <td className="px-3 py-2">
                              <span
                                className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                                  d.estado === "PAGADO"
                                    ? "bg-emerald-100 text-emerald-700"
                                    : "bg-amber-100 text-amber-800"
                                }`}
                              >
                                {d.estado}
                              </span>
                            </td>
                            <td className="px-3 py-2 text-slate-500">{d.nota || d.referencia || "—"}</td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              )}

              {tab === "comisiones" && (
                <div className="space-y-3">
                  <div className="rounded-xl border border-slate-200 bg-[#EDF3FA]/40 p-3 text-xs">
                    <span className="font-bold text-[#003566]">Esquema configurado: </span>
                    {ficha.colaborador.esquema_comision} ({ficha.colaborador.porcentaje_comision}%) · Meta mensual: $
                    {ficha.colaborador.meta_mensual_usd.toFixed(2)}
                  </div>
                  <div className="overflow-x-auto rounded-xl border border-slate-200">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 text-slate-600">
                        <tr>
                          <th className="px-3 py-2">Liquidación</th>
                          <th className="px-3 py-2">Período</th>
                          <th className="px-3 py-2 text-right">Comisión USD</th>
                          <th className="px-3 py-2">Estado</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {ficha.comisiones.liquidaciones_recientes.length === 0 ? (
                          <tr>
                            <td colSpan={4} className="px-3 py-6 text-center text-slate-400">
                              Sin liquidaciones de comisiones registradas.
                            </td>
                          </tr>
                        ) : (
                          ficha.comisiones.liquidaciones_recientes.map((l) => (
                            <tr key={l.id}>
                              <td className="px-3 py-2 font-mono font-semibold text-[#003566]">{l.codigo}</td>
                              <td className="px-3 py-2">{l.periodo}</td>
                              <td className="px-3 py-2 text-right font-bold">${l.total_comision_usd.toFixed(2)}</td>
                              <td className="px-3 py-2">{l.estado}</td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
