"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowDown,
  ArrowUp,
  Check,
  CreditCard,
  FileText,
  Loader2,
  Save,
  ShieldAlert,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, esRolAdministrativo, solicitarApi } from "@/servicios/api";

interface SucursalItem {
  id: number;
  nombre: string;
}

interface MetodoPagoPosAdmin {
  id: number;
  codigo_cuenta: string;
  nombre: string;
  nombre_pos: string;
  nombre_pos_custom: string | null;
  moneda: string;
  tipo_precio: string;
  tipo_instrumento: string;
  cuenta_contable: string;
  sucursal_id: number | null;
  activo: boolean;
  visible_en_pos: boolean;
  orden_pos: number;
  sedes_permitidas_pos: string[];
  requiere_referencia: boolean;
  requiere_titular: boolean;
  requiere_orden_cashea: boolean;
  permite_vuelto_bs: boolean;
  datos_pago_cliente: string;
}

interface RespAdminMetodos {
  total: number;
  visibles_en_pos: number;
  sucursales: SucursalItem[];
  metodos: MetodoPagoPosAdmin[];
}

export default function PaginaConfigMetodosPagoPOS() {
  const { usuario } = usarSesion();
  const esAdmin = usuario ? esRolAdministrativo(usuario.rol) : false;

  const [metodos, setMetodos] = useState<MetodoPagoPosAdmin[]>([]);
  const [sucursales, setSucursales] = useState<SucursalItem[]>([]);
  const [cargando, setCargando] = useState(true);
  const [guardandoId, setGuardandoId] = useState<number | null>(null);
  const [reordenando, setReordenando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  // Edición en modal (nombre POS, sedes permitidas y datos de pago cliente)
  const [modalEdit, setModalEdit] = useState<MetodoPagoPosAdmin | null>(null);
  const [editNombrePos, setEditNombrePos] = useState("");
  const [editSedes, setEditSedes] = useState<string[]>([]);
  const [editDatosPago, setEditDatosPago] = useState("");
  const [guardandoModal, setGuardandoModal] = useState(false);

  const mostrarToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 2800);
  };

  const cargar = useCallback(async () => {
    if (!esAdmin) return;
    setCargando(true);
    setError(null);
    try {
      const resp = await solicitarApi<RespAdminMetodos>("/api/admin/metodos-pago-pos");
      setMetodos(resp.metodos || []);
      setSucursales(resp.sucursales || []);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar la configuración de métodos de pago POS."
      );
    } finally {
      setCargando(false);
    }
  }, [esAdmin]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  const actualizarCampo = async (
    m: MetodoPagoPosAdmin,
    patch: Record<string, unknown>,
    etiquetaToast: string
  ) => {
    setGuardandoId(m.id);
    setError(null);
    try {
      const act = await solicitarApi<MetodoPagoPosAdmin>(
        `/api/admin/metodos-pago-pos/${m.id}`,
        {
          method: "PATCH",
          body: JSON.stringify(patch),
        }
      );
      setMetodos((prev) => prev.map((x) => (x.id === m.id ? act : x)));
      mostrarToast(etiquetaToast);
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo guardar el cambio."
      );
    } finally {
      setGuardandoId(null);
    }
  };

  const moverOrden = async (idx: number, delta: -1 | 1) => {
    const nuevoIdx = idx + delta;
    if (nuevoIdx < 0 || nuevoIdx >= metodos.length) return;
    const copia = [...metodos];
    const [item] = copia.splice(idx, 1);
    copia.splice(nuevoIdx, 0, item);
    setMetodos(copia);
    setReordenando(true);
    setError(null);
    try {
      await solicitarApi("/api/admin/metodos-pago-pos/reordenar", {
        method: "PATCH",
        body: JSON.stringify({ ids_ordenados: copia.map((x) => x.id) }),
      });
      mostrarToast("Orden de métodos POS actualizado.");
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo guardar el orden.");
      await cargar();
    } finally {
      setReordenando(false);
    }
  };

  const abrirModalEditar = (m: MetodoPagoPosAdmin) => {
    setModalEdit(m);
    setEditNombrePos(m.nombre_pos_custom ?? m.nombre);
    setEditSedes(m.sedes_permitidas_pos || []);
    setEditDatosPago(m.datos_pago_cliente || "");
  };

  const guardarModal = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!modalEdit) return;
    setGuardandoModal(true);
    setError(null);
    try {
      const act = await solicitarApi<MetodoPagoPosAdmin>(
        `/api/admin/metodos-pago-pos/${modalEdit.id}`,
        {
          method: "PATCH",
          body: JSON.stringify({
            nombre_pos: editNombrePos.trim() === modalEdit.nombre ? "" : editNombrePos.trim(),
            sedes_permitidas_pos: editSedes,
            datos_pago_cliente: editDatosPago.trim(),
          }),
        }
      );
      setMetodos((prev) => prev.map((x) => (x.id === act.id ? act : x)));
      setModalEdit(null);
      mostrarToast(`Configuración guardada para ${act.nombre_pos}.`);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo guardar.");
    } finally {
      setGuardandoModal(false);
    }
  };

  const toggleSede = (sedeNombre: string) => {
    setEditSedes((prev) =>
      prev.includes(sedeNombre)
        ? prev.filter((s) => s !== sedeNombre)
        : [...prev, sedeNombre]
    );
  };

  if (!esAdmin) {
    return (
      <div className="bg-white rounded-2xl border border-red-200 p-8 text-center max-w-lg mx-auto mt-10">
        <ShieldAlert className="w-10 h-10 text-red-500 mx-auto mb-3" />
        <h2 className="text-lg font-black text-slate-900">Acceso Restringido</h2>
        <p className="text-sm text-slate-600 mt-1">
          Solo Dirección y Administración pueden configurar los métodos de pago visibles en el POS.
        </p>
      </div>
    );
  }

  const visiblesCount = metodos.filter((m) => m.visible_en_pos).length;

  return (
    <div className="space-y-5">
      {/* Encabezado */}
      <div className="flex flex-wrap items-center justify-between gap-3 bg-white rounded-2xl border border-slate-200 p-5">
        <div className="flex items-center gap-3">
          <div className="w-11 h-11 rounded-2xl bg-[#EDF3FA] flex items-center justify-center text-[#003566]">
            <SlidersHorizontal className="w-5 h-5" />
          </div>
          <div>
            <h1 className="text-xl font-black text-[#001D3D]">
              Métodos de Pago POS
            </h1>
            <p className="text-xs text-slate-500">
              Controla qué cajas/bancos (y Cashea) ven los asesores al facturar, su orden, sedes, requisitos obligatorios y datos de pago para copiar al cliente.
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2 text-xs font-bold">
          <span className="px-3 py-1.5 rounded-xl bg-[#EDF3FA] text-[#003566]">
            {visiblesCount} visibles en POS
          </span>
          <span className="px-3 py-1.5 rounded-xl bg-slate-100 text-slate-600">
            {metodos.length} totales en Tesorería
          </span>
        </div>
      </div>

      {toast && (
        <div className="fixed bottom-5 right-5 z-50 flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#001D3D] text-white text-xs font-bold shadow-xl">
          <Check className="w-4 h-4 text-emerald-400" />
          {toast}
        </div>
      )}

      {error && (
        <div className="flex items-center gap-2 p-3.5 rounded-xl bg-red-50 border border-red-200 text-xs font-semibold text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          {error}
        </div>
      )}

      {/* Tabla de configuración */}
      <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
        {cargando ? (
          <div className="p-10 text-center text-sm text-slate-500 flex items-center justify-center gap-2">
            <Loader2 className="w-4 h-4 animate-spin text-[#003566]" />
            Cargando cajas, bancos y configuración POS...
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-bold uppercase text-[10px]">
                <tr>
                  <th className="px-3 py-3 w-20">Orden</th>
                  <th className="px-3 py-3">Visible POS</th>
                  <th className="px-3 py-3">Cuenta Tesorería / Nombre POS</th>
                  <th className="px-3 py-3">Moneda</th>
                  <th className="px-3 py-3">Sedes Permitidas</th>
                  <th className="px-3 py-3">Reglas al Facturar</th>
                  <th className="px-3 py-3 text-right">Configurar / Datos Pago</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {metodos.map((m, idx) => (
                  <tr
                    key={m.id}
                    className={`transition-colors ${
                      m.visible_en_pos ? "hover:bg-slate-50" : "bg-slate-50/60 text-slate-400"
                    }`}
                  >
                    <td className="px-3 py-2.5">
                      <div className="inline-flex items-center gap-1">
                        <button
                          type="button"
                          disabled={idx === 0 || reordenando}
                          onClick={() => void moverOrden(idx, -1)}
                          title="Subir prioridad en POS"
                          className="p-1 rounded-lg border border-slate-200 bg-white hover:bg-[#EDF3FA] text-slate-700 disabled:opacity-30 cursor-pointer"
                        >
                          <ArrowUp className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          disabled={idx === metodos.length - 1 || reordenando}
                          onClick={() => void moverOrden(idx, 1)}
                          title="Bajar prioridad en POS"
                          className="p-1 rounded-lg border border-slate-200 bg-white hover:bg-[#EDF3FA] text-slate-700 disabled:opacity-30 cursor-pointer"
                        >
                          <ArrowDown className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </td>
                    <td className="px-3 py-2.5">
                      <button
                        type="button"
                        disabled={guardandoId === m.id}
                        onClick={() =>
                          void actualizarCampo(
                            m,
                            { visible_en_pos: !m.visible_en_pos },
                            `${m.nombre_pos}: ${!m.visible_en_pos ? "Activado" : "Ocultado"} en POS`
                          )
                        }
                        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-black transition-colors cursor-pointer ${
                          m.visible_en_pos
                            ? "bg-emerald-100 text-emerald-800 hover:bg-emerald-200"
                            : "bg-slate-200 text-slate-600 hover:bg-slate-300"
                        }`}
                      >
                        <span
                          className={`w-2 h-2 rounded-full ${
                            m.visible_en_pos ? "bg-emerald-500" : "bg-slate-400"
                          }`}
                        />
                        {m.visible_en_pos ? "ON" : "OFF"}
                      </button>
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="font-bold text-[#001D3D]">{m.nombre_pos}</div>
                      <div className="text-[10px] text-slate-500 font-mono">
                        {m.codigo_cuenta}
                        {m.nombre_pos !== m.nombre ? ` · Tesorería: ${m.nombre}` : ""}
                      </div>
                    </td>
                    <td className="px-3 py-2.5">
                      <span
                        className={`px-2 py-0.5 rounded-md text-[10px] font-bold ${
                          m.moneda === "BS"
                            ? "bg-amber-100 text-amber-800"
                            : "bg-[#EDF3FA] text-[#003566]"
                        }`}
                      >
                        {m.moneda}
                      </span>
                    </td>
                    <td className="px-3 py-2.5">
                      {m.sedes_permitidas_pos.length === 0 ? (
                        <span className="text-[11px] font-semibold text-slate-600">
                          Todas las sedes
                        </span>
                      ) : (
                        <div className="flex flex-wrap gap-1">
                          {m.sedes_permitidas_pos.map((s) => (
                            <span
                              key={s}
                              className="px-1.5 py-0.5 rounded bg-sky-100 text-[#003566] text-[10px] font-bold"
                            >
                              {s}
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="flex flex-wrap gap-1">
                        {[
                          { key: "requiere_referencia", label: "Ref", val: m.requiere_referencia },
                          { key: "requiere_titular", label: "Titular", val: m.requiere_titular },
                          { key: "requiere_orden_cashea", label: "Orden Cashea", val: m.requiere_orden_cashea },
                          { key: "permite_vuelto_bs", label: "Vuelto Bs", val: m.permite_vuelto_bs },
                        ].map((r) => (
                          <button
                            key={r.key}
                            type="button"
                            disabled={guardandoId === m.id}
                            onClick={() =>
                              void actualizarCampo(
                                m,
                                { [r.key]: !r.val },
                                `${m.nombre_pos}: ${r.label} ${!r.val ? "activado" : "desactivado"}`
                              )
                            }
                            className={`px-2 py-0.5 rounded-md border text-[10px] font-bold transition-colors cursor-pointer ${
                              r.val
                                ? "bg-[#003566] border-[#003566] text-white"
                                : "bg-white border-slate-200 text-slate-500 hover:border-[#003566]"
                            }`}
                          >
                            {r.label}
                          </button>
                        ))}
                      </div>
                    </td>
                    <td className="px-3 py-2.5 text-right whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => abrirModalEditar(m)}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-[#003566]/30 bg-[#EDF3FA] hover:bg-[#003566] hover:text-white text-[#003566] text-xs font-bold cursor-pointer"
                      >
                        <FileText className="w-3.5 h-3.5" />
                        {m.datos_pago_cliente ? "Datos / Editar ✓" : "Datos de pago"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Modal de configuración detallada y Datos de Pago */}
      {modalEdit && (
        <div className="fixed inset-0 z-50 bg-slate-900/60 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <div className="flex items-center gap-2">
                <CreditCard className="w-5 h-5 text-[#003566]" />
                <div>
                  <h3 className="text-base font-black text-[#001D3D]">
                    Configurar Método en POS
                  </h3>
                  <p className="text-[11px] text-slate-500 font-mono">
                    {modalEdit.codigo_cuenta} · {modalEdit.nombre}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setModalEdit(null)}
                className="p-1.5 rounded-lg hover:bg-slate-100 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={guardarModal} className="space-y-4">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Nombre visible en POS (para asesores)
                </label>
                <input
                  type="text"
                  value={editNombrePos}
                  onChange={(e) => setEditNombrePos(e.target.value)}
                  placeholder={modalEdit.nombre}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm focus:border-[#003566] focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1.5">
                  Sedes permitidas (vacío = Todas las sedes)
                </label>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => setEditSedes([])}
                    className={`px-3 py-1.5 rounded-xl border text-xs font-bold cursor-pointer ${
                      editSedes.length === 0
                        ? "bg-[#003566] border-[#003566] text-white"
                        : "bg-white border-slate-300 text-slate-600"
                    }`}
                  >
                    Todas las sedes
                  </button>
                  {sucursales.map((s) => {
                    const activo = editSedes.includes(s.nombre);
                    return (
                      <button
                        key={s.id}
                        type="button"
                        onClick={() => toggleSede(s.nombre)}
                        className={`px-3 py-1.5 rounded-xl border text-xs font-bold cursor-pointer ${
                          activo
                            ? "bg-[#003566] border-[#003566] text-white"
                            : "bg-white border-slate-300 text-slate-600"
                        }`}
                      >
                        {s.nombre}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Datos de pago para copiar al cliente (WhatsApp)
                </label>
                <textarea
                  rows={4}
                  value={editDatosPago}
                  onChange={(e) => setEditDatosPago(e.target.value)}
                  placeholder="Ej: Zelle: pagos@alfadigital.com · Titular: Alfa Importaciones C.A. / Pago Móvil: 0414-XXXXXXX · RIF J-XXXXXXXX · Bancamiga"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs focus:border-[#003566] focus:outline-none"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2 border-t border-slate-200">
                <button
                  type="button"
                  onClick={() => setModalEdit(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoModal}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold cursor-pointer disabled:opacity-60"
                >
                  {guardandoModal ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <Save className="w-3.5 h-3.5" />
                  )}
                  Guardar Configuración
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
