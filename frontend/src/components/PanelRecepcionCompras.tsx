"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  PackagePlus,
  Plus,
  ScanBarcode,
  Trash2,
  Upload,
} from "lucide-react";
import {
  descargarPdfApi,
  ErrorApi,
  formatearUsd,
  solicitarApi,
  subirArchivoApi,
} from "@/servicios/api";
import type { ArticuloCatalogo, CatalogoPaginado, Sucursal } from "@/tipos/dominio";

type ModoCarga = "UNO_A_UNO" | "MASIVA";
type CondicionLlegada = "EXCELENTE" | "BUENO" | "CON_DETALLES" | "CON_FALLA";
type EstadoInicialEquipo = "PENDIENTE_REVISION" | "POR_PREPARAR" | "HOSPITAL" | "CEMENTERIO" | "LISTO";

interface CompraPendienteRecepcion {
  id: number;
  numero_compra: string;
  origen: string;
  proveedor: string;
  fecha: string;
  factura_orden: string;
  numero_guia: string;
  estado: string;
  equipos_recibidos: number;
  cantidad_esperada: number;
  descripcion_lote?: string;
  monto_mercancia_usd?: number;
  envio_miami_usd?: number;
  gastos_envio_venezuela_usd?: number;
}

interface FilaEquipoEscaneado {
  uid: string;
  serial: string;
  modelo: string;
  articulo_id: string;
  ram: string;
  almacenamiento: string;
  condicion_llegada: CondicionLlegada;
  incluye_cargador: boolean;
  observaciones_llegada: string;
  estado_inicial: EstadoInicialEquipo;
  primer_costo_usd: string;
}

interface FilaComponenteRecepcion {
  uid: string;
  articulo_id: string;
  descripcion: string;
  categoria: string;
  sku: string;
  cantidad: string;
  costo_unitario_usd: string;
}

interface FilaPreviewMasiva {
  fila: number;
  tipo: "EQUIPO" | "COMPONENTE";
  valida: boolean;
  errores: string[];
  serial: string;
  sku?: string;
  sku_generado_auto?: boolean;
  sku_o_modelo: string;
  descripcion?: string;
  categoria?: string;
  articulo_id: number | null;
  ram: string;
  almacenamiento: string;
  condicion_llegada: CondicionLlegada;
  incluye_cargador: boolean;
  observaciones_llegada: string;
  estado_inicial: EstadoInicialEquipo;
  cantidad: number;
}

interface RespuestaPreviewMasiva {
  compra_id: number;
  numero_compra: string;
  total_filas: number;
  validas: number;
  con_errores: number;
  filas: FilaPreviewMasiva[];
}

export default function PanelRecepcionCompras() {
  const [compras, setCompras] = useState<CompraPendienteRecepcion[]>([]);
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [catalogo, setCatalogo] = useState<ArticuloCatalogo[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const [compraId, setCompraId] = useState("");
  const [sucursalDestinoId, setSucursalDestinoId] = useState("");
  const [gastosVzla, setGastosVzla] = useState("");
  const [cerrarCompra, setCerrarCompra] = useState(false);
  const [modoCarga, setModoCarga] = useState<ModoCarga>("UNO_A_UNO");

  // Modo 1 a 1
  const [serialInput, setSerialInput] = useState("");
  const [modeloDefault, setModeloDefault] = useState("");
  const [ramDefault, setRamDefault] = useState("");
  const [discoDefault, setDiscoDefault] = useState("");
  const [estadoDefault, setEstadoDefault] = useState<EstadoInicialEquipo>("POR_PREPARAR");
  const [condicionDefault, setCondicionDefault] = useState<CondicionLlegada>("BUENO");
  const [filasEquipos, setFilasEquipos] = useState<FilaEquipoEscaneado[]>([]);
  const [filasComp, setFilasComp] = useState<FilaComponenteRecepcion[]>([]);
  const [procesando, setProcesando] = useState(false);

  // Modo Masivo Excel/CSV
  const [archivoExcel, setArchivoExcel] = useState<File | null>(null);
  const [preview, setPreview] = useState<RespuestaPreviewMasiva | null>(null);
  const [validandoArchivo, setValidandoArchivo] = useState(false);

  const refScan = useRef<HTMLInputElement>(null);

  const cargarDatos = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [respCompras, respSucs, respCat] = await Promise.all([
        solicitarApi<CompraPendienteRecepcion[]>("/api/logistica/compras/pendientes-recepcion"),
        solicitarApi<Sucursal[]>("/api/sucursales"),
        solicitarApi<CatalogoPaginado>("/api/catalogo?por_pagina=300").catch(() => ({
          total: 0,
          elementos: [],
        })),
      ]);
      setCompras(respCompras);
      setSucursales(respSucs);
      setCatalogo(respCat.elementos || []);
      if (respSucs.length > 0 && !sucursalDestinoId) {
        setSucursalDestinoId(String(respSucs[0].id));
      }
      if (respCompras.length > 0 && !compraId) {
        setCompraId(String(respCompras[0].id));
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron cargar las compras pendientes de recepción."
      );
    } finally {
      setCargando(false);
    }
  }, [compraId, sucursalDestinoId]);

  useEffect(() => {
    void cargarDatos();
  }, [cargarDatos]);

  const compraActiva = compras.find((c) => String(c.id) === compraId);

  const agregarSerial = (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    const limpio = serialInput.trim().replace(/\s+/g, "").toUpperCase();
    if (!limpio) return;
    if (filasEquipos.some((f) => f.serial === limpio)) {
      setError(`El serial ${limpio} ya está en la lista de recepción.`);
      setSerialInput("");
      return;
    }
    setError(null);
    setFilasEquipos((prev) => [
      {
        uid: `${Date.now()}-${Math.random()}`,
        serial: limpio,
        modelo: modeloDefault.trim(),
        articulo_id: "",
        ram: ramDefault.trim(),
        almacenamiento: discoDefault.trim(),
        condicion_llegada: condicionDefault,
        incluye_cargador: true,
        observaciones_llegada: "",
        estado_inicial: estadoDefault,
        primer_costo_usd: "",
      },
      ...prev,
    ]);
    setSerialInput("");
    refScan.current?.focus();
  };

  const agregarComponente = () => {
    setFilasComp((prev) => [
      ...prev,
      {
        uid: `${Date.now()}-${Math.random()}`,
        articulo_id: "",
        descripcion: "",
        categoria: "REPUESTO",
        sku: "",
        cantidad: "1",
        costo_unitario_usd: "0",
      },
    ]);
  };

  const descargarPlantilla = async () => {
    setError(null);
    try {
      await descargarPdfApi(
        "/api/logistica/compras/plantilla-recepcion.xlsx",
        "alfa_plantilla_recepcion_compras.xlsx"
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo descargar la plantilla de recepción."
      );
    }
  };

  const validarArchivoMasivo = async () => {
    if (!compraId || !archivoExcel) {
      setError("Selecciona una compra y un archivo .xlsx o .csv primero.");
      return;
    }
    setValidandoArchivo(true);
    setError(null);
    setExito(null);
    setPreview(null);
    try {
      const fd = new FormData();
      fd.append("archivo", archivoExcel);
      const resp = await subirArchivoApi<RespuestaPreviewMasiva>(
        `/api/logistica/compras/${compraId}/recibir/preview`,
        fd
      );
      setPreview(resp);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo validar el archivo de recepción."
      );
    } finally {
      setValidandoArchivo(false);
    }
  };

  const confirmarRecepcionUnoAUno = async () => {
    if (!compraId || !sucursalDestinoId) {
      setError("Selecciona la compra y la sede destino.");
      return;
    }
    if (filasEquipos.length === 0 && filasComp.length === 0) {
      setError("Agrega al menos un equipo serializado o un componente para recibir.");
      return;
    }
    setProcesando(true);
    setError(null);
    setExito(null);
    try {
      const payload = {
        sucursal_destino_id: Number(sucursalDestinoId),
        gastos_envio_venezuela_usd: gastosVzla.trim() ? Number(gastosVzla) : null,
        cerrar_compra: cerrarCompra,
        equipos: filasEquipos.map((f) => ({
          serial: f.serial,
          modelo: f.modelo,
          articulo_id: f.articulo_id ? Number(f.articulo_id) : null,
          ram: f.ram,
          almacenamiento: f.almacenamiento,
          condicion_llegada: f.condicion_llegada,
          incluye_cargador: f.incluye_cargador,
          observaciones_llegada: f.observaciones_llegada,
          estado_inicial: f.estado_inicial,
          primer_costo_usd: f.primer_costo_usd.trim() ? Number(f.primer_costo_usd) : null,
        })),
        componentes: filasComp
          .filter((c) => c.articulo_id || c.descripcion.trim() || c.sku.trim())
          .map((c) => ({
            articulo_id: c.articulo_id ? Number(c.articulo_id) : null,
            sku: c.sku.trim() || null,
            descripcion: c.descripcion.trim() || null,
            categoria: c.categoria.trim() || "REPUESTO",
            tipo: c.categoria.toUpperCase() === "ACCESORIO" ? "ACCESORIO" : "COMPONENTE",
            cantidad: Math.max(1, Number(c.cantidad) || 1),
            costo_unitario_usd: Math.max(0, Number(c.costo_unitario_usd) || 0),
          })),
      };
      const resp = await solicitarApi<{
        numero_compra: string;
        equipos_recibidos: number;
        componentes_recibidos: number;
        estado_compra: string;
      }>(`/api/logistica/compras/${compraId}/recibir`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      setExito(
        `Recepción confirmada para ${resp.numero_compra}: ${resp.equipos_recibidos} equipo(s) y ${resp.componentes_recibidos} componente(s) ingresados (${resp.estado_compra}).`
      );
      setFilasEquipos([]);
      setFilasComp([]);
      setCerrarCompra(false);
      await cargarDatos();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo confirmar la recepción."
      );
    } finally {
      setProcesando(false);
    }
  };

  const confirmarRecepcionMasiva = async () => {
    if (!preview || !compraId || !sucursalDestinoId) return;
    const validas = preview.filas.filter((f) => f.valida);
    if (validas.length === 0) {
      setError("No hay filas válidas para confirmar.");
      return;
    }
    setProcesando(true);
    setError(null);
    setExito(null);
    try {
      const equipos = validas
        .filter((f) => f.tipo === "EQUIPO")
        .map((f) => ({
          serial: f.serial,
          modelo: f.sku_o_modelo,
          articulo_id: f.articulo_id,
          ram: f.ram,
          almacenamiento: f.almacenamiento,
          categoria: f.categoria || "Laptop",
          condicion_llegada: f.condicion_llegada,
          incluye_cargador: f.incluye_cargador,
          observaciones_llegada: f.observaciones_llegada,
          estado_inicial: f.estado_inicial,
        }));
      const componentes = validas
        .filter((f) => f.tipo === "COMPONENTE")
        .map((f) => ({
          articulo_id: f.articulo_id,
          sku: f.sku || null,
          descripcion: f.descripcion || f.sku_o_modelo,
          categoria: f.categoria || "REPUESTO",
          tipo: (f.categoria || "").toUpperCase() === "ACCESORIO" ? "ACCESORIO" : "COMPONENTE",
          cantidad: Math.max(1, f.cantidad || 1),
          costo_unitario_usd: 0,
        }));

      const resp = await solicitarApi<{
        numero_compra: string;
        equipos_recibidos: number;
        componentes_recibidos: number;
        estado_compra: string;
      }>(`/api/logistica/compras/${compraId}/recibir/confirmar`, {
        method: "POST",
        body: JSON.stringify({
          sucursal_destino_id: Number(sucursalDestinoId),
          gastos_envio_venezuela_usd: gastosVzla.trim() ? Number(gastosVzla) : null,
          cerrar_compra: cerrarCompra,
          equipos,
          componentes,
        }),
      });
      setExito(
        `Importación masiva confirmada para ${resp.numero_compra}: ${resp.equipos_recibidos} equipo(s) y ${resp.componentes_recibidos} componente(s) ingresados (${resp.estado_compra}).`
      );
      setPreview(null);
      setArchivoExcel(null);
      setCerrarCompra(false);
      await cargarDatos();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo confirmar la importación masiva."
      );
    } finally {
      setProcesando(false);
    }
  };

  return (
    <div className="space-y-5">
      {error && (
        <div className="flex items-center gap-2 p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-sm text-emerald-800">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* Selección de Compra y Sede Destino */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label className="block text-xs font-bold uppercase text-slate-500 mb-1">
              Compra Pendiente *
            </label>
            <select
              value={compraId}
              onChange={(e) => {
                setCompraId(e.target.value);
                setPreview(null);
              }}
              className="w-full px-3 py-2.5 rounded-xl border border-slate-300 bg-white text-sm font-semibold text-[#001D3D] focus:border-[#003566] focus:outline-none"
            >
              <option value="">
                {cargando ? "Cargando compras..." : "Seleccionar compra..."}
              </option>
              {compras.map((c) => (
                <option key={c.id} value={String(c.id)}>
                  {c.numero_compra} · {c.proveedor} ({c.estado})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-bold uppercase text-slate-500 mb-1">
              Sede / Almacén Destino *
            </label>
            <select
              value={sucursalDestinoId}
              onChange={(e) => setSucursalDestinoId(e.target.value)}
              className="w-full px-3 py-2.5 rounded-xl border border-slate-300 bg-white text-sm font-semibold text-[#001D3D] focus:border-[#003566] focus:outline-none"
            >
              <option value="">Seleccionar sede...</option>
              {sucursales.map((s) => (
                <option key={s.id} value={String(s.id)}>
                  {s.nombre}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-bold uppercase text-slate-500 mb-1">
              Gastos Envío Venezuela / Aduana (USD)
            </label>
            <input
              type="number"
              step="0.01"
              min="0"
              value={gastosVzla}
              onChange={(e) => setGastosVzla(e.target.value)}
              placeholder={
                compraActiva?.gastos_envio_venezuela_usd !== undefined
                  ? String(compraActiva.gastos_envio_venezuela_usd)
                  : "0.00"
              }
              className="w-full px-3 py-2.5 rounded-xl border border-slate-300 text-sm cifra-tabular focus:border-[#003566] focus:outline-none"
            />
          </div>
        </div>

        {compraActiva && (
          <div className="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-slate-100 text-xs">
            <div className="flex flex-wrap items-center gap-3 text-slate-600">
              <span>
                Proveedor: <strong className="text-[#001D3D]">{compraActiva.proveedor}</strong>
              </span>
              <span>
                Recibidos:{" "}
                <strong className="text-[#003566]">{compraActiva.equipos_recibidos}</strong>
              </span>
              {compraActiva.monto_mercancia_usd !== undefined && (
                <span>
                  Mercancía:{" "}
                  <strong className="text-[#001D3D]">
                    {formatearUsd(compraActiva.monto_mercancia_usd)}
                  </strong>
                </span>
              )}
            </div>

            <label className="inline-flex items-center gap-2 text-xs font-bold text-[#001D3D] cursor-pointer">
              <input
                type="checkbox"
                checked={cerrarCompra}
                onChange={(e) => setCerrarCompra(e.target.checked)}
              />
              Marcar compra como RECIBIDA (cerrar)
            </label>
          </div>
        )}
      </div>

      {/* Selector de Modo: Uno a Uno vs Masiva Excel */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-xl bg-[#EDF3FA] border border-[#003566]/15 p-1">
          <button
            type="button"
            onClick={() => setModoCarga("UNO_A_UNO")}
            className={`inline-flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-bold cursor-pointer transition-colors ${
              modoCarga === "UNO_A_UNO"
                ? "bg-[#001D3D] text-white shadow-xs"
                : "text-slate-600 hover:text-[#001D3D]"
            }`}
          >
            <ScanBarcode className="w-4 h-4" />
            Modo 1 a 1 (Escáner y Componentes)
          </button>
          <button
            type="button"
            onClick={() => setModoCarga("MASIVA")}
            className={`inline-flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-bold cursor-pointer transition-colors ${
              modoCarga === "MASIVA"
                ? "bg-[#001D3D] text-white shadow-xs"
                : "text-slate-600 hover:text-[#001D3D]"
            }`}
          >
            <FileSpreadsheet className="w-4 h-4" />
            Carga Masiva Excel / CSV
          </button>
        </div>

        <button
          type="button"
          onClick={() => void descargarPlantilla()}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-[#003566]/25 bg-white hover:bg-[#EDF3FA] text-[#003566] text-xs font-bold cursor-pointer"
        >
          <Download className="w-4 h-4" />
          Descargar Plantilla Excel
        </button>
      </div>

      {/* MODO 1 A 1 */}
      {modoCarga === "UNO_A_UNO" && (
        <div className="space-y-5">
          {/* Barra de escaneo rápido */}
          <form
            onSubmit={agregarSerial}
            className="bg-[#EDF3FA] border border-[#003566]/20 rounded-2xl p-4 space-y-3"
          >
            <div className="grid grid-cols-1 md:grid-cols-5 gap-3">
              <div className="md:col-span-2">
                <label className="block text-[11px] font-bold uppercase text-[#001D3D] mb-1">
                  Escanear / Escribir Serial *
                </label>
                <input
                  ref={refScan}
                  type="text"
                  value={serialInput}
                  onChange={(e) => setSerialInput(e.target.value)}
                  placeholder="Escanea el código de barras y presiona Enter..."
                  className="w-full px-3 py-2 rounded-xl border border-[#003566]/30 bg-white font-mono text-sm uppercase focus:border-[#003566] focus:outline-none"
                />
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase text-[#001D3D] mb-1">
                  Modelo por defecto
                </label>
                <input
                  type="text"
                  value={modeloDefault}
                  onChange={(e) => setModeloDefault(e.target.value)}
                  placeholder="Ej. ThinkPad T14 Gen 2"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-xs"
                />
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase text-[#001D3D] mb-1">
                  RAM / Disco
                </label>
                <div className="grid grid-cols-2 gap-1.5">
                  <input
                    type="text"
                    value={ramDefault}
                    onChange={(e) => setRamDefault(e.target.value)}
                    placeholder="16GB"
                    className="w-full px-2 py-2 rounded-xl border border-slate-300 bg-white text-xs"
                  />
                  <input
                    type="text"
                    value={discoDefault}
                    onChange={(e) => setDiscoDefault(e.target.value)}
                    placeholder="512GB"
                    className="w-full px-2 py-2 rounded-xl border border-slate-300 bg-white text-xs"
                  />
                </div>
              </div>
              <div className="flex items-end gap-2">
                <select
                  value={estadoDefault}
                  onChange={(e) => setEstadoDefault(e.target.value as EstadoInicialEquipo)}
                  className="flex-1 px-2 py-2 rounded-xl border border-slate-300 bg-white text-xs font-bold"
                >
                  <option value="POR_PREPARAR">Por Preparar</option>
                  <option value="PENDIENTE_REVISION">En Revisión</option>
                  <option value="HOSPITAL">Hospital</option>
                  <option value="LISTO">Listo Venta</option>
                </select>
                <button
                  type="submit"
                  className="px-3.5 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold cursor-pointer"
                >
                  Agregar
                </button>
              </div>
            </div>
          </form>

          {/* Tabla de equipos escaneados */}
          {filasEquipos.length > 0 && (
            <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
              <div className="px-4 py-3 bg-slate-50 border-b border-slate-200 flex items-center justify-between">
                <span className="text-xs font-black uppercase text-[#001D3D]">
                  Equipos Escaneados ({filasEquipos.length})
                </span>
                <select
                  value={condicionDefault}
                  onChange={(e) => setCondicionDefault(e.target.value as CondicionLlegada)}
                  className="px-2.5 py-1 rounded-lg border border-slate-200 text-xs bg-white"
                >
                  <option value="EXCELENTE">Condición defecto: EXCELENTE</option>
                  <option value="BUENO">Condición defecto: BUENO</option>
                  <option value="CON_DETALLES">Condición defecto: CON_DETALLES</option>
                  <option value="CON_FALLA">Condición defecto: CON_FALLA</option>
                </select>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-500">
                    <tr>
                      <th className="px-3 py-2">Serial</th>
                      <th className="px-3 py-2">Modelo</th>
                      <th className="px-3 py-2">RAM / Disco</th>
                      <th className="px-3 py-2">Condición</th>
                      <th className="px-3 py-2 text-center">Cargador</th>
                      <th className="px-3 py-2">Estado Inicial</th>
                      <th className="px-3 py-2">Observación</th>
                      <th className="px-3 py-2 text-right">Quitar</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {filasEquipos.map((f) => (
                      <tr key={f.uid}>
                        <td className="px-3 py-2 font-mono font-bold text-[#001D3D]">{f.serial}</td>
                        <td className="px-3 py-2">
                          <input
                            type="text"
                            value={f.modelo}
                            onChange={(e) =>
                              setFilasEquipos((prev) =>
                                prev.map((x) => (x.uid === f.uid ? { ...x, modelo: e.target.value } : x))
                              )
                            }
                            placeholder="Modelo..."
                            className="w-40 px-2 py-1 rounded-lg border border-slate-200 text-xs"
                          />
                        </td>
                        <td className="px-3 py-2 whitespace-nowrap">
                          {f.ram || "—"} / {f.almacenamiento || "—"}
                        </td>
                        <td className="px-3 py-2">
                          <select
                            value={f.condicion_llegada}
                            onChange={(e) =>
                              setFilasEquipos((prev) =>
                                prev.map((x) =>
                                  x.uid === f.uid
                                    ? { ...x, condicion_llegada: e.target.value as CondicionLlegada }
                                    : x
                                )
                              )
                            }
                            className="px-2 py-1 rounded-lg border border-slate-200 text-xs bg-white"
                          >
                            <option value="EXCELENTE">EXCELENTE</option>
                            <option value="BUENO">BUENO</option>
                            <option value="CON_DETALLES">CON_DETALLES</option>
                            <option value="CON_FALLA">CON_FALLA</option>
                          </select>
                        </td>
                        <td className="px-3 py-2 text-center">
                          <input
                            type="checkbox"
                            checked={f.incluye_cargador}
                            onChange={(e) =>
                              setFilasEquipos((prev) =>
                                prev.map((x) =>
                                  x.uid === f.uid ? { ...x, incluye_cargador: e.target.checked } : x
                                )
                              )
                            }
                          />
                        </td>
                        <td className="px-3 py-2">
                          <select
                            value={f.estado_inicial}
                            onChange={(e) =>
                              setFilasEquipos((prev) =>
                                prev.map((x) =>
                                  x.uid === f.uid
                                    ? { ...x, estado_inicial: e.target.value as EstadoInicialEquipo }
                                    : x
                                )
                              )
                            }
                            className="px-2 py-1 rounded-lg border border-slate-200 text-xs bg-white"
                          >
                            <option value="POR_PREPARAR">Por Preparar</option>
                            <option value="PENDIENTE_REVISION">En Revisión</option>
                            <option value="HOSPITAL">Hospital</option>
                            <option value="CEMENTERIO">Cementerio</option>
                            <option value="LISTO">Listo Venta</option>
                          </select>
                        </td>
                        <td className="px-3 py-2">
                          <input
                            type="text"
                            value={f.observaciones_llegada}
                            onChange={(e) =>
                              setFilasEquipos((prev) =>
                                prev.map((x) =>
                                  x.uid === f.uid ? { ...x, observaciones_llegada: e.target.value } : x
                                )
                              )
                            }
                            placeholder="Opcional..."
                            className="w-36 px-2 py-1 rounded-lg border border-slate-200 text-xs"
                          />
                        </td>
                        <td className="px-3 py-2 text-right">
                          <button
                            type="button"
                            onClick={() =>
                              setFilasEquipos((prev) => prev.filter((x) => x.uid !== f.uid))
                            }
                            className="p-1.5 rounded-lg text-red-600 hover:bg-red-50 cursor-pointer"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Componentes / Accesorios sin serial */}
          <div className="bg-white rounded-2xl border border-slate-200 p-4 space-y-3">
            <div className="flex items-center justify-between">
              <h4 className="text-xs font-black uppercase text-[#001D3D] flex items-center gap-1.5">
                <PackagePlus className="w-4 h-4 text-[#003566]" />
                Componentes / Accesorios ({filasComp.length})
              </h4>
              <button
                type="button"
                onClick={agregarComponente}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-[#EDF3FA] hover:bg-[#dce8f6] text-[#003566] text-xs font-bold cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5" />
                Agregar Componente
              </button>
            </div>

            {filasComp.map((c) => (
              <div key={c.uid} className="grid grid-cols-1 md:grid-cols-6 gap-2 items-center">
                <select
                  value={c.articulo_id}
                  onChange={(e) => {
                    const art = catalogo.find((a) => String(a.id) === e.target.value);
                    setFilasComp((prev) =>
                      prev.map((x) =>
                        x.uid === c.uid
                          ? {
                              ...x,
                              articulo_id: e.target.value,
                              descripcion: art ? art.descripcion : x.descripcion,
                              sku: art ? art.sku : x.sku,
                            }
                          : x
                      )
                    );
                  }}
                  className="md:col-span-2 px-2.5 py-2 rounded-xl border border-slate-300 text-xs bg-white"
                >
                  <option value="">Nuevo artículo (auto-SKU)...</option>
                  {catalogo.map((a) => (
                    <option key={a.id} value={String(a.id)}>
                      {a.sku} · {a.descripcion}
                    </option>
                  ))}
                </select>
                <input
                  type="text"
                  value={c.descripcion}
                  onChange={(e) =>
                    setFilasComp((prev) =>
                      prev.map((x) => (x.uid === c.uid ? { ...x, descripcion: e.target.value } : x))
                    )
                  }
                  placeholder="Descripción del componente"
                  className="md:col-span-2 px-2.5 py-2 rounded-xl border border-slate-300 text-xs"
                />
                <input
                  type="number"
                  min={1}
                  value={c.cantidad}
                  onChange={(e) =>
                    setFilasComp((prev) =>
                      prev.map((x) => (x.uid === c.uid ? { ...x, cantidad: e.target.value } : x))
                    )
                  }
                  placeholder="Cant."
                  className="px-2.5 py-2 rounded-xl border border-slate-300 text-xs"
                />
                <div className="flex items-center gap-1.5">
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={c.costo_unitario_usd}
                    onChange={(e) =>
                      setFilasComp((prev) =>
                        prev.map((x) =>
                          x.uid === c.uid ? { ...x, costo_unitario_usd: e.target.value } : x
                        )
                      )
                    }
                    placeholder="Costo $"
                    className="w-full px-2.5 py-2 rounded-xl border border-slate-300 text-xs"
                  />
                  <button
                    type="button"
                    onClick={() => setFilasComp((prev) => prev.filter((x) => x.uid !== c.uid))}
                    className="p-2 rounded-lg text-red-600 hover:bg-red-50 cursor-pointer"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>

          <div className="flex justify-end">
            <button
              type="button"
              disabled={procesando || (filasEquipos.length === 0 && filasComp.length === 0)}
              onClick={() => void confirmarRecepcionUnoAUno()}
              className="px-5 py-2.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-sm font-bold disabled:opacity-50 cursor-pointer"
            >
              {procesando ? "Procesando..." : "Confirmar Recepción en Inventario"}
            </button>
          </div>
        </div>
      )}

      {/* MODO MASIVO EXCEL / CSV */}
      {modoCarga === "MASIVA" && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4">
          <div className="flex flex-wrap items-center gap-3">
            <input
              type="file"
              accept=".xlsx,.csv"
              onChange={(e) => {
                setArchivoExcel(e.target.files?.[0] || null);
                setPreview(null);
              }}
              className="text-xs text-slate-600 file:mr-3 file:py-2 file:px-4 file:rounded-xl file:border-0 file:text-xs file:font-bold file:bg-[#EDF3FA] file:text-[#003566] hover:file:bg-[#dce8f6]"
            />
            <button
              type="button"
              disabled={validandoArchivo || !archivoExcel || !compraId}
              onClick={() => void validarArchivoMasivo()}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold disabled:opacity-50 cursor-pointer"
            >
              <Upload className="w-4 h-4" />
              {validandoArchivo ? "Validando..." : "Previsualizar y Validar Archivo"}
            </button>
          </div>

          {preview && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2 p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs">
                <div className="flex items-center gap-4">
                  <span>
                    Total filas: <strong>{preview.total_filas}</strong>
                  </span>
                  <span className="text-emerald-700 font-bold">
                    Válidas: {preview.validas}
                  </span>
                  <span className="text-red-600 font-bold">
                    Con errores: {preview.con_errores}
                  </span>
                </div>
                <button
                  type="button"
                  disabled={procesando || preview.validas === 0}
                  onClick={() => void confirmarRecepcionMasiva()}
                  className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold disabled:opacity-50 cursor-pointer"
                >
                  {procesando
                    ? "Confirmando..."
                    : `Confirmar ${preview.validas} Fila(s) Válida(s)`}
                </button>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 border-y border-slate-200 text-[10px] uppercase text-slate-500">
                    <tr>
                      <th className="px-3 py-2">Fila</th>
                      <th className="px-3 py-2">Tipo</th>
                      <th className="px-3 py-2">Serial / SKU</th>
                      <th className="px-3 py-2">Modelo / Descripción</th>
                      <th className="px-3 py-2">Condición</th>
                      <th className="px-3 py-2">Estado</th>
                      <th className="px-3 py-2">Validación</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {preview.filas.map((f) => (
                      <tr key={f.fila} className={f.valida ? "" : "bg-red-50/50"}>
                        <td className="px-3 py-2 font-mono">{f.fila}</td>
                        <td className="px-3 py-2 font-bold">{f.tipo}</td>
                        <td className="px-3 py-2 font-mono font-bold text-[#001D3D]">
                          {f.serial || f.sku || "—"}
                        </td>
                        <td className="px-3 py-2">{f.sku_o_modelo}</td>
                        <td className="px-3 py-2">{f.condicion_llegada}</td>
                        <td className="px-3 py-2">{f.estado_inicial}</td>
                        <td className="px-3 py-2">
                          {f.valida ? (
                            <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 font-bold text-[10px]">
                              OK
                            </span>
                          ) : (
                            <span className="text-red-600 font-semibold">
                              {f.errores.join(" · ")}
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
