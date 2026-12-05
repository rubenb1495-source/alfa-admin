"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Building2,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  CreditCard,
  LayoutGrid,
  List,
  Loader2,
  MessageCircle,
  RefreshCw,
  Search,
  Send,
  Smartphone,
  Sparkles,
  TrendingUp,
  Wallet,
  X,
} from "lucide-react";
import {
  ErrorApi,
  formatearBs,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { VueltoPagoMovilResumen } from "@/tipos/finanzas";

import { usarAutoRefresco } from "@/lib/autoSync";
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

function normalizarTelefonoWhatsApp(tel: string): string {
  const digitos = (tel || "").replace(/\D/g, "");
  if (!digitos) return "";
  if (digitos.startsWith("58")) return digitos;
  if (digitos.startsWith("0")) return `58${digitos.slice(1)}`;
  return `58${digitos}`;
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
  const [busqueda, setBusqueda] = useState("");
  const [filtroSucursal, setFiltroSucursal] = useState<string>("TODAS");
  const [vista, setVista] = useState<"TARJETAS" | "TABLA">("TARJETAS");
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [ultimoPagoWa, setUltimoPagoWa] = useState<{ url: string; cliente: string } | null>(null);

  // Modal de pago directo
  const [vueltoSel, setVueltoSel] = useState<VueltoPagoMovilResumen | null>(null);
  const [cuentaSalidaId, setCuentaSalidaId] = useState("");
  const [referenciaPago, setReferenciaPago] = useState("");
  const [comprobanteUrl, setComprobanteUrl] = useState("");
  const [tipoTasaPago, setTipoTasaPago] = useState<"ORIGINAL" | "USDT" | "BCV" | "BS_EXACTO">("ORIGINAL");
  const [montoBsOverride, setMontoBsOverride] = useState("");
  const [pagando, setPagando] = useState(false);
  const [copiadoKey, setCopiadoKey] = useState<string | null>(null);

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

  usarAutoRefresco(cargar);

  const copiarTexto = (clave: string, valor: string) => {
    void navigator.clipboard.writeText(valor);
    setCopiadoKey(clave);
    setTimeout(() => setCopiadoKey((prev) => (prev === clave ? null : prev)), 2000);
  };

  const abrirPago = (v: VueltoPagoMovilResumen) => {
    setVueltoSel(v);
    setReferenciaPago("");
    setComprobanteUrl("");
    setTipoTasaPago("ORIGINAL");
    setMontoBsOverride(String(v.vuelto_bs.toFixed(2)));
    setError(null);
    if (data && data.cuentas_bs_disponibles.length > 0 && !cuentaSalidaId) {
      setCuentaSalidaId(String(data.cuentas_bs_disponibles[0].id));
    }
  };

  const calcularMontoBsFinal = (v: VueltoPagoMovilResumen): { montoBs: number; tasaUsada: number } => {
    const tasaUsdtHoy = data?.tasa_usdt_hoy || v.tasa_usdt_aplicada;
    const tasaBcvHoy = data?.tasa_bcv_hoy || 0;
    if (tipoTasaPago === "USDT" && tasaUsdtHoy > 0) {
      return {
        montoBs: Math.round(v.vuelto_usd * tasaUsdtHoy * 100) / 100,
        tasaUsada: tasaUsdtHoy,
      };
    }
    if (tipoTasaPago === "BCV" && tasaBcvHoy > 0) {
      return {
        montoBs: Math.round(v.vuelto_usd * tasaBcvHoy * 100) / 100,
        tasaUsada: tasaBcvHoy,
      };
    }
    if (tipoTasaPago === "BS_EXACTO") {
      const n = Number(montoBsOverride);
      const val = Number.isFinite(n) && n > 0 ? Math.round(n * 100) / 100 : v.vuelto_bs;
      return {
        montoBs: val,
        tasaUsada: v.vuelto_usd > 0 ? val / v.vuelto_usd : 0,
      };
    }
    return { montoBs: v.vuelto_bs, tasaUsada: v.tasa_usdt_aplicada };
  };

  const copiarDatosPm = (v: VueltoPagoMovilResumen, montoBsPersonalizado?: number) => {
    const montoFinal = montoBsPersonalizado ?? v.vuelto_bs;
    const texto = [
      `Nota: ${v.numero_nota} (${v.codigo})`,
      `Titular: ${v.cliente_titular}`,
      `Banco: ${v.cliente_banco}`,
      `Teléfono: ${v.cliente_telefono}`,
      `Cédula/RIF: ${v.cliente_cedula}`,
      `Monto Bs: ${montoFinal.toFixed(2)}`,
    ].join("\n");
    copiarTexto(`pm-${v.id}`, texto);
  };

  const urlWhatsApp = (v: VueltoPagoMovilResumen, ref?: string, montoBs?: number) => {
    const tel = normalizarTelefonoWhatsApp(v.cliente_telefono);
    if (!tel) return "";
    const montoStr = formatearBs(montoBs ?? v.vuelto_bs);
    const msg =
      v.estado === "PAGADO" || ref
        ? `Hola ${v.cliente_titular}, te confirmamos desde Alfa Importaciones el Pago Móvil de tu vuelto (${v.numero_nota}) por ${montoStr}${ref ? ` · Ref: ${ref}` : ""}. ¡Gracias por tu compra!`
        : `Hola ${v.cliente_titular}, te escribimos de Alfa Importaciones respecto a tu vuelto por Pago Móvil (${v.numero_nota}) de ${montoStr}.`;
    return `https://wa.me/${tel}?text=${encodeURIComponent(msg)}`;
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
    const { montoBs: montoBsFinal } = calcularMontoBsFinal(vueltoSel);
    setPagando(true);
    setError(null);
    setExito(null);
    setUltimoPagoWa(null);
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
      const wa = urlWhatsApp(vueltoSel, referenciaPago.trim(), montoBsFinal);
      if (wa) {
        setUltimoPagoWa({ url: wa, cliente: vueltoSel.cliente_titular });
      }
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

  const sucursalesDisponibles = useMemo(() => {
    const set = new Set<string>();
    (data?.items || []).forEach((v) => {
      if (v.sucursal_nombre) set.add(v.sucursal_nombre);
    });
    return Array.from(set).sort();
  }, [data]);

  const itemsFiltrados = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    return (data?.items || []).filter((v) => {
      if (filtroSucursal !== "TODAS" && v.sucursal_nombre !== filtroSucursal) {
        return false;
      }
      if (!q) return true;
      return [
        v.codigo,
        v.numero_nota,
        v.cliente_titular,
        v.cliente_banco,
        v.cliente_telefono,
        v.cliente_cedula,
        v.sucursal_nombre,
        v.referencia_pago || "",
      ]
        .join(" ")
        .toLowerCase()
        .includes(q);
    });
  }, [data, busqueda, filtroSucursal]);

  const progresoPct = useMemo(() => {
    if (!resumen) return 0;
    const base = resumen.total_pendientes + resumen.total_pagados_hoy;
    if (base <= 0) return 100;
    return Math.min(100, Math.round((resumen.total_pagados_hoy / base) * 100));
  }, [resumen]);

  return (
    <div className="space-y-5">
      {/* Cabecera dinámica Alfa */}
      <div className="rounded-2xl border border-[#003566]/20 bg-gradient-to-r from-blue-50/90 via-white to-slate-50 p-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-11 h-11 rounded-2xl bg-[#003566] text-white flex items-center justify-center shadow-sm">
              <Smartphone className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-base sm:text-lg font-black text-slate-900">
                  Centro de Vueltos · Pago Móvil Bs
                </h2>
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold bg-[#003566]/10 text-[#003566]">
                  <Sparkles className="w-3 h-3" /> En vivo
                </span>
              </div>
              <p className="text-xs text-slate-600 mt-0.5">
                Copia individual en 1 clic, selección de tasa (USDT / BCV / Bs exacto) y confirmación directa por WhatsApp.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {(data?.tasa_usdt_hoy ?? 0) > 0 && (
              <div className="px-3 py-1.5 rounded-xl bg-white border border-slate-200 shadow-2xs text-xs">
                <span className="text-[10px] font-bold uppercase text-slate-400 mr-1.5">USDT</span>
                <span className="font-black text-[#003566] tabular-nums">
                  Bs {Number(data?.tasa_usdt_hoy).toFixed(2)}
                </span>
              </div>
            )}
            {(data?.tasa_bcv_hoy ?? 0) > 0 && (
              <div className="px-3 py-1.5 rounded-xl bg-white border border-slate-200 shadow-2xs text-xs">
                <span className="text-[10px] font-bold uppercase text-slate-400 mr-1.5">BCV</span>
                <span className="font-black text-slate-900 tabular-nums">
                  Bs {Number(data?.tasa_bcv_hoy).toFixed(2)}
                </span>
              </div>
            )}
            <button
              type="button"
              onClick={() => void cargar()}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-300 bg-white text-xs font-bold text-slate-800 hover:border-[#003566] hover:text-[#003566] transition-colors cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin text-[#003566]" : ""}`} />
              Actualizar
            </button>
          </div>
        </div>

        {resumen && (
          <div className="mt-4 pt-3 border-t border-[#003566]/10">
            <div className="flex items-center justify-between text-[11px] font-bold mb-1.5">
              <span className="text-slate-600 flex items-center gap-1.5">
                <TrendingUp className="w-3.5 h-3.5 text-[#003566]" />
                Avance de liquidación del día
              </span>
              <span className="text-slate-900 tabular-nums">
                {resumen.total_pagados_hoy} pagados hoy · {resumen.total_pendientes} pendientes ({progresoPct}%)
              </span>
            </div>
            <div className="h-2 w-full rounded-full bg-slate-200/80 overflow-hidden">
              <div
                className="h-full rounded-full bg-gradient-to-r from-[#003566] to-emerald-500 transition-all duration-500"
                style={{ width: `${progresoPct}%` }}
              />
            </div>
          </div>
        )}
      </div>

      {/* KPIs Interactivos */}
      {resumen && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <button
            type="button"
            onClick={() => setFiltroEstado("PENDIENTE")}
            className={`text-left rounded-2xl border p-4 transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md cursor-pointer ${
              filtroEstado === "PENDIENTE"
                ? "border-amber-500 bg-amber-50 ring-2 ring-amber-500/20"
                : "border-amber-200 bg-amber-50/50"
            }`}
          >
            <div className="flex items-center justify-between">
              <p className="text-[11px] font-bold uppercase text-amber-800">Pendientes</p>
              <Wallet className="w-4 h-4 text-amber-600" />
            </div>
            <p className="text-2xl font-black text-amber-950 mt-1 tabular-nums">
              {resumen.total_pendientes}
            </p>
            <p className="text-xs font-semibold text-amber-800 mt-0.5 tabular-nums">
              {formatearUsd(resumen.total_pendiente_usd)} · {formatearBs(resumen.total_pendiente_bs)}
            </p>
          </button>

          <button
            type="button"
            onClick={() => setFiltroEstado("PENDIENTE")}
            className={`text-left rounded-2xl border p-4 transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md cursor-pointer ${
              resumen.total_vencidos > 0
                ? "border-red-300 bg-red-50/90"
                : "border-slate-200 bg-white"
            }`}
          >
            <div className="flex items-center justify-between">
              <p className="text-[11px] font-bold uppercase text-red-700">Vencidos (&gt; 11 AM)</p>
              <span className="relative flex h-2.5 w-2.5">
                {resumen.total_vencidos > 0 && (
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-red-400 opacity-75" />
                )}
                <span
                  className={`relative inline-flex rounded-full h-2.5 w-2.5 ${
                    resumen.total_vencidos > 0 ? "bg-red-600" : "bg-emerald-500"
                  }`}
                />
              </span>
            </div>
            <p className="text-2xl font-black text-red-800 mt-1 tabular-nums">
              {resumen.total_vencidos}
            </p>
            <p className="text-xs text-slate-600 mt-0.5 tabular-nums">
              En plazo: {resumen.total_en_plazo}
            </p>
          </button>

          <button
            type="button"
            onClick={() => setFiltroEstado("PAGADO")}
            className={`text-left rounded-2xl border p-4 transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md cursor-pointer ${
              filtroEstado === "PAGADO"
                ? "border-emerald-500 bg-emerald-50 ring-2 ring-emerald-500/20"
                : "border-emerald-200 bg-emerald-50/50"
            }`}
          >
            <div className="flex items-center justify-between">
              <p className="text-[11px] font-bold uppercase text-emerald-800">Pagados Hoy</p>
              <CheckCircle2 className="w-4 h-4 text-emerald-600" />
            </div>
            <p className="text-2xl font-black text-emerald-950 mt-1 tabular-nums">
              {resumen.total_pagados_hoy}
            </p>
            <p className="text-xs font-semibold text-emerald-800 mt-0.5 tabular-nums">
              {formatearBs(resumen.total_pagado_hoy_bs)}
            </p>
          </button>

          <div className="rounded-2xl border border-slate-200 bg-white p-4">
            <div className="flex items-center justify-between">
              <p className="text-[11px] font-bold uppercase text-slate-500">Regla de Plazo</p>
              <Clock className="w-4 h-4 text-slate-400" />
            </div>
            <p className="text-xs font-medium text-slate-700 mt-1.5 leading-relaxed">
              Lun–Jue: mañana 11:00 AM · Vie–Dom: lunes 11:00 AM. No bloquea el Cierre Diario.
            </p>
          </div>
        </div>
      )}

      {error && (
        <div className="rounded-xl bg-red-50 border border-red-200 p-3.5 text-xs text-red-700 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-3.5 text-xs text-emerald-800 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600" />
            <span className="font-medium">{exito}</span>
          </div>
          {ultimoPagoWa && (
            <a
              href={ultimoPagoWa.url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-[11px] transition-colors"
            >
              <MessageCircle className="w-3.5 h-3.5" />
              Avisar por WhatsApp a {ultimoPagoWa.cliente}
            </a>
          )}
        </div>
      )}

      {/* Barra de controles */}
      <div className="rounded-2xl border border-slate-200 bg-white p-3.5 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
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
              className={`px-3.5 py-1.5 rounded-xl text-xs font-bold cursor-pointer transition-all ${
                filtroEstado === val
                  ? "bg-[#003566] text-white shadow-xs"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              {lbl}
            </button>
          ))}

          {sucursalesDisponibles.length > 1 && (
            <div className="flex items-center gap-1 pl-2 border-l border-slate-200">
              <Building2 className="w-3.5 h-3.5 text-slate-400" />
              <select
                value={filtroSucursal}
                onChange={(e) => setFiltroSucursal(e.target.value)}
                className="text-xs font-semibold text-slate-700 bg-transparent focus:outline-none cursor-pointer"
              >
                <option value="TODAS">Todas las sedes</option>
                {sucursalesDisponibles.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        <div className="flex items-center gap-2 flex-1 sm:flex-initial justify-end">
          <div className="relative flex-1 sm:w-64">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              placeholder="Buscar titular, nota, banco, tel..."
              className="w-full pl-8 pr-3 py-1.5 rounded-xl border border-slate-200 bg-slate-50 focus:bg-white focus:border-[#003566] focus:outline-none text-xs transition-colors"
            />
          </div>

          <div className="inline-flex rounded-xl border border-slate-200 bg-slate-100 p-0.5">
            <button
              type="button"
              onClick={() => setVista("TARJETAS")}
              title="Vista Tarjetas"
              className={`p-1.5 rounded-lg cursor-pointer transition-colors ${
                vista === "TARJETAS"
                  ? "bg-white text-[#003566] shadow-2xs"
                  : "text-slate-500 hover:text-slate-800"
              }`}
            >
              <LayoutGrid className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={() => setVista("TABLA")}
              title="Vista Tabla"
              className={`p-1.5 rounded-lg cursor-pointer transition-colors ${
                vista === "TABLA"
                  ? "bg-white text-[#003566] shadow-2xs"
                  : "text-slate-500 hover:text-slate-800"
              }`}
            >
              <List className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </div>

      {/* Contenido Principal */}
      {cargando ? (
        <div className="bg-white rounded-2xl border border-slate-200 p-10 text-center text-xs text-slate-500 flex items-center justify-center gap-2">
          <Loader2 className="w-4 h-4 animate-spin text-[#003566]" />
          Cargando solicitudes de vueltos...
        </div>
      ) : itemsFiltrados.length === 0 ? (
        <div className="bg-white rounded-2xl border border-dashed border-slate-300 p-12 text-center space-y-2">
          <div className="w-12 h-12 rounded-2xl bg-blue-50 text-[#003566] mx-auto flex items-center justify-center">
            <CheckCircle2 className="w-6 h-6" />
          </div>
          <p className="text-sm font-bold text-slate-900">
            No hay vueltos en Bs para este filtro
          </p>
          <p className="text-xs text-slate-500">
            Prueba cambiando el estado o limpiando el buscador.
          </p>
        </div>
      ) : vista === "TARJETAS" ? (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {itemsFiltrados.map((v) => {
            const waUrl = urlWhatsApp(v, v.referencia_pago);
            const bordeIzq =
              v.estado === "PAGADO"
                ? "border-l-emerald-500"
                : v.esta_vencido
                  ? "border-l-red-500"
                  : "border-l-[#003566]";

            return (
              <div
                key={v.id}
                className={`rounded-2xl bg-white border border-slate-200 border-l-4 ${bordeIzq} p-4 shadow-2xs hover:shadow-md transition-all duration-200 flex flex-col justify-between gap-3.5`}
              >
                <div className="space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-1.5">
                        <span className="font-mono font-black text-sm text-slate-900">
                          {v.numero_nota}
                        </span>
                        <span className="px-2 py-0.5 rounded-md bg-slate-100 text-[10px] font-bold text-slate-600">
                          {v.sucursal_nombre}
                        </span>
                      </div>
                      <p className="text-xs font-bold text-slate-800 mt-1">
                        {v.cliente_titular}
                      </p>
                      <p className="text-[10px] text-slate-500 font-mono">{v.codigo}</p>
                    </div>

                    {v.estado === "PAGADO" ? (
                      <span className="px-2.5 py-1 rounded-full text-[10px] font-black bg-emerald-100 text-emerald-800">
                        PAGADO
                      </span>
                    ) : v.esta_vencido ? (
                      <span className="px-2.5 py-1 rounded-full text-[10px] font-black bg-red-100 text-red-700 animate-pulse">
                        VENCIDO
                      </span>
                    ) : (
                      <span className="px-2.5 py-1 rounded-full text-[10px] font-black bg-amber-100 text-amber-900">
                        PENDIENTE
                      </span>
                    )}
                  </div>

                  {/* Monto destacado */}
                  <div className="rounded-xl bg-blue-50/70 border border-[#003566]/15 p-3 flex items-center justify-between gap-2">
                    <div>
                      <p className="text-[10px] font-bold uppercase text-[#003566]">
                        Monto a transferir
                      </p>
                      <p className="text-xl font-black text-[#003566] tabular-nums leading-tight">
                        {formatearBs(v.vuelto_bs)}
                      </p>
                      <p className="text-[11px] font-semibold text-slate-600 tabular-nums mt-0.5">
                        {formatearUsd(v.vuelto_usd)} · Tasa {v.tasa_usdt_aplicada.toFixed(2)}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => copiarTexto(`bs-${v.id}`, v.vuelto_bs.toFixed(2))}
                      className="px-2.5 py-1.5 rounded-lg bg-white border border-[#003566]/30 text-[11px] font-bold text-[#003566] hover:bg-[#003566] hover:text-white transition-colors cursor-pointer inline-flex items-center gap-1"
                    >
                      {copiadoKey === `bs-${v.id}` ? (
                        <Check className="w-3 h-3" />
                      ) : (
                        <Copy className="w-3 h-3" />
                      )}
                      {copiadoKey === `bs-${v.id}` ? "Bs copiado" : "Copiar Bs"}
                    </button>
                  </div>

                  {/* Chips clickeables */}
                  <div className="grid grid-cols-1 gap-1.5 text-[11px]">
                    {[
                      { k: `bco-${v.id}`, lbl: "Banco", val: v.cliente_banco || "—" },
                      { k: `tel-${v.id}`, lbl: "Teléfono", val: v.cliente_telefono || "—" },
                      { k: `ced-${v.id}`, lbl: "Cédula/RIF", val: v.cliente_cedula || "—" },
                    ].map((campo) => (
                      <button
                        key={campo.k}
                        type="button"
                        onClick={() => copiarTexto(campo.k, campo.val)}
                        className="w-full flex items-center justify-between px-2.5 py-1.5 rounded-lg bg-slate-50 hover:bg-slate-100 transition-colors text-left cursor-pointer"
                      >
                        <span className="text-slate-500 font-semibold">{campo.lbl}</span>
                        <span className="font-mono font-bold text-slate-900 inline-flex items-center gap-1.5">
                          {campo.val}
                          {copiadoKey === campo.k ? (
                            <Check className="w-3 h-3 text-emerald-600" />
                          ) : (
                            <Copy className="w-3 h-3 text-slate-400" />
                          )}
                        </span>
                      </button>
                    ))}
                  </div>

                  <div className="flex items-center justify-between text-[11px] text-slate-500 pt-0.5">
                    <span className="inline-flex items-center gap-1 font-mono">
                      <Clock className="w-3 h-3 text-[#003566]" />
                      Límite: {v.fecha_limite_pago.slice(0, 16).replace("T", " ")}
                    </span>
                    {v.referencia_pago && (
                      <span className="font-mono font-bold text-emerald-700">
                        Ref: {v.referencia_pago}
                      </span>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-2 pt-2 border-t border-slate-100">
                  <button
                    type="button"
                    onClick={() => copiarDatosPm(v)}
                    className="flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 bg-white text-xs font-bold text-slate-800 hover:bg-slate-50 cursor-pointer transition-colors"
                  >
                    {copiadoKey === `pm-${v.id}` ? (
                      <Check className="w-3.5 h-3.5 text-emerald-600" />
                    ) : (
                      <Copy className="w-3.5 h-3.5" />
                    )}
                    {copiadoKey === `pm-${v.id}` ? "Copiado" : "Copiar PM"}
                  </button>

                  {waUrl && (
                    <a
                      href={waUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      title="Abrir WhatsApp del cliente"
                      className="inline-flex items-center justify-center p-2 rounded-xl border border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-600 hover:text-white transition-colors"
                    >
                      <MessageCircle className="w-4 h-4" />
                    </a>
                  )}

                  {esAdmin && v.estado === "PENDIENTE" && (
                    <button
                      type="button"
                      onClick={() => abrirPago(v)}
                      className="flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-[#003566] hover:bg-[#00284d] text-white text-xs font-bold shadow-xs cursor-pointer transition-colors"
                    >
                      <Send className="w-3.5 h-3.5" />
                      Pagar
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="rounded-2xl border border-slate-200 bg-white overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3">Nota / Sede</th>
                <th className="px-4 py-3">Pago Móvil Cliente</th>
                <th className="px-4 py-3 text-right">Vuelto USD</th>
                <th className="px-4 py-3 text-right">Tasa</th>
                <th className="px-4 py-3 text-right">Monto Bs</th>
                <th className="px-4 py-3">Estado / Plazo</th>
                <th className="px-4 py-3 text-right">Acciones</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {itemsFiltrados.map((v) => {
                const waUrl = urlWhatsApp(v, v.referencia_pago);
                return (
                  <tr key={v.id} className="hover:bg-slate-50/70 transition-colors">
                    <td className="px-4 py-3">
                      <p className="font-mono font-bold text-slate-900">{v.numero_nota}</p>
                      <p className="text-[11px] text-slate-500">{v.sucursal_nombre}</p>
                    </td>
                    <td className="px-4 py-3">
                      <p className="font-semibold text-slate-900">{v.cliente_titular}</p>
                      <p className="text-[11px] text-slate-600 font-mono">
                        {v.cliente_banco} · {v.cliente_telefono} · {v.cliente_cedula}
                      </p>
                    </td>
                    <td className="px-4 py-3 text-right font-semibold tabular-nums">
                      {formatearUsd(v.vuelto_usd)}
                    </td>
                    <td className="px-4 py-3 text-right text-slate-600 tabular-nums">
                      Bs {v.tasa_usdt_aplicada.toFixed(2)}
                    </td>
                    <td className="px-4 py-3 text-right font-black text-[#003566] tabular-nums">
                      {formatearBs(v.vuelto_bs)}
                    </td>
                    <td className="px-4 py-3">
                      {v.estado === "PAGADO" ? (
                        <div>
                          <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-800">
                            PAGADO
                          </span>
                          {v.referencia_pago && (
                            <p className="text-[10px] text-slate-500 font-mono mt-0.5">
                              Ref: {v.referencia_pago}
                            </p>
                          )}
                        </div>
                      ) : v.esta_vencido ? (
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-red-100 text-red-700">
                          VENCIDO
                        </span>
                      ) : (
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-100 text-amber-900">
                          PENDIENTE
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => copiarDatosPm(v)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-300 bg-white text-[11px] font-semibold text-slate-800 hover:bg-slate-50 cursor-pointer"
                        >
                          {copiadoKey === `pm-${v.id}` ? (
                            <Check className="w-3 h-3 text-emerald-600" />
                          ) : (
                            <Copy className="w-3 h-3" />
                          )}
                          {copiadoKey === `pm-${v.id}` ? "Copiado" : "Copiar PM"}
                        </button>
                        {waUrl && (
                          <a
                            href={waUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center p-1.5 rounded-lg border border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-600 hover:text-white transition-colors"
                          >
                            <MessageCircle className="w-3.5 h-3.5" />
                          </a>
                        )}
                        {esAdmin && v.estado === "PENDIENTE" && (
                          <button
                            type="button"
                            onClick={() => abrirPago(v)}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#003566] text-white text-[11px] font-bold hover:bg-[#00284d] cursor-pointer"
                          >
                            <Send className="w-3 h-3" />
                            Pagar
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {/* Modal confirmar pago */}
      {vueltoSel && (() => {
        const { montoBs: montoBsFinal, tasaUsada } = calcularMontoBsFinal(vueltoSel);
        const tasaUsdtHoy = data?.tasa_usdt_hoy || vueltoSel.tasa_usdt_aplicada;
        const tasaBcvHoy = data?.tasa_bcv_hoy || 0;
        const cuentasBs = data?.cuentas_bs_disponibles || [];

        return (
          <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-[2px] flex items-center justify-center p-4">
            <div className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-2xl border border-slate-200 space-y-4 max-h-[92vh] overflow-y-auto">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <div className="w-9 h-9 rounded-xl bg-blue-50 text-[#003566] flex items-center justify-center">
                    <Smartphone className="w-5 h-5" />
                  </div>
                  <div>
                    <h3 className="text-base font-black text-slate-900">
                      Confirmar Pago Móvil de Vuelto
                    </h3>
                    <p className="text-[11px] text-slate-500">
                      {vueltoSel.cliente_titular} · {vueltoSel.numero_nota}
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setVueltoSel(null)}
                  className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-100 cursor-pointer"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>

              <div className="p-4 rounded-2xl bg-blue-50/80 border border-[#003566]/20 space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <p className="text-[10px] font-bold uppercase text-[#003566]">
                      Total a transferir por Pago Móvil
                    </p>
                    <p className="text-2xl font-black text-[#003566] tabular-nums">
                      {formatearBs(montoBsFinal)}
                    </p>
                    <p className="text-[11px] font-semibold text-slate-600 tabular-nums">
                      {formatearUsd(vueltoSel.vuelto_usd)} · Tasa aplicada: Bs {tasaUsada.toFixed(2)}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => copiarDatosPm(vueltoSel, montoBsFinal)}
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-[#003566]/30 bg-white text-xs font-bold text-[#003566] hover:bg-[#003566] hover:text-white transition-colors cursor-pointer"
                  >
                    {copiadoKey === `pm-${vueltoSel.id}` ? (
                      <Check className="w-3.5 h-3.5" />
                    ) : (
                      <Copy className="w-3.5 h-3.5" />
                    )}
                    {copiadoKey === `pm-${vueltoSel.id}` ? "Copiado" : "Copiar todo"}
                  </button>
                </div>

                <div className="grid grid-cols-3 gap-1.5 pt-1">
                  {[
                    { k: "m-tel", lbl: "Teléfono", val: vueltoSel.cliente_telefono },
                    { k: "m-ced", lbl: "Cédula", val: vueltoSel.cliente_cedula },
                    { k: "m-bs", lbl: "Monto Bs", val: montoBsFinal.toFixed(2) },
                  ].map((c) => (
                    <button
                      key={c.k}
                      type="button"
                      onClick={() => copiarTexto(c.k, c.val)}
                      className="px-2 py-1.5 rounded-lg bg-white/90 hover:bg-white border border-[#003566]/15 text-left cursor-pointer transition-colors"
                    >
                      <span className="block text-[9px] font-bold uppercase text-slate-400">
                        {copiadoKey === c.k ? "✓ Copiado" : c.lbl}
                      </span>
                      <span className="block text-[11px] font-mono font-bold text-slate-900 truncate">
                        {c.val}
                      </span>
                    </button>
                  ))}
                </div>
                <p className="text-[11px] font-mono text-slate-700">
                  Banco destino: <strong>{vueltoSel.cliente_banco}</strong>
                </p>
              </div>

              {/* Selector de tasa */}
              <div className="space-y-2">
                <p className="text-[11px] font-bold uppercase text-slate-500">
                  Tasa de devolución
                </p>
                <div className="grid grid-cols-4 gap-1.5">
                  <button
                    type="button"
                    onClick={() => setTipoTasaPago("ORIGINAL")}
                    className={`px-2 py-2 rounded-xl border text-[11px] font-bold cursor-pointer transition ${
                      tipoTasaPago === "ORIGINAL"
                        ? "bg-[#003566] border-[#003566] text-white shadow-xs"
                        : "bg-white border-slate-200 text-slate-800 hover:border-[#003566]/60"
                    }`}
                  >
                    Original
                  </button>
                  <button
                    type="button"
                    onClick={() => setTipoTasaPago("USDT")}
                    className={`px-2 py-2 rounded-xl border text-[11px] font-bold cursor-pointer transition ${
                      tipoTasaPago === "USDT"
                        ? "bg-[#003566] border-[#003566] text-white shadow-xs"
                        : "bg-white border-slate-200 text-slate-800 hover:border-[#003566]/60"
                    }`}
                  >
                    USDT
                    {tasaUsdtHoy > 0 && (
                      <span className="block text-[9px] font-normal opacity-85 tabular-nums">
                        {tasaUsdtHoy.toFixed(2)}
                      </span>
                    )}
                  </button>
                  <button
                    type="button"
                    disabled={tasaBcvHoy <= 0}
                    onClick={() => setTipoTasaPago("BCV")}
                    className={`px-2 py-2 rounded-xl border text-[11px] font-bold cursor-pointer transition disabled:opacity-40 ${
                      tipoTasaPago === "BCV"
                        ? "bg-[#003566] border-[#003566] text-white shadow-xs"
                        : "bg-white border-slate-200 text-slate-800 hover:border-[#003566]/60"
                    }`}
                  >
                    BCV
                    {tasaBcvHoy > 0 && (
                      <span className="block text-[9px] font-normal opacity-85 tabular-nums">
                        {tasaBcvHoy.toFixed(2)}
                      </span>
                    )}
                  </button>
                  <button
                    type="button"
                    onClick={() => setTipoTasaPago("BS_EXACTO")}
                    className={`px-2 py-2 rounded-xl border text-[11px] font-bold cursor-pointer transition ${
                      tipoTasaPago === "BS_EXACTO"
                        ? "bg-[#003566] border-[#003566] text-white shadow-xs"
                        : "bg-white border-slate-200 text-slate-800 hover:border-[#003566]/60"
                    }`}
                  >
                    Bs exacto
                  </button>
                </div>

                {tipoTasaPago === "BS_EXACTO" && (
                  <div>
                    <label className="block text-[11px] font-bold text-slate-800 mb-1">
                      Monto exacto en Bs a devolver *
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      min="0.01"
                      required
                      value={montoBsOverride}
                      onChange={(e) => setMontoBsOverride(e.target.value)}
                      placeholder="Ej. 450.00"
                      className="w-full px-3 py-2 rounded-xl border border-[#003566]/40 bg-white text-xs font-mono tabular-nums"
                    />
                  </div>
                )}
              </div>

              <form onSubmit={confirmarPago} className="space-y-3">
                <div>
                  <label className="block text-xs font-bold text-slate-800 mb-1.5 flex items-center gap-1.5">
                    <CreditCard className="w-3.5 h-3.5 text-[#003566]" />
                    Banco en Bs de salida *
                  </label>
                  {cuentasBs.length <= 4 ? (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                      {cuentasBs.map((c) => (
                        <button
                          key={c.id}
                          type="button"
                          onClick={() => setCuentaSalidaId(String(c.id))}
                          className={`px-3 py-2 rounded-xl border text-left text-xs font-bold cursor-pointer transition ${
                            cuentaSalidaId === String(c.id)
                              ? "border-[#003566] bg-blue-50 text-slate-900"
                              : "border-slate-200 bg-white text-slate-700 hover:border-slate-300"
                          }`}
                        >
                          {c.nombre}
                        </button>
                      ))}
                    </div>
                  ) : (
                    <select
                      required
                      value={cuentaSalidaId}
                      onChange={(e) => setCuentaSalidaId(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-xs"
                    >
                      {cuentasBs.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.nombre}
                        </option>
                      ))}
                    </select>
                  )}
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-bold text-slate-800 mb-1">
                      N° de Referencia Pago Móvil *
                    </label>
                    <input
                      type="text"
                      required
                      autoFocus
                      value={referenciaPago}
                      onChange={(e) => setReferenciaPago(e.target.value)}
                      placeholder="Ej. 00459182"
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 focus:border-[#003566] focus:outline-none text-xs font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-slate-800 mb-1">
                      URL Comprobante (opcional)
                    </label>
                    <input
                      type="text"
                      value={comprobanteUrl}
                      onChange={(e) => setComprobanteUrl(e.target.value)}
                      placeholder="https://..."
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 focus:border-[#003566] focus:outline-none text-xs"
                    />
                  </div>
                </div>

                <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
                  <button
                    type="button"
                    onClick={() => setVueltoSel(null)}
                    className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    disabled={pagando}
                    className="px-5 py-2 rounded-xl bg-[#003566] text-white text-xs font-bold hover:bg-[#00284d] disabled:opacity-50 shadow-xs cursor-pointer inline-flex items-center gap-1.5"
                  >
                    <Send className="w-3.5 h-3.5" />
                    {pagando ? "Registrando..." : "Confirmar Pago"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        );
      })()}
    </div>
  );
}
