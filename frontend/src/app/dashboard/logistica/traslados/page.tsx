"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  Ban,
  CheckCircle2,
  ClipboardCheck,
  Copy,
  Download,
  FileSpreadsheet,
  Plus,
  Printer,
  Search,
  Truck,
  X,
} from "lucide-react";
import BuscadorTabla from "@/componentes/BuscadorTabla";
import ModalCargaMasiva, {
  descargarPlantillaLogistica,
} from "@/components/ModalCargaMasiva";
import { usarSesion } from "@/contexto/SesionContexto";
import { usePermisos } from "@/lib/permisos";
import {
  copiarTextoPortapapeles,
  formatearWhatsAppTraslado,
} from "@/lib/whatsapp";
import {
  ErrorApi,
  descargarPdfApi,
  abrirPdfEnPestanaApi,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";
import type {
  EquipoInventario,
  KardexRespuesta,
  SaldoComponente,
  TrasladoResumen,
} from "@/tipos/logistica";

import { usarAutoRefresco } from "@/lib/autoSync";
export default function PaginaTraslados() {
  const { usuario } = usarSesion();
  const permisos = usePermisos();
  const puedeEnviar = permisos.puedeRegistrarTraslados;

  const [pestana, setPestana] = useState<"enviados" | "por_recibir">("enviados");
  const [traslados, setTraslados] = useState<TrasladoResumen[]>([]);
  const [busqueda, setBusqueda] = useState("");
  const [copiadoId, setCopiadoId] = useState<number | null>(null);
  const [ultimoTrasladoWa, setUltimoTrasladoWa] = useState<string | null>(null);
  const [ultimoTrasladoId, setUltimoTrasladoId] = useState<number | null>(null);
  const [ultimoTrasladoNumero, setUltimoTrasladoNumero] = useState<string | null>(null);
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [modalMasivo, setModalMasivo] = useState(false);
  const [equiposDisponibles, setEquiposDisponibles] = useState<
    EquipoInventario[]
  >([]);
  const [componentesDisponibles, setComponentesDisponibles] = useState<
    SaldoComponente[]
  >([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Modal nuevo traslado
  const [modalCrear, setModalCrear] = useState(false);
  const [tabModal, setTabModal] = useState<"equipos" | "componentes">("equipos");
  const [busquedaModal, setBusquedaModal] = useState("");
  const [origenId, setOrigenId] = useState("");
  const [destinoId, setDestinoId] = useState("");
  const [equiposSeleccionados, setEquiposSeleccionados] = useState<number[]>(
    []
  );
  const [componentesCantidades, setComponentesCantidades] = useState<
    Record<number, number>
  >({});
  const [nota, setNota] = useState("");
  const [procesando, setProcesando] = useState(false);

  // Modal anular traslado
  const [trasladoAnular, setTrasladoAnular] = useState<TrasladoResumen | null>(
    null
  );
  const [motivoAnulacion, setMotivoAnulacion] = useState("");

  // Modal recepción ítem por ítem
  const [trasladoRecibir, setTrasladoRecibir] = useState<TrasladoResumen | null>(null);
  const [notaRecepcion, setNotaRecepcion] = useState("Recibido conforme");
  const [checksItems, setChecksItems] = useState<
    Record<number, { verificado: boolean; cantidad_recibida: number; observacion_recepcion: string }>
  >({});

  const cargarDatos = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [respTrs, respSuc] = await Promise.all([
        solicitarApi<TrasladoResumen[]>("/api/logistica/traslados"),
        solicitarApi<Sucursal[]>("/api/sucursales"),
      ]);
      setTraslados(respTrs);
      setSucursales(respSuc);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron cargar los traslados."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargarDatos();
  }, [cargarDatos]);

  usarAutoRefresco(cargarDatos);

  useEffect(() => {
    if (!origenId) {
      setEquiposDisponibles([]);
      setComponentesDisponibles([]);
      return;
    }
    const cargarOrigen = async () => {
      try {
        const [listaEq, respKardex] = await Promise.all([
          solicitarApi<EquipoInventario[]>(
            `/api/logistica/inventario/equipos?sucursal_id=${origenId}&solo_disponibles_traslado=true`
          ),
          solicitarApi<KardexRespuesta>(
            `/api/logistica/inventario/kardex?sucursal_id=${origenId}`
          ),
        ]);
        setEquiposDisponibles(listaEq);
        setComponentesDisponibles(
          (respKardex.saldos || []).filter((s) => s.stock_actual > 0)
        );
      } catch {
        setEquiposDisponibles([]);
        setComponentesDisponibles([]);
      }
    };
    void cargarOrigen();
  }, [origenId]);

  const componentesSeleccionadosLista = useMemo(
    () =>
      Object.entries(componentesCantidades)
        .filter(([, cant]) => Number(cant) > 0)
        .map(([artId, cant]) => ({
          articulo_id: Number(artId),
          cantidad: Number(cant),
        })),
    [componentesCantidades]
  );

  const equiposModalFiltrados = useMemo(() => {
    const q = busquedaModal.trim().toLowerCase();
    if (!q) return equiposDisponibles;
    return equiposDisponibles.filter((eq) =>
      `${eq.serial} ${eq.modelo} ${eq.configuracion || ""} ${eq.estado}`
        .toLowerCase()
        .includes(q)
    );
  }, [equiposDisponibles, busquedaModal]);

  const componentesModalFiltrados = useMemo(() => {
    const q = busquedaModal.trim().toLowerCase();
    if (!q) return componentesDisponibles;
    return componentesDisponibles.filter((c) =>
      `${c.sku} ${c.descripcion} ${c.tipo || ""} ${c.categoria || ""}`
        .toLowerCase()
        .includes(q)
    );
  }, [componentesDisponibles, busquedaModal]);

  const manejarCrearTraslado = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setExito(null);
    if (
      equiposSeleccionados.length === 0 &&
      componentesSeleccionadosLista.length === 0
    ) {
      setError(
        "Selecciona al menos un equipo, componente o accesorio para trasladar."
      );
      return;
    }

    setProcesando(true);
    try {
      const creado = await solicitarApi<TrasladoResumen>(
        "/api/logistica/traslados",
        {
          method: "POST",
          body: JSON.stringify({
            origen_id: Number(origenId),
            destino_id: Number(destinoId),
            equipos_ids: equiposSeleccionados,
            componentes: componentesSeleccionadosLista,
            nota: nota.trim(),
          }),
        }
      );
      setUltimoTrasladoWa(formatearWhatsAppTraslado(creado));
      setUltimoTrasladoId(creado.id);
      setUltimoTrasladoNumero(creado.numero_traslado);
      setModalCrear(false);
      setEquiposSeleccionados([]);
      setComponentesCantidades({});
      setBusquedaModal("");
      setNota("");
      setExito(
        `Traslado ${creado.numero_traslado} enviado en estado EN_TRANSITO.`
      );
      await cargarDatos();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "Error al crear traslado."
      );
    } finally {
      setProcesando(false);
    }
  };

  const abrirPdfTrasladoPorId = async (id: number, numeroTraslado?: string | null) => {
    setError(null);
    try {
      await descargarPdfApi(
        `/api/logistica/traslados/${id}/pdf`,
        `nota_despacho_${numeroTraslado || id}.pdf`
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo descargar la Nota de Despacho PDF."
      );
    }
  };

  const abrirPdfTraslado = async (t: TrasladoResumen) => {
    await abrirPdfTrasladoPorId(t.id, t.numero_traslado);
  };

  const abrirModalRecepcion = (t: TrasladoResumen) => {
    const inicial: Record<
      number,
      { verificado: boolean; cantidad_recibida: number; observacion_recepcion: string }
    > = {};
    for (const d of t.detalles) {
      inicial[d.id] = {
        verificado: Boolean(d.verificado),
        cantidad_recibida: d.cantidad_recibida ?? d.cantidad,
        observacion_recepcion: d.observacion_recepcion || "",
      };
    }
    setChecksItems(inicial);
    setNotaRecepcion("Recibido conforme");
    setTrasladoRecibir(t);
  };

  const confirmarRecepcionConChequeo = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!trasladoRecibir) return;
    setError(null);
    setExito(null);
    setProcesando(true);
    try {
      const items_verificados = trasladoRecibir.detalles.map((d) => {
        const st = checksItems[d.id];
        return {
          detalle_id: d.id,
          verificado: st ? st.verificado : true,
          cantidad_recibida: st ? st.cantidad_recibida : d.cantidad,
          observacion_recepcion: st ? st.observacion_recepcion : "",
        };
      });
      await solicitarApi(`/api/logistica/traslados/${trasladoRecibir.id}/confirmar`, {
        method: "POST",
        body: JSON.stringify({
          nota_recepcion: notaRecepcion.trim(),
          items_verificados,
        }),
      });
      setExito(
        `Traslado ${trasladoRecibir.numero_traslado} recibido y verificado. Stock ingresado en destino.`
      );
      setTrasladoRecibir(null);
      await cargarDatos();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo confirmar traslado."
      );
    } finally {
      setProcesando(false);
    }
  };

  const manejarAnular = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!trasladoAnular) return;
    setError(null);
    setExito(null);
    setProcesando(true);
    try {
      await solicitarApi(
        `/api/logistica/traslados/${trasladoAnular.id}/anular`,
        {
          method: "POST",
          body: JSON.stringify({ motivo: motivoAnulacion.trim() }),
        }
      );
      setTrasladoAnular(null);
      setMotivoAnulacion("");
      setExito("Traslado anulado y equipos devueltos a origen.");
      await cargarDatos();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo anular traslado."
      );
    } finally {
      setProcesando(false);
    }
  };

  const miSucursalId = usuario?.sucursal?.id ?? null;
  const trasladosBase = useMemo(
    () =>
      pestana === "por_recibir"
        ? traslados.filter(
            (t) =>
              t.estado === "EN_TRANSITO" &&
              (miSucursalId === null || t.destino_id === miSucursalId)
          )
        : traslados,
    [traslados, pestana, miSucursalId]
  );

  const trasladosVisibles = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    if (!q) return trasladosBase;
    return trasladosBase.filter((t) => {
      const items = t.detalles
        .map((d) => `${d.serial || ""} ${d.modelo || ""} ${d.sku || ""}`)
        .join(" ");
      return [
        t.numero_traslado,
        t.origen || "",
        t.destino || "",
        t.estado,
        t.enviado_por || "",
        t.recibido_por || "",
        t.nota || "",
        items,
      ]
        .join(" ")
        .toLowerCase()
        .includes(q);
    });
  }, [trasladosBase, busqueda]);

  const copiarTrasladoWa = async (t: TrasladoResumen) => {
    await copiarTextoPortapapeles(formatearWhatsAppTraslado(t));
    setCopiadoId(t.id);
    setExito(`Traslado ${t.numero_traslado} copiado para WhatsApp.`);
    setTimeout(
      () => setCopiadoId((prev) => (prev === t.id ? null : prev)),
      2500
    );
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-slate-900">
            Traslados Seguros en 2 Pasos
          </h2>
          <p className="text-sm text-slate-500">
            Los equipos en tránsito quedan bloqueados hasta confirmar su
            recepción física en la sucursal destino.
          </p>
        </div>

        {puedeEnviar && (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void descargarPlantillaLogistica("TRASLADO")}
              className="inline-flex items-center gap-2 px-3.5 py-2.5 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-xs font-bold cursor-pointer"
            >
              <Download className="w-4 h-4 text-[#003566]" />
              Descargar Plantilla (.xlsx)
            </button>
            <button
              type="button"
              onClick={() => setModalMasivo(true)}
              className="inline-flex items-center gap-2 px-3.5 py-2.5 rounded-xl border border-[#003566]/30 bg-sky-50 hover:bg-sky-100 text-[#003566] text-xs font-bold cursor-pointer"
            >
              <FileSpreadsheet className="w-4 h-4" />
              Carga Masiva
            </button>
            <button
              type="button"
              onClick={() => setModalCrear(true)}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-sm font-bold cursor-pointer"
            >
              <Plus className="w-4 h-4" />
              Nuevo traslado
            </button>
          </div>
        )}
      </div>

      {/* Dos pestañas claras */}
      <div className="flex gap-2 border-b border-slate-200 pb-2">
        <button
          type="button"
          onClick={() => setPestana("enviados")}
          className={`px-4 py-2 rounded-xl text-sm font-bold cursor-pointer ${
            pestana === "enviados"
              ? "bg-[#003566] text-white"
              : "bg-white border border-slate-200 text-slate-700"
          }`}
        >
          Enviados / En tránsito ({traslados.length})
        </button>
        <button
          type="button"
          onClick={() => setPestana("por_recibir")}
          className={`px-4 py-2 rounded-xl text-sm font-bold cursor-pointer ${
            pestana === "por_recibir"
              ? "bg-[#003566] text-white"
              : "bg-white border border-slate-200 text-slate-700"
          }`}
        >
          Por recibir en mi sucursal
        </button>
      </div>

      {error && (
        <div className="flex items-center gap-2.5 p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex flex-wrap items-center justify-between gap-2.5 p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-sm text-emerald-700">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>{exito}</span>
          </div>
          {(ultimoTrasladoId || ultimoTrasladoWa) && (
            <div className="flex flex-wrap items-center gap-2">
              {ultimoTrasladoId && (
                <button
                  type="button"
                  onClick={() =>
                    void abrirPdfTrasladoPorId(
                      ultimoTrasladoId,
                      ultimoTrasladoNumero
                    )
                  }
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold cursor-pointer"
                >
                  <Printer className="w-3.5 h-3.5" />
                  Nota de Despacho PDF
                </button>
              )}
              {ultimoTrasladoWa && (
                <button
                  type="button"
                  onClick={() => {
                    void copiarTextoPortapapeles(ultimoTrasladoWa);
                    setExito("Reporte del traslado copiado para WhatsApp.");
                  }}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
                >
                  <Copy className="w-3.5 h-3.5" />
                  Copiar traslado para WhatsApp
                </button>
              )}
            </div>
          )}
        </div>
      )}

      <div className="bg-white rounded-2xl border border-slate-200 p-4">
        <BuscadorTabla
          valor={busqueda}
          alCambiar={setBusqueda}
          placeholder="Buscar por nro. de traslado, serial, origen, destino, estado o usuario..."
          totalRegistros={trasladosBase.length}
          totalFiltrados={trasladosVisibles.length}
        />
      </div>

      <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
        {cargando ? (
          <div className="p-6 space-y-3">
            {[1, 2, 3].map((i) => (
              <div
                key={i}
                className="h-14 rounded-xl bg-slate-100 animate-pulse"
              />
            ))}
          </div>
        ) : trasladosVisibles.length === 0 ? (
          <div className="p-10 text-center space-y-2">
            <Truck className="w-10 h-10 text-slate-300 mx-auto" />
            <p className="text-sm font-semibold text-slate-600">
              No hay traslados en esta bandeja.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Traslado</th>
                  <th className="px-4 py-3">Ruta</th>
                  <th className="px-4 py-3">Seriales / Ítems</th>
                  <th className="px-4 py-3">Estado</th>
                  <th className="px-4 py-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {trasladosVisibles.map((t) => (
                  <tr key={t.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3">
                      <p className="font-mono font-bold text-slate-900">
                        {t.numero_traslado}
                      </p>
                      <p className="text-xs text-slate-500">
                        Envía: {t.enviado_por}
                      </p>
                    </td>
                    <td className="px-4 py-3 font-semibold">
                      {t.origen} → {t.destino}
                    </td>
                    <td className="px-4 py-3 text-xs">
                      <div className="space-y-0.5">
                        {t.detalles.map((d) => (
                          <div key={d.id} className="font-mono">
                            {d.serial ? (
                              <span>
                                <strong>{d.serial}</strong>{" "}
                                <span className="font-sans text-slate-500">
                                  {d.modelo || ""}
                                </span>
                              </span>
                            ) : (
                              <span>
                                <strong>{d.sku}</strong>{" "}
                                <span className="font-sans text-slate-600">
                                  {d.descripcion ? `· ${d.descripcion}` : ""}
                                </span>{" "}
                                <span className="font-bold text-[#003566]">
                                  (x{d.cantidad})
                                </span>
                              </span>
                            )}
                          </div>
                        ))}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`px-2 py-0.5 rounded-full text-xs font-bold ${
                          t.estado === "RECIBIDO"
                            ? "bg-emerald-50 text-emerald-700"
                            : t.estado === "ANULADO"
                            ? "bg-slate-200 text-slate-600"
                            : "bg-amber-50 text-amber-800"
                        }`}
                      >
                        {t.estado}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right space-x-2 whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => void abrirPdfTraslado(t)}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold cursor-pointer"
                      >
                        <Printer className="w-3.5 h-3.5" />
                        Nota de Despacho PDF
                      </button>
                      <button
                        type="button"
                        title="Imprimir etiquetas en serie (50×30mm horizontal NIIMBOT B1) de todos los equipos de este traslado"
                        onClick={() =>
                          void abrirPdfEnPestanaApi(
                            `/api/logistica/traslados/${t.id}/etiquetas-pdf?formato=termica`
                          )
                        }
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-[#003566]/30 bg-[#EDF3FA] hover:bg-[#003566] hover:text-white text-[#003566] text-xs font-bold cursor-pointer"
                      >
                        <Printer className="w-3.5 h-3.5" />
                        Etiquetas 50×30
                      </button>
                      <button
                        type="button"
                        title="Imprimir etiquetas en serie (Carta 2×4) de todos los equipos de este traslado"
                        onClick={() =>
                          void abrirPdfEnPestanaApi(
                            `/api/logistica/traslados/${t.id}/etiquetas-pdf?formato=carta`
                          )
                        }
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 text-slate-700 text-xs font-bold cursor-pointer"
                      >
                        <Printer className="w-3.5 h-3.5" />
                        Carta
                      </button>
                      <button
                        type="button"
                        onClick={() => void copiarTrasladoWa(t)}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-emerald-300 bg-emerald-50 text-emerald-800 text-xs font-bold cursor-pointer"
                      >
                        <Copy className="w-3.5 h-3.5" />
                        {copiadoId === t.id ? "¡Copiado!" : "WhatsApp"}
                      </button>
                      {t.estado === "EN_TRANSITO" && (
                        <>
                          <button
                            type="button"
                            onClick={() => abrirModalRecepcion(t)}
                            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
                          >
                            <ClipboardCheck className="w-3.5 h-3.5" />
                            Chequear y Recibir
                          </button>
                          {puedeEnviar && (
                            <button
                              type="button"
                              onClick={() => {
                                setMotivoAnulacion("");
                                setTrasladoAnular(t);
                              }}
                              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-red-300 text-red-700 hover:bg-red-50 text-xs font-bold cursor-pointer"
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

      {/* Modal crear traslado */}
      {modalCrear && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-2xl w-full p-6 shadow-xl space-y-4 max-h-[90vh] overflow-y-auto">
            <h3 className="text-lg font-black text-slate-900">
              Enviar traslado en 2 pasos (Equipos, Componentes y Accesorios)
            </h3>
            <form onSubmit={manejarCrearTraslado} className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Origen
                  </label>
                  <select
                    required
                    value={origenId}
                    onChange={(e) => {
                      setOrigenId(e.target.value);
                      setEquiposSeleccionados([]);
                      setComponentesCantidades({});
                    }}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  >
                    <option value="">Seleccionar...</option>
                    {sucursales
                      .filter((s) => s.estado === "ACTIVA")
                      .map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.nombre}
                        </option>
                      ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Destino
                  </label>
                  <select
                    required
                    value={destinoId}
                    onChange={(e) => setDestinoId(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  >
                    <option value="">Seleccionar...</option>
                    {sucursales
                      .filter((s) => s.estado === "ACTIVA")
                      .map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.nombre}
                        </option>
                      ))}
                  </select>
                </div>
              </div>

              {/* Pestañas Equipos vs Componentes y Accesorios */}
              <div className="space-y-2.5 pt-1">
                <div className="inline-flex rounded-xl bg-slate-100 p-1 gap-1">
                  <button
                    type="button"
                    onClick={() => setTabModal("equipos")}
                    className={`px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer transition ${
                      tabModal === "equipos"
                        ? "bg-[#003566] text-white shadow-xs"
                        : "text-slate-600 hover:text-slate-900"
                    }`}
                  >
                    Equipos / Laptops ({equiposDisponibles.length})
                    {equiposSeleccionados.length > 0
                      ? ` · ${equiposSeleccionados.length} sel.`
                      : ""}
                  </button>
                  <button
                    type="button"
                    onClick={() => setTabModal("componentes")}
                    className={`px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer transition ${
                      tabModal === "componentes"
                        ? "bg-[#003566] text-white shadow-xs"
                        : "text-slate-600 hover:text-slate-900"
                    }`}
                  >
                    Componentes y Accesorios ({componentesDisponibles.length})
                    {componentesSeleccionadosLista.length > 0
                      ? ` · ${componentesSeleccionadosLista.reduce((acc, c) => acc + c.cantidad, 0)} uds.`
                      : ""}
                  </button>
                </div>
                <div className="relative w-full">
                  <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                  <input
                    type="text"
                    value={busquedaModal}
                    onChange={(e) => setBusquedaModal(e.target.value)}
                    placeholder="Buscar por serial, modelo, SKU, componente o accesorio..."
                    className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-xs focus:outline-none focus:ring-2 focus:ring-[#003566]/30 focus:border-[#003566]"
                  />
                </div>
              </div>

              {tabModal === "equipos" ? (
                <div className="max-h-56 overflow-y-auto border border-slate-200 rounded-xl p-2 space-y-1">
                  {equiposModalFiltrados.length === 0 ? (
                    <p className="text-xs text-slate-500 p-2">
                      {origenId
                        ? "No hay equipos disponibles que coincidan con el filtro."
                        : "Selecciona una sucursal de origen para ver el inventario disponible."}
                    </p>
                  ) : (
                    equiposModalFiltrados.map((eq) => (
                      <label
                        key={eq.id}
                        className="flex items-center gap-2 text-xs p-1.5 rounded-lg hover:bg-slate-50 cursor-pointer"
                      >
                        <input
                          type="checkbox"
                          checked={equiposSeleccionados.includes(eq.id)}
                          onChange={() =>
                            setEquiposSeleccionados((prev) =>
                              prev.includes(eq.id)
                                ? prev.filter((x) => x !== eq.id)
                                : [...prev, eq.id]
                            )
                          }
                        />
                        <span className="font-mono font-bold">{eq.serial}</span>
                        <span className="text-slate-600">{eq.modelo}</span>
                        <span className="ml-auto text-[10px] font-bold text-slate-500">
                          {eq.estado}
                        </span>
                      </label>
                    ))
                  )}
                </div>
              ) : (
                <div className="max-h-56 overflow-y-auto border border-slate-200 rounded-xl divide-y divide-slate-100">
                  {componentesModalFiltrados.length === 0 ? (
                    <p className="text-xs text-slate-500 p-3">
                      {origenId
                        ? "No hay componentes ni accesorios con stock disponible en esta sucursal."
                        : "Selecciona una sucursal de origen para ver componentes y accesorios disponibles."}
                    </p>
                  ) : (
                    componentesModalFiltrados.map((comp) => {
                      const cantActual = componentesCantidades[comp.articulo_id] ?? 0;
                      return (
                        <div
                          key={`${comp.articulo_id}-${comp.sucursal_id}`}
                          className="flex items-center justify-between gap-3 px-3 py-2 text-xs hover:bg-slate-50"
                        >
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <span className="font-mono font-bold text-slate-900">
                                {comp.sku}
                              </span>
                              <span className="px-1.5 py-0.5 rounded bg-sky-100 text-[10px] font-bold text-[#003566]">
                                {comp.tipo || "COMPONENTE"}
                              </span>
                            </div>
                            <p className="text-slate-600 truncate">
                              {comp.descripcion}
                            </p>
                          </div>
                          <div className="flex items-center gap-2 shrink-0">
                            <span className="text-[11px] font-semibold text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded-lg">
                              Disp: {comp.stock_actual}
                            </span>
                            <input
                              type="number"
                              min={0}
                              max={comp.stock_actual}
                              value={cantActual}
                              onChange={(e) => {
                                const val = Math.max(
                                  0,
                                  Math.min(
                                    comp.stock_actual,
                                    Math.floor(Number(e.target.value) || 0)
                                  )
                                );
                                setComponentesCantidades((prev) => ({
                                  ...prev,
                                  [comp.articulo_id]: val,
                                }));
                              }}
                              className="w-16 px-2 py-1 rounded-lg border border-slate-300 text-center font-bold tabular-nums"
                              aria-label={`Cantidad a trasladar de ${comp.descripcion}`}
                            />
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              )}

              {(equiposSeleccionados.length > 0 ||
                componentesSeleccionadosLista.length > 0) && (
                <div className="rounded-xl bg-[#EDF3FA] border border-[#003566]/30 px-3 py-2 text-xs font-semibold text-[#001D3D]">
                  Resumen a trasladar: <strong>{equiposSeleccionados.length}</strong>{" "}
                  equipo(s) y{" "}
                  <strong>
                    {componentesSeleccionadosLista.reduce(
                      (acc, c) => acc + c.cantidad,
                      0
                    )}
                  </strong>{" "}
                  unidad(es) de componentes/accesorios.
                </div>
              )}

              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Nota de despacho
                </label>
                <input
                  type="text"
                  value={nota}
                  onChange={(e) => setNota(e.target.value)}
                  placeholder="Ej. Reposición de cargadores, SSD y laptops..."
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setModalCrear(false)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={procesando}
                  className="px-4 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-sm font-bold disabled:opacity-60 cursor-pointer"
                >
                  {procesando ? "Enviando..." : "Enviar traslado"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal anular */}
      {trasladoAnular && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <h3 className="text-lg font-black text-slate-900">
              Anular traslado {trasladoAnular.numero_traslado}
            </h3>
            <form onSubmit={manejarAnular} className="space-y-3">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Motivo obligatorio de anulación
                </label>
                <input
                  type="text"
                  required
                  minLength={3}
                  value={motivoAnulacion}
                  onChange={(e) => setMotivoAnulacion(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setTrasladoAnular(null)}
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

      {/* Modal de Chequeo Ítem por Ítem y Recepción */}
      {trasladoRecibir && (
        <div className="fixed inset-0 z-50 bg-black/45 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-3xl w-full shadow-2xl border border-slate-200 overflow-hidden max-h-[90vh] flex flex-col">
            <div className="flex items-center justify-between bg-[#003566] px-5 py-3.5 text-white">
              <div>
                <h3 className="font-bold text-sm">
                  Recepción de Traslado · {trasladoRecibir.numero_traslado}
                </h3>
                <p className="text-[11px] text-blue-100">
                  {trasladoRecibir.origen} → {trasladoRecibir.destino}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setTrasladoRecibir(null)}
                className="text-white/80 hover:text-white cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form
              onSubmit={confirmarRecepcionConChequeo}
              className="p-5 space-y-4 overflow-y-auto"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-bold text-slate-700">
                  Verificados:{" "}
                  {
                    trasladoRecibir.detalles.filter((d) => checksItems[d.id]?.verificado)
                      .length
                  }{" "}
                  / {trasladoRecibir.detalles.length} ítems
                </span>
                <button
                  type="button"
                  onClick={() => {
                    const todos: typeof checksItems = {};
                    for (const d of trasladoRecibir.detalles) {
                      todos[d.id] = {
                        verificado: true,
                        cantidad_recibida: checksItems[d.id]?.cantidad_recibida ?? d.cantidad,
                        observacion_recepcion: checksItems[d.id]?.observacion_recepcion ?? "",
                      };
                    }
                    setChecksItems(todos);
                  }}
                  className="px-3 py-1 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs font-bold hover:bg-emerald-100 cursor-pointer"
                >
                  ✓ Marcar todos verificados
                </button>
              </div>

              <div className="border border-slate-200 rounded-xl overflow-hidden">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                    <tr>
                      <th className="px-3 py-2 w-10 text-center">OK</th>
                      <th className="px-3 py-2">Ítem / Serial</th>
                      <th className="px-3 py-2 text-center">Env.</th>
                      <th className="px-3 py-2 w-24 text-center">Recibida</th>
                      <th className="px-3 py-2">Observación / Novedad</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {trasladoRecibir.detalles.map((d) => {
                      const st = checksItems[d.id] || {
                        verificado: false,
                        cantidad_recibida: d.cantidad,
                        observacion_recepcion: "",
                      };
                      const esEquipo = Boolean(d.equipo_id);
                      return (
                        <tr key={d.id} className={st.verificado ? "bg-emerald-50/40" : ""}>
                          <td className="px-3 py-2 text-center">
                            <input
                              type="checkbox"
                              checked={st.verificado}
                              onChange={(e) =>
                                setChecksItems((prev) => ({
                                  ...prev,
                                  [d.id]: { ...st, verificado: e.target.checked },
                                }))
                              }
                            />
                          </td>
                          <td className="px-3 py-2">
                            <div className="font-bold text-slate-900">
                              {esEquipo
                                ? d.modelo || "Equipo"
                                : `${d.sku || ""} · ${d.descripcion || ""}`}
                            </div>
                            <div className="text-[11px] font-mono text-slate-500">
                              {esEquipo ? `Serial: ${d.serial}` : "Producto por cantidad"}
                            </div>
                          </td>
                          <td className="px-3 py-2 text-center font-bold">{d.cantidad}</td>
                          <td className="px-3 py-2 text-center">
                            {esEquipo ? (
                              <span className="font-bold">{st.verificado ? 1 : 0}</span>
                            ) : (
                              <input
                                type="number"
                                min={0}
                                max={d.cantidad}
                                value={st.cantidad_recibida}
                                onChange={(e) =>
                                  setChecksItems((prev) => ({
                                    ...prev,
                                    [d.id]: {
                                      ...st,
                                      cantidad_recibida: Number(e.target.value || 0),
                                    },
                                  }))
                                }
                                className="w-16 px-2 py-1 rounded-lg border border-slate-300 text-center"
                              />
                            )}
                          </td>
                          <td className="px-3 py-2">
                            <input
                              type="text"
                              value={st.observacion_recepcion}
                              onChange={(e) =>
                                setChecksItems((prev) => ({
                                  ...prev,
                                  [d.id]: { ...st, observacion_recepcion: e.target.value },
                                }))
                              }
                              placeholder="Opcional (ej. faltante o novedad)"
                              className="w-full px-2 py-1 rounded-lg border border-slate-200 text-xs"
                            />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Nota general de recepción
                </label>
                <input
                  type="text"
                  value={notaRecepcion}
                  onChange={(e) => setNotaRecepcion(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setTrasladoRecibir(null)}
                  className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-bold text-slate-700 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={procesando}
                  className="px-5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold disabled:opacity-60 cursor-pointer flex items-center gap-1.5"
                >
                  <CheckCircle2 className="w-4 h-4" />
                  {procesando ? "Procesando..." : "Recibido · Ingresar Stock"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <ModalCargaMasiva
        abierto={modalMasivo}
        alCerrar={() => setModalMasivo(false)}
        tipo="TRASLADO"
        titulo="Carga Masiva — Traslado entre Almacenes"
        sucursales={sucursales.filter((s) => s.estado === "ACTIVA")}
        alCompletar={() => {
          void cargarDatos();
        }}
      />
    </div>
  );
}
