"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Laptop,
  Pencil,
  Plus,
  Printer,
  Search,
  Trash2,
  X,
} from "lucide-react";
import {
  ErrorApi,
  abrirPdfEnPestanaApi,
  extraerMensajeError,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";
import type { CompraResumen, EquipoInventario, EstadoEquipo } from "@/tipos/logistica";

interface Props {
  compra: CompraResumen;
  sucursales: Sucursal[];
  alCerrar: () => void;
  alActualizarCompra?: () => void;
}

const ESTADOS_COMPRA_EQ: EstadoEquipo[] = [
  "EN_TRANSITO",
  "PENDIENTE_REVISION",
  "POR_PREPARAR",
  "EN_PREPARACION",
  "LISTO",
  "HOSPITAL",
  "CEMENTERIO",
];

export default function ModalEquiposCompra({
  compra,
  sucursales,
  alCerrar,
  alActualizarCompra,
}: Props) {
  const [equipos, setEquipos] = useState<EquipoInventario[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [busqueda, setBusqueda] = useState("");
  const [filtroEstado, setFiltroEstado] = useState<"TODOS" | "EN_TRANSITO" | "RECIBIDOS">("TODOS");

  // Formulario de agregar equipo NO listado
  const [mostrarAgregar, setMostrarAgregar] = useState(false);
  const [nuevoSerial, setNuevoSerial] = useState("");
  const [nuevoProvisional, setNuevoProvisional] = useState(false);
  const [nuevaMarca, setNuevaMarca] = useState("");
  const [nuevoModelo, setNuevoModelo] = useState("");
  const [nuevoCpu, setNuevoCpu] = useState("");
  const [nuevaRam, setNuevaRam] = useState("");
  const [nuevoDisco, setNuevoDisco] = useState("");
  const [nuevaDesc, setNuevaDesc] = useState("");
  const [nuevaSucursalId, setNuevaSucursalId] = useState(
    sucursales[0] ? String(sucursales[0].id) : ""
  );
  const [nuevoEstado, setNuevoEstado] = useState<EstadoEquipo>("POR_PREPARAR");
  const [nuevoCosto, setNuevoCosto] = useState("0");
  const [nuevoPromo, setNuevoPromo] = useState("0");
  const [nuevoCargador, setNuevoCargador] = useState(true);
  const [nuevoVerificado, setNuevoVerificado] = useState(false);
  const [guardandoNuevo, setGuardandoNuevo] = useState(false);

  // Edición de equipo precargado
  const [eqEditando, setEqEditando] = useState<EquipoInventario | null>(null);
  const [edSerial, setEdSerial] = useState("");
  const [edMarca, setEdMarca] = useState("");
  const [edModelo, setEdModelo] = useState("");
  const [edCpu, setEdCpu] = useState("");
  const [edRam, setEdRam] = useState("");
  const [edDisco, setEdDisco] = useState("");
  const [edDesc, setEdDesc] = useState("");
  const [edSucursalId, setEdSucursalId] = useState("");
  const [edEstado, setEdEstado] = useState<EstadoEquipo>("POR_PREPARAR");
  const [edCosto, setEdCosto] = useState("");
  const [edPromo, setEdPromo] = useState("");
  const [edCargador, setEdCargador] = useState(true);
  const [edVerificado, setEdVerificado] = useState(false);
  const [edObs, setEdObs] = useState("");
  const [guardandoEd, setGuardandoEd] = useState(false);

  const cargarEquipos = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const resp = await solicitarApi<{
        equipos: EquipoInventario[];
      }>(`/api/compras/${compra.id}/equipos`);
      setEquipos(resp.equipos || []);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron cargar los equipos de esta compra."
      );
    } finally {
      setCargando(false);
    }
  }, [compra.id]);

  useEffect(() => {
    void cargarEquipos();
  }, [cargarEquipos]);

  const equiposFiltrados = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    return equipos.filter((e) => {
      if (filtroEstado === "EN_TRANSITO" && e.estado !== "EN_TRANSITO") return false;
      if (filtroEstado === "RECIBIDOS" && e.estado === "EN_TRANSITO") return false;
      if (!q) return true;
      return [
        e.serial,
        e.marca || "",
        e.modelo || "",
        e.procesador || "",
        e.ram_detectada || "",
        e.disco_detectado || "",
        e.configuracion || "",
        e.estado || "",
      ]
        .join(" ")
        .toLowerCase()
        .includes(q);
    });
  }, [equipos, busqueda, filtroEstado]);

  const abrirEdicion = (eq: EquipoInventario) => {
    setMostrarAgregar(false);
    setEqEditando(eq);
    setEdSerial(eq.serial);
    setEdMarca(eq.marca || "");
    setEdModelo(eq.modelo || "");
    setEdCpu(eq.procesador || "");
    setEdRam(eq.ram_detectada || "");
    setEdDisco(eq.disco_detectado || "");
    setEdDesc(eq.configuracion || "");
    setEdSucursalId(String(eq.ubicacion_id || sucursales[0]?.id || ""));
    setEdEstado(eq.estado);
    setEdCosto(eq.costo_compra_usd !== undefined ? String(eq.costo_compra_usd) : "");
    setEdPromo(String(eq.precio_promo_usd ?? 0));
    setEdCargador(eq.incluye_cargador ?? true);
    setEdVerificado(Boolean(eq.especificaciones_verificadas));
    setEdObs(eq.nota || "");
    setError(null);
    setExito(null);
  };

  const guardarEdicion = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!eqEditando) return;
    setGuardandoEd(true);
    setError(null);
    setExito(null);
    try {
      const snLimpio = edSerial.trim().replace(/\s+/g, "").toUpperCase();
      await solicitarApi(`/api/inventario/equipos/${eqEditando.id}/ficha-tecnica`, {
        method: "PATCH",
        body: JSON.stringify({
          serial: snLimpio,
          marca: edMarca.trim(),
          modelo: edModelo.trim(),
          procesador: edCpu.trim(),
          ram: edRam.trim(),
          almacenamiento: edDisco.trim(),
          descripcion: edDesc.trim() || undefined,
          trae_cargador: edCargador,
          estado_actual: edEstado,
          observaciones: edObs.trim(),
          especificaciones_verificadas: edVerificado,
        }),
      });

      const payloadInv: Record<string, unknown> = {
        serial: snLimpio,
        modelo: edModelo.trim(),
        configuracion: edDesc.trim() || [edCpu.trim(), edRam.trim(), edDisco.trim()].filter(Boolean).join(" / "),
        ubicacion_id: edSucursalId ? Number(edSucursalId) : undefined,
        estado: edEstado,
        precio_promo_usd: Number(edPromo || 0),
        nota: edObs.trim(),
      };
      if (edCosto.trim() !== "") {
        payloadInv.costo_compra_usd = Number(edCosto);
      }
      await solicitarApi(`/api/inventario/equipos/${eqEditando.id}`, {
        method: "PATCH",
        body: JSON.stringify(payloadInv),
      });

      setExito(`Equipo ${snLimpio} actualizado correctamente.`);
      setEqEditando(null);
      await cargarEquipos();
      alActualizarCompra?.();
    } catch (err) {
      setError(extraerMensajeError(err, "No se pudo actualizar el equipo."));
    } finally {
      setGuardandoEd(false);
    }
  };

  const guardarEquipoNuevo = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setGuardandoNuevo(true);
    setError(null);
    setExito(null);
    try {
      const creado = await solicitarApi<EquipoInventario>(
        `/api/compras/${compra.id}/equipos`,
        {
          method: "POST",
          body: JSON.stringify({
            serial: nuevoProvisional ? "" : nuevoSerial.trim().replace(/\s+/g, "").toUpperCase(),
            generar_serial_provisional: nuevoProvisional,
            marca: nuevaMarca.trim(),
            modelo: nuevoModelo.trim(),
            procesador: nuevoCpu.trim(),
            ram: nuevaRam.trim(),
            almacenamiento: nuevoDisco.trim(),
            descripcion: nuevaDesc.trim(),
            ubicacion_id: nuevaSucursalId ? Number(nuevaSucursalId) : null,
            estado_actual: nuevoEstado,
            costo_compra_usd: Number(nuevoCosto || 0),
            precio_promo_usd: Number(nuevoPromo || 0),
            trae_cargador: nuevoCargador,
            especificaciones_verificadas: nuevoVerificado,
          }),
        }
      );
      setExito(
        `Equipo ${creado.serial} (${creado.modelo}) agregado a ${compra.numero_compra}. Ya puedes imprimir su etiqueta QR.`
      );
      setNuevoSerial("");
      setNuevoProvisional(false);
      setNuevaMarca("");
      setNuevoModelo("");
      setNuevoCpu("");
      setNuevaRam("");
      setNuevoDisco("");
      setNuevaDesc("");
      setMostrarAgregar(false);
      await cargarEquipos();
      alActualizarCompra?.();
    } catch (err) {
      setError(extraerMensajeError(err, "No se pudo agregar el equipo a la compra."));
    } finally {
      setGuardandoNuevo(false);
    }
  };

  const quitarEquipoTransito = async (eq: EquipoInventario) => {
    if (
      !window.confirm(
        `¿Quitar el serial ${eq.serial} (${eq.modelo}) de esta compra porque no llegó físicamente?`
      )
    ) {
      return;
    }
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/compras/${compra.id}/equipos/${eq.id}`, {
        method: "DELETE",
      });
      setExito(`Serial ${eq.serial} retirado de EN_TRANSITO.`);
      await cargarEquipos();
      alActualizarCompra?.();
    } catch (err) {
      setError(
        extraerMensajeError(err, "No se pudo quitar el equipo en tránsito.")
      );
    }
  };

  const enTransitoCount = equipos.filter((e) => e.estado === "EN_TRANSITO").length;

  return (
    <div className="fixed inset-0 z-50 bg-black/55 backdrop-blur-xs flex items-center justify-center p-3 sm:p-5">
      <div className="bg-white rounded-2xl max-w-6xl w-full max-h-[92vh] flex flex-col shadow-2xl border border-neutral-200 overflow-hidden">
        {/* Cabecera */}
        <div className="px-5 py-4 border-b border-neutral-200 flex flex-wrap items-center justify-between gap-3 bg-[#F6F6F6]">
          <div>
            <h3 className="text-base font-black text-[#001D3D] flex items-center gap-2">
              <Laptop className="w-5 h-5 text-[#003566]" />
              Equipos de la Compra {compra.numero_compra}
            </h3>
            <p className="text-xs text-neutral-600 mt-0.5">
              {compra.proveedor} · Total cargados: <strong>{equipos.length}</strong>{" "}
              (En tránsito: <strong>{enTransitoCount}</strong> · Recibidos:{" "}
              <strong>{equipos.length - enTransitoCount}</strong>)
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {equiposFiltrados.length > 0 && equiposFiltrados.length < equipos.length && (
              <button
                type="button"
                onClick={() =>
                  void abrirPdfEnPestanaApi(
                    `/api/inventario/equipos/etiquetas-lote-pdf?formato=termica&ids=${equiposFiltrados
                      .map((e) => e.id)
                      .join(",")}`
                  )
                }
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#EDF3FA] border border-[#003566]/40 hover:bg-[#003566] text-[#003566] hover:text-white text-xs font-bold cursor-pointer transition-colors"
              >
                <Printer className="w-3.5 h-3.5" />
                Imprimir filtrados ({equiposFiltrados.length})
              </button>
            )}
            <button
              type="button"
              onClick={() =>
                void abrirPdfEnPestanaApi(
                  `/api/compras/${compra.id}/etiquetas-pdf?formato=termica`
                )
              }
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white border border-neutral-300 hover:bg-neutral-100 text-xs font-bold text-[#001D3D] cursor-pointer"
            >
              <Printer className="w-3.5 h-3.5 text-[#003566]" />
              Todas (Térmica)
            </button>
            <button
              type="button"
              onClick={() =>
                void abrirPdfEnPestanaApi(
                  `/api/compras/${compra.id}/etiquetas-pdf?formato=carta`
                )
              }
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white border border-neutral-300 hover:bg-neutral-100 text-xs font-bold text-[#001D3D] cursor-pointer"
            >
              <Printer className="w-3.5 h-3.5" />
              Todas (Carta)
            </button>
            <button
              type="button"
              onClick={() => {
                setEqEditando(null);
                setMostrarAgregar((v) => !v);
              }}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              Agregar equipo no listado
            </button>
            <button
              type="button"
              onClick={alCerrar}
              className="p-1.5 rounded-lg text-neutral-500 hover:bg-neutral-200 cursor-pointer"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Contenido con scroll */}
        <div className="p-5 overflow-y-auto space-y-4 flex-1">
          {error && (
            <div className="flex items-center gap-2 p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}
          {exito && (
            <div className="flex items-center gap-2 p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 font-semibold">
              <CheckCircle2 className="w-4 h-4 shrink-0" />
              <span>{exito}</span>
            </div>
          )}

          {/* Formulario inline: Agregar equipo NO listado en la compra */}
          {mostrarAgregar && (
            <form
              onSubmit={guardarEquipoNuevo}
              className="p-4 rounded-2xl border-2 border-[#003566]/40 bg-[#EDF3FA]/50 space-y-3"
            >
              <div className="flex items-center justify-between">
                <h4 className="text-xs font-black uppercase text-[#003566]">
                  Agregar equipo que llegó en esta compra y no estaba en la lista previa
                </h4>
                <button
                  type="button"
                  onClick={() => setMostrarAgregar(false)}
                  className="text-xs text-neutral-500 underline cursor-pointer"
                >
                  Ocultar
                </button>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-4 gap-2.5">
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Serial (Cédula)
                  </label>
                  <input
                    type="text"
                    disabled={nuevoProvisional}
                    required={!nuevoProvisional}
                    value={nuevoProvisional ? "PROV-AUTO" : nuevoSerial}
                    onChange={(e) =>
                      setNuevoSerial(e.target.value.replace(/\s+/g, "").toUpperCase())
                    }
                    placeholder="Escanea o escribe serial..."
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white font-mono text-xs font-bold uppercase disabled:bg-red-50 disabled:text-red-700"
                  />
                  <label className="inline-flex items-center gap-1 mt-1 text-[11px] text-red-700 font-semibold cursor-pointer">
                    <input
                      type="checkbox"
                      checked={nuevoProvisional}
                      onChange={(e) => setNuevoProvisional(e.target.checked)}
                    />
                    Sin serial legible (Provisional)
                  </label>
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Marca
                  </label>
                  <input
                    type="text"
                    value={nuevaMarca}
                    onChange={(e) => setNuevaMarca(e.target.value)}
                    placeholder="Ej: HP, Dell, Lenovo"
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Modelo *
                  </label>
                  <input
                    type="text"
                    required
                    value={nuevoModelo}
                    onChange={(e) => setNuevoModelo(e.target.value)}
                    placeholder="Ej: Latitude 5420 / ThinkPad T14"
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Procesador (CPU)
                  </label>
                  <input
                    type="text"
                    value={nuevoCpu}
                    onChange={(e) => setNuevoCpu(e.target.value)}
                    placeholder="Ej: Core i5-1145G7"
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    RAM
                  </label>
                  <input
                    type="text"
                    value={nuevaRam}
                    onChange={(e) => setNuevaRam(e.target.value)}
                    placeholder="Ej: 16GB"
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Almacenamiento
                  </label>
                  <input
                    type="text"
                    value={nuevoDisco}
                    onChange={(e) => setNuevoDisco(e.target.value)}
                    placeholder="Ej: 512GB NVMe"
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Estado inicial
                  </label>
                  <select
                    value={nuevoEstado}
                    onChange={(e) => setNuevoEstado(e.target.value as EstadoEquipo)}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-bold"
                  >
                    {ESTADOS_COMPRA_EQ.map((st) => (
                      <option key={st} value={st}>
                        {st}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Sucursal destino
                  </label>
                  <select
                    value={nuevaSucursalId}
                    onChange={(e) => setNuevaSucursalId(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
                  >
                    {sucursales.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.nombre}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Costo Compra USD
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={nuevoCosto}
                    onChange={(e) => setNuevoCosto(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs tabular-nums"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Precio Promo USD
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={nuevoPromo}
                    onChange={(e) => setNuevoPromo(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs tabular-nums"
                  />
                </div>
                <div className="flex flex-col justify-center gap-1 pt-2">
                  <label className="inline-flex items-center gap-1.5 text-xs font-semibold cursor-pointer">
                    <input
                      type="checkbox"
                      checked={nuevoCargador}
                      onChange={(e) => setNuevoCargador(e.target.checked)}
                    />
                    Trae cargador
                  </label>
                  <label className="inline-flex items-center gap-1.5 text-xs font-semibold text-emerald-800 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={nuevoVerificado}
                      onChange={(e) => setNuevoVerificado(e.target.checked)}
                    />
                    Specs verificadas
                  </label>
                </div>
              </div>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setMostrarAgregar(false)}
                  className="px-3.5 py-1.5 rounded-xl border border-neutral-300 bg-white text-xs font-bold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoNuevo}
                  className="px-4 py-1.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold disabled:opacity-50 cursor-pointer"
                >
                  {guardandoNuevo ? "Agregando..." : "Guardar equipo en la compra"}
                </button>
              </div>
            </form>
          )}

          {/* Formulario inline: Editar características de equipo precargado */}
          {eqEditando && (
            <form
              onSubmit={guardarEdicion}
              className="p-4 rounded-2xl border-2 border-blue-400 bg-blue-50/40 space-y-3"
            >
              <div className="flex items-center justify-between">
                <h4 className="text-xs font-black uppercase text-blue-800">
                  Editando equipo precargado: {eqEditando.serial}
                </h4>
                <button
                  type="button"
                  onClick={() => setEqEditando(null)}
                  className="text-xs text-neutral-500 underline cursor-pointer"
                >
                  Cancelar edición
                </button>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-4 gap-2.5">
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Serial (Cédula)
                  </label>
                  <input
                    type="text"
                    required
                    value={edSerial}
                    onChange={(e) =>
                      setEdSerial(e.target.value.replace(/\s+/g, "").toUpperCase())
                    }
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white font-mono text-xs font-bold uppercase"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Marca
                  </label>
                  <input
                    type="text"
                    value={edMarca}
                    onChange={(e) => setEdMarca(e.target.value)}
                    placeholder="Ej: HP, Dell, Lenovo"
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Modelo
                  </label>
                  <input
                    type="text"
                    required
                    value={edModelo}
                    onChange={(e) => setEdModelo(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Procesador (CPU)
                  </label>
                  <input
                    type="text"
                    value={edCpu}
                    onChange={(e) => setEdCpu(e.target.value)}
                    placeholder="Ej: Core i5-1145G7"
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    RAM
                  </label>
                  <input
                    type="text"
                    value={edRam}
                    onChange={(e) => setEdRam(e.target.value)}
                    placeholder="Ej: 16GB"
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Almacenamiento
                  </label>
                  <input
                    type="text"
                    value={edDisco}
                    onChange={(e) => setEdDisco(e.target.value)}
                    placeholder="Ej: 512GB NVMe"
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Estado
                  </label>
                  <select
                    value={edEstado}
                    onChange={(e) => setEdEstado(e.target.value as EstadoEquipo)}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-bold"
                  >
                    {ESTADOS_COMPRA_EQ.map((st) => (
                      <option key={st} value={st}>
                        {st}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Descripción / Configuración completa
                  </label>
                  <input
                    type="text"
                    value={edDesc}
                    onChange={(e) => setEdDesc(e.target.value)}
                    placeholder="Se actualiza automático con CPU/RAM/Disco si se deja vacío"
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Costo Compra USD
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={edCosto}
                    onChange={(e) => setEdCosto(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs tabular-nums"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 mb-1">
                    Precio Promo USD
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={edPromo}
                    onChange={(e) => setEdPromo(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs tabular-nums"
                  />
                </div>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                <div className="flex flex-wrap items-center gap-4">
                  <label className="inline-flex items-center gap-1.5 text-xs font-semibold cursor-pointer">
                    <input
                      type="checkbox"
                      checked={edCargador}
                      onChange={(e) => setEdCargador(e.target.checked)}
                    />
                    Trae cargador
                  </label>
                  <label className="inline-flex items-center gap-1.5 text-xs font-bold text-emerald-800 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={edVerificado}
                      onChange={(e) => setEdVerificado(e.target.checked)}
                    />
                    Especificaciones verificadas
                  </label>
                </div>
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => setEqEditando(null)}
                    className="px-3.5 py-1.5 rounded-xl border border-neutral-300 bg-white text-xs font-bold cursor-pointer"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    disabled={guardandoEd}
                    className="px-4 py-1.5 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold disabled:opacity-50 cursor-pointer"
                  >
                    {guardandoEd ? "Guardando..." : "Guardar cambios"}
                  </button>
                </div>
              </div>
            </form>
          )}

          {/* Filtros de tabla */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="relative flex-1 min-w-[220px]">
              <Search className="w-4 h-4 text-neutral-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
                placeholder="Buscar serial, marca, modelo, CPU, RAM o estado..."
                className="w-full pl-9 pr-3 py-2 rounded-xl border border-neutral-300 text-xs"
              />
            </div>
            <div className="inline-flex rounded-xl border border-neutral-200 bg-[#F6F6F6] p-1 text-xs">
              {(["TODOS", "EN_TRANSITO", "RECIBIDOS"] as const).map((f) => (
                <button
                  key={f}
                  type="button"
                  onClick={() => setFiltroEstado(f)}
                  className={`px-3 py-1 rounded-lg font-bold cursor-pointer ${
                    filtroEstado === f
                      ? "bg-white text-[#001D3D] shadow-xs"
                      : "text-neutral-600"
                  }`}
                >
                  {f === "TODOS"
                    ? `Todos (${equipos.length})`
                    : f === "EN_TRANSITO"
                      ? `En Tránsito (${enTransitoCount})`
                      : `Recibidos (${equipos.length - enTransitoCount})`}
                </button>
              ))}
            </div>
          </div>

          {/* Lista de equipos */}
          {cargando ? (
            <div className="h-36 rounded-2xl bg-neutral-100 animate-pulse" />
          ) : equiposFiltrados.length === 0 ? (
            <div className="p-8 text-center text-xs text-neutral-500 border border-neutral-200 rounded-2xl">
              No hay equipos que coincidan con el filtro. Usa{" "}
              <strong>+ Agregar equipo no listado</strong> para añadir uno nuevo.
            </div>
          ) : (
            <div className="overflow-x-auto border border-neutral-200 rounded-2xl">
              <table className="w-full text-xs text-left">
                <thead className="bg-[#F6F6F6] border-b border-neutral-200 text-[10px] uppercase text-neutral-600">
                  <tr>
                    <th className="px-3 py-2.5">Serial (Cédula)</th>
                    <th className="px-3 py-2.5">Marca / Modelo / Specs</th>
                    <th className="px-3 py-2.5">Estado</th>
                    <th className="px-3 py-2.5 text-right">Costo / Promo</th>
                    <th className="px-3 py-2.5 text-right">Acciones</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-100">
                  {equiposFiltrados.map((eq) => (
                    <tr key={eq.id} className="hover:bg-neutral-50/80">
                      <td className="px-3 py-2.5 font-mono font-bold text-[#001D3D]">
                        <div>{eq.serial}</div>
                        <div className="mt-0.5 flex flex-wrap gap-1 font-sans">
                          {eq.serial_provisional ? (
                            <span className="px-1.5 py-0.5 rounded bg-red-100 text-red-700 text-[10px] font-bold">
                              Provisional
                            </span>
                          ) : eq.especificaciones_verificadas ? (
                            <span className="px-1.5 py-0.5 rounded bg-emerald-100 text-emerald-700 text-[10px] font-bold">
                              Verificado
                            </span>
                          ) : (
                            <span className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 text-[10px] font-bold">
                              Por verificar
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-3 py-2.5">
                        <p className="font-bold text-[#001D3D]">
                          {[eq.marca, eq.modelo].filter(Boolean).join(" ") || "—"}
                        </p>
                        <p className="text-[11px] text-neutral-500">
                          {[eq.procesador, eq.ram_detectada, eq.disco_detectado]
                            .filter(Boolean)
                            .join(" · ") || eq.configuracion || "Sin especificaciones"}
                        </p>
                      </td>
                      <td className="px-3 py-2.5">
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                            eq.estado === "LISTO"
                              ? "bg-emerald-100 text-emerald-800"
                              : eq.estado === "EN_TRANSITO"
                                ? "bg-amber-100 text-amber-800"
                                : "bg-neutral-100 text-neutral-700"
                          }`}
                        >
                          {eq.estado}
                        </span>
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums">
                        {eq.costo_compra_usd !== undefined && (
                          <div className="text-neutral-600">
                            C: {formatearUsd(eq.costo_compra_usd)}
                          </div>
                        )}
                        <div className="font-bold text-emerald-700">
                          P: {formatearUsd(eq.precio_promo_usd)}
                        </div>
                      </td>
                      <td className="px-3 py-2.5 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => abrirEdicion(eq)}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-blue-200 bg-blue-50 hover:bg-blue-600 text-blue-700 hover:text-white font-bold cursor-pointer transition-colors"
                          >
                            <Pencil className="w-3 h-3" />
                            Editar
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              void abrirPdfEnPestanaApi(
                                `/api/inventario/equipos/${encodeURIComponent(eq.serial)}/etiqueta-pdf?formato=termica`
                              )
                            }
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-neutral-300 bg-white hover:bg-[#001D3D] hover:text-white font-bold cursor-pointer"
                            title="Etiqueta térmica QR"
                          >
                            <Printer className="w-3 h-3 text-[#003566]" />
                            QR
                          </button>
                          {eq.estado === "EN_TRANSITO" && (
                            <button
                              type="button"
                              onClick={() => void quitarEquipoTransito(eq)}
                              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-red-200 bg-red-50 hover:bg-red-600 text-red-700 hover:text-white font-bold cursor-pointer transition-colors"
                              title="Quitar de tránsito si este serial nunca llegó"
                            >
                              <Trash2 className="w-3 h-3" />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

