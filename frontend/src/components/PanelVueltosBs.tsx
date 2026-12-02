"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  Loader2,
  Send,
  Smartphone,
  X,
} from "lucide-react";
import {
  ErrorApi,
  formatearBs,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { VueltoPagoMovilResumen } from "@/tipos/finanzas";

interface CuentaBsItem {
  id: number;
  nombre: string;
  moneda: string;
}

interface RespuestaVueltos {
  resumen: {
    total_pendientes: number;
    total_vencidos: number;
    total_en_plazo: number;
    total_pendiente_usd: number;
    total_pendiente_bs: number;
    total_pagados_hoy: number;
    total_pagado_hoy_bs: number;
  };
  tasa_bcv_hoy?: number;
  tasa_usdt_hoy?: number;
  items: VueltoPagoMovilResumen[];
  cuentas_bs_disponibles: CuentaBsItem[];
}

export default function PanelVueltosBs({
  esAdmin,
  vueltoIdInicial,
}: {
  esAdmin: boolean;
  vueltoIdInicial?: number | null;
}) {
  const [data, setData] = useState<RespuestaVueltos | null>(null);
  const [cargando, setCargando] = useState(true);
  const [filtroEstado, setFiltroEstado] = useState<"PENDIENTE" | "PAGADO" | "">("PENDIENTE");
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Modal / panel de pago directo
  const [vueltoSel, setVueltoSel] = useState<VueltoPagoMovilResumen | null>(null);
  const [cuentaSalidaId, setCuentaSalidaId] = useState("");
  const [referenciaPago, setReferenciaPago] = useState("");
  const [comprobanteUrl, setComprobanteUrl] = useState("");
  const [tipoTasaPago, setTipoTasaPago] = useState<"ORIGINAL" | "USDT" | "BCV" | "BS_EXACTO">("ORIGINAL");
  const [montoBsOverride, setMontoBsOverride] = useState("");
  const [pagando, setPagando] = useState(false);
  const [copiadoDatos, setCopiadoDatos] = useState(false);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = filtroEstado ? `?estado=${filtroEstado}` : "";
      const res = await solicitarApi<RespuestaVueltos>(
        `/api/administracion/vueltos${qs}`
      );
      setData(res);
      if (res.cuentas_bs_disponibles.length > 0 && !cuentaSalidaId) {
        setCuentaSalidaId(String(res.cuentas_bs_disponibles[0].id));
      }
      if (vueltoIdInicial && !vueltoSel) {
        const encontrado = res.items.find((x) => x.id === vueltoIdInicial);
        if (encontrado && encontrado.estado === "PENDIENTE") {
          setVueltoSel(encontrado);
        }
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron cargar las solicitudes de vueltos en Bs."
      );
    } finally {
      setCargando(false);
    }
  }, [filtroEstado, cuentaSalidaId, vueltoIdInicial, vueltoSel]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  const abrirPago = (v: VueltoPagoMovilResumen) => {
    setVueltoSel(v);
    setReferenciaPago("");
    setComprobanteUrl("");
    setTipoTasaPago("ORIGINAL");
    setMontoBsOverride(String(v.vuelto_bs.toFixed(2)));
    setCopiadoDatos(false);
    setError(null);
    if (data && data.cuentas_bs_disponibles.length > 0 && !cuentaSalidaId) {
      setCuentaSalidaId(String(data.cuentas_bs_disponibles[0].id));
    }
  };

  const calcularMontoBsFinal = (v: VueltoPagoMovilResumen): number => {
    if (tipoTasaPago === "USDT" && (data?.tasa_usdt_hoy || 0) > 0) {
      return Math.round(v.vuelto_usd * (data?.tasa_usdt_hoy || 0) * 100) / 100;
    }
    if (tipoTasaPago === "BCV" && (data?.tasa_bcv_hoy || 0) > 0) {
      return Math.round(v.vuelto_usd * (data?.tasa_bcv_hoy || 0) * 100) / 100;
    }
    if (tipoTasaPago === "BS_EXACTO") {
      const n = Number(montoBsOverride);
      return Number.isFinite(n) && n > 0 ? n : v.vuelto_bs;
    }
    return v.vuelto_bs;
  };

  const copiarDatosPm = (v: VueltoPagoMovilResumen) => {
    const texto = [
      `Banco: ${v.cliente_banco}`,
      `Teléfono: ${v.cliente_telefono}`,
      `Cédula/RIF: ${v.cliente_cedula}`,
      `Titular: ${v.cliente_titular}`,
      `Monto Bs: ${v.vuelto_bs.toFixed(2)}`,
    ].join("\n");
    void navigator.clipboard.writeText(texto);
    setCopiadoDatos(true);
    setTimeout(() => setCopiadoDatos(false), 2500);
  };

  const confirmarPago = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!vueltoSel) return;
    if (!cuentaSalidaId) {
      setError("Selecciona el banco en Bolívares de salida.");
      return;
    }
    if (referenciaPago.trim().length < 2) {
      setError("Ingresa el número de referencia del Pago Móvil.");
      return;
    }
    setPagando(true);
    setError(null);
    setExito(null);
    try {
      const resp = await solicitarApi<{ mensaje: string }>(
        `/api/administracion/vueltos/${vueltoSel.id}/pagar`,
        {
          method: "POST",
          body: JSON.stringify({
            cuenta_salida_id: Number(cuentaSalidaId),
            referencia_pago: referenciaPago.trim(),
            comprobante_url: comprobanteUrl.trim(),
            tipo_tasa: tipoTasaPago,
            monto_bs_override:
              tipoTasaPago === "BS_EXACTO" ? Number(montoBsOverride || 0) : null,
          }),
        }
      );
      setExito(resp.mensaje);
      setVueltoSel(null);
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo confirmar el pago del vuelto."
      );
    } finally {
      setPagando(false);
    }
  };

  const resumen = data?.resumen;

  return (
    <div className="space-y-5">
      {/* KPIs */}
      {resumen && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <div className="rounded-2xl border border-amber-200 bg-amber-50/70 p-4">
            <p className="text-[11px] font-bold uppercase text-amber-800">
              Pendientes por Pagar
            </p>
            <p className="text-2xl font-black text-amber-950 mt-1">
              {resumen.total_pendientes}
            </p>
            <p className="text-xs text-amber-800 mt-0.5">
              {formatearUsd(resumen.total_pendiente_usd)} ·{" "}
              {formatearBs(resumen.total_pendiente_bs)}
            </p>
          </div>
          <div
            className={`rounded-2xl border p-4 ${
              resumen.total_vencidos > 0
                ? "border-red-300 bg-red-50"
                : "border-slate-200 bg-white"
            }`}
          >
            <p className="text-[11px] font-bold uppercase text-red-700">
              Vencidos (&gt; 11:00 AM plazo)
            </p>
            <p className="text-2xl font-black text-red-800 mt-1">
              {resumen.total_vencidos}
            </p>
            <p className="text-xs text-slate-500 mt-0.5">
              En plazo: {resumen.total_en_plazo}
            </p>
          </div>
          <div className="rounded-2xl border border-emerald-200 bg-emerald-50/70 p-4">
            <p className="text-[11px] font-bold uppercase text-emerald-800">
              Pagados Hoy
            </p>
            <p className="text-2xl font-black text-emerald-950 mt-1">
              {resumen.total_pagados_hoy}
            </p>
            <p className="text-xs text-emerald-800 mt-0.5">
              {formatearBs(resumen.total_pagado_hoy_bs)}
            </p>
          </div>
          <div className="rounded-2xl border border-slate-200 bg-white p-4">
            <p className="text-[11px] font-bold uppercase text-slate-500">
              Regla de Plazo
            </p>
            <p className="text-xs font-semibold text-slate-700 mt-1.5 leading-relaxed">
              Lun–Jue: hasta mañana 11:00 AM · Vie–Dom: hasta lunes 11:00 AM.
              No bloquea el Cierre Diario.
            </p>
          </div>
        </div>
      )}

      {error && (
        <div className="rounded-xl bg-red-50 border border-red-200 p-3 text-xs text-red-700 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-3 text-xs text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* Filtros */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          {(
            [
              ["PENDIENTE", "Pendientes"],
              ["PAGADO", "Pagados"],
              ["", "Todos"],
            ] as const
          ).map(([val, lbl]) => (
            <button
              key={lbl}
              type="button"
              onClick={() => setFiltroEstado(val)}
              className={`px-3 py-1.5 rounded-xl text-xs font-bold cursor-pointer ${
                filtroEstado === val
                  ? "bg-[#003566] text-white"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              {lbl}
            </button>
          ))}
        </div>
        <button
          type="button"
          onClick={() => void cargar()}
          className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
        >
          Actualizar
        </button>
      </div>

      {/* Tabla */}
      <div className="rounded-2xl border border-slate-200 bg-white overflow-x-auto">
        {cargando ? (
          <div className="p-8 text-center text-slate-500 text-sm flex items-center justify-center gap-2">
            <Loader2 className="w-4 h-4 animate-spin" />
            Cargando solicitudes de vueltos...
          </div>
        ) : !data || data.items.length === 0 ? (
          <div className="p-8 text-center text-slate-500 text-sm">
            No hay vueltos en Bs para el filtro seleccionado.
          </div>
        ) : (
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3">Código / Nota</th>
                <th className="px-4 py-3">Tienda / Recibido</th>
                <th className="px-4 py-3">Vuelto (Bloqueado)</th>
                <th className="px-4 py-3">Pago Móvil Cliente</th>
                <th className="px-4 py-3">Estado / Plazo</th>
                <th className="px-4 py-3 text-right">Acción</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.items.map((v) => (
                <tr key={v.id} className="hover:bg-slate-50/70">
                  <td className="px-4 py-3">
                    <p className="font-mono font-black text-[#003566]">
                      {v.codigo} · {v.numero_nota}
                    </p>
                    <p className="text-[11px] text-slate-500">
                      {v.fecha_venta} · {v.solicitado_por_nombre}
                    </p>
                  </td>
                  <td className="px-4 py-3">
                    <p className="font-bold text-slate-800">{v.sucursal_nombre}</p>
                    <p className="text-[11px] text-slate-500">
                      {v.metodo_recibido}: {formatearUsd(v.monto_recibido_usd)} (Venta{" "}
                      {formatearUsd(v.monto_venta_usd)})
                    </p>
                  </td>
                  <td className="px-4 py-3">
                    <p className="font-black text-emerald-700 text-sm">
                      {formatearBs(v.vuelto_bs)}
                    </p>
                    <p className="text-[11px] text-slate-500">
                      {formatearUsd(v.vuelto_usd)} × USDT{" "}
                      {formatearBs(v.tasa_usdt_aplicada)}
                    </p>
                  </td>
                  <td className="px-4 py-3">
                    <p className="font-bold text-slate-800">{v.cliente_titular}</p>
                    <p className="text-[11px] text-slate-600 font-mono">
                      {v.cliente_banco} · {v.cliente_telefono} · {v.cliente_cedula}
                    </p>
                  </td>
                  <td className="px-4 py-3">
                    {v.estado === "PAGADO" ? (
                      <div>
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 font-bold text-[11px]">
                          <CheckCircle2 className="w-3 h-3" />
                          PAGADO
                        </span>
                        <p className="text-[11px] text-slate-500 mt-1">
                          {v.cuenta_salida_nombre} · Ref {v.referencia_pago}
                        </p>
                      </div>
                    ) : v.esta_vencido ? (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-red-600 text-white font-bold text-[11px]">
                        <AlertTriangle className="w-3 h-3" />
                        {v.etiqueta_estado}
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-100 text-amber-900 font-bold text-[11px]">
                        <Clock className="w-3 h-3" />
                        {v.etiqueta_estado}
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-right">
                    {v.estado === "PENDIENTE" && esAdmin ? (
                      <button
                        type="button"
                        onClick={() => abrirPago(v)}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white font-bold text-xs cursor-pointer"
                      >
                        <Send className="w-3.5 h-3.5" />
                        Registrar Pago
                      </button>
                    ) : (
                      <span className="text-slate-400">—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* Modal Directo de Registro de Salida (datos bloqueados desde Ventas) */}
      {vueltoSel && (
        <div className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-lg rounded-2xl bg-white shadow-2xl border border-slate-200 overflow-hidden">
            <div className="bg-[#003566] px-5 py-4 text-white flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Smartphone className="w-5 h-5 text-sky-300" />
                <div>
                  <h3 className="text-sm font-black">
                    Confirmar Pago de Vuelto · {vueltoSel.codigo}
                  </h3>
                  <p className="text-[11px] text-sky-100">
                    Nota {vueltoSel.numero_nota} · {vueltoSel.sucursal_nombre}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setVueltoSel(null)}
                className="p-1 rounded-lg hover:bg-white/10 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={confirmarPago} className="p-5 space-y-4 text-xs">
              {/* Selector de modalidad de tasa para pagar el vuelto */}
              <div className="space-y-2">
                <p className="text-[10px] font-bold uppercase text-slate-600">
                  Modalidad de cálculo en Bs al pagar
                </p>
                <div className="grid grid-cols-4 gap-1.5">
                  {(
                    [
                      { id: "ORIGINAL", label: "Original" },
                      { id: "USDT", label: "Tasa USDT" },
                      { id: "BCV", label: "Tasa BCV" },
                      { id: "BS_EXACTO", label: "Bs Exacto" },
                    ] as const
                  ).map((op) => (
                    <button
                      key={op.id}
                      type="button"
                      onClick={() => setTipoTasaPago(op.id)}
                      className={`px-2 py-1.5 rounded-lg text-[11px] font-bold border cursor-pointer ${
                        tipoTasaPago === op.id
                          ? "bg-[#003566] text-white border-[#003566]"
                          : "bg-white text-slate-700 border-slate-300 hover:bg-slate-50"
                      }`}
                    >
                      {op.label}
                    </button>
                  ))}
                </div>
                {tipoTasaPago === "BS_EXACTO" && (
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    required
                    value={montoBsOverride}
                    onChange={(e) => setMontoBsOverride(e.target.value)}
                    placeholder="Monto exacto en Bs a transferir"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-bold"
                  />
                )}
              </div>

              {/* Montos calculados */}
              <div className="rounded-xl bg-slate-50 border border-slate-200 p-3.5 grid grid-cols-3 gap-2">
                <div>
                  <p className="text-[10px] font-bold uppercase text-slate-500">
                    Vuelto USD
                  </p>
                  <p className="text-sm font-black text-slate-900">
                    {formatearUsd(vueltoSel.vuelto_usd)}
                  </p>
                </div>
                <div>
                  <p className="text-[10px] font-bold uppercase text-slate-500">
                    Tasa Aplicada
                  </p>
                  <p className="text-sm font-black text-slate-900">
                    {tipoTasaPago === "BCV"
                      ? formatearBs(data?.tasa_bcv_hoy || vueltoSel.tasa_usdt_aplicada)
                      : tipoTasaPago === "USDT"
                        ? formatearBs(data?.tasa_usdt_hoy || vueltoSel.tasa_usdt_aplicada)
                        : formatearBs(vueltoSel.tasa_usdt_aplicada)}
                  </p>
                </div>
                <div>
                  <p className="text-[10px] font-bold uppercase text-emerald-700">
                    Total a Enviar Bs
                  </p>
                  <p className="text-base font-black text-emerald-700">
                    {formatearBs(calcularMontoBsFinal(vueltoSel))}
                  </p>
                </div>
              </div>

              {/* Datos Pago Móvil cliente + Copiar */}
              <div className="rounded-xl bg-sky-50/70 border border-sky-200 p-3.5 flex items-start justify-between gap-3">
                <div className="space-y-0.5">
                  <p className="text-[10px] font-black uppercase text-[#003566]">
                    Datos Pago Móvil del Cliente
                  </p>
                  <p className="font-bold text-slate-900">
                    {vueltoSel.cliente_titular}
                  </p>
                  <p className="font-mono text-slate-700">
                    {vueltoSel.cliente_banco} · {vueltoSel.cliente_telefono} ·{" "}
                    {vueltoSel.cliente_cedula}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => copiarDatosPm(vueltoSel)}
                  className="shrink-0 inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-white border border-sky-300 text-[#003566] font-bold text-[11px] hover:bg-sky-100 cursor-pointer"
                >
                  {copiadoDatos ? (
                    <>
                      <Check className="w-3.5 h-3.5 text-emerald-600" />
                      Copiado
                    </>
                  ) : (
                    <>
                      <Copy className="w-3.5 h-3.5" />
                      Copiar datos Pago Móvil
                    </>
                  )}
                </button>
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Banco en Bs de Salida *
                </label>
                <select
                  required
                  value={cuentaSalidaId}
                  onChange={(e) => setCuentaSalidaId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                >
                  {(data?.cuentas_bs_disponibles || []).map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.nombre}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Referencia del Pago Móvil *
                </label>
                <input
                  type="text"
                  required
                  minLength={2}
                  value={referenciaPago}
                  onChange={(e) => setReferenciaPago(e.target.value)}
                  placeholder="Ej. 00458912"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
                />
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Enlace de Comprobante (opcional)
                </label>
                <input
                  type="text"
                  value={comprobanteUrl}
                  onChange={(e) => setComprobanteUrl(e.target.value)}
                  placeholder="URL de captura o referencia interna"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setVueltoSel(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold text-slate-700 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={pagando}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-black cursor-pointer disabled:opacity-50"
                >
                  <CheckCircle2 className="w-4 h-4" />
                  {pagando ? "Confirmando..." : "Confirmar Pago de Vuelto"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
