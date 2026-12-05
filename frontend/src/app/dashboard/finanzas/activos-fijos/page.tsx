"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowRightLeft,
  Building2,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  FileText,
  Loader2,
  Pencil,
  Plus,
  Search,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import {
  ErrorApi,
  esInstrumentoLiquido,
  fechaHoyCaracas,
  formatearUsd,
  obtenerToken,
  solicitarApi,
} from "@/servicios/api";

import { usarAutoRefresco } from "@/lib/autoSync";
const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

interface ActivoItem {
  id: number;
  codigo_activo: string;
  sucursal_id: number | null;
  sucursal: string;
  ubicacion_interna: string;
  categoria: string;
  descripcion: string;
  marca: string;
  modelo: string;
  serial: string;
  cantidad: number;
  costo_unitario_usd: number;
  valor_total_usd: number;
  estado: string;
  fecha_adquisicion: string | null;
  responsable: string;
  es_apertura_inicial: boolean;
  observaciones: string;
}

interface ResumenSede {
  sucursal_id: number;
  sucursal: string;
  cantidad_registros: number;
  cantidad_unidades: number;
  valor_total_usd: number;
}

interface RespuestaActivos {
  totales: {
    cantidad_registros: number;
    cantidad_unidades: number;
    valor_total_usd: number;
  };
  resumen_por_sede: ResumenSede[];
  sucursales: { id: number; nombre: string }[];
  categorias: string[];
  estados: string[];
  items: ActivoItem[];
}

interface PreviewFila {
  fila: number;
  valida: boolean;
  errores: string[];
  sucursal_id: number | null;
  sucursal_nombre: string;
  ubicacion_interna: string;
  codigo_activo: string;
  categoria: string;
  descripcion: string;
  marca: string;
  modelo: string;
  serial: string;
  cantidad: number;
  costo_unitario_usd: number;
  valor_total_usd: number;
  estado: string;
  fecha_adquisicion: string;
  responsable: string;
  observaciones: string;
}

interface PreviewResp {
  nombre_archivo: string;
  total_filas: number;
  filas_validas: number;
  filas_con_error: number;
  puede_confirmar: boolean;
  valor_total_usd: number;
  filas: PreviewFila[];
}

interface InstrumentoSimple {
  id: number;
  nombre: string;
  moneda: string;
  es_liquido?: boolean;
}

async function descargarBinarioAuth(ruta: string, nombreArchivo: string, abrirEnPestana = false) {
  const token = obtenerToken();
  const res = await fetch(`${URL_BASE_API}${ruta}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) throw new Error("No se pudo descargar el documento.");
  const blob = await res.blob();
  const url = window.URL.createObjectURL(blob);
  if (abrirEnPestana) {
    window.open(url, "_blank", "noopener,noreferrer");
  } else {
    const a = document.createElement("a");
    a.href = url;
    a.download = nombreArchivo;
    document.body.appendChild(a);
    a.click();
    a.remove();
  }
  setTimeout(() => window.URL.revokeObjectURL(url), 60000);
}

const ETIQUETA_CAT: Record<string, string> = {
  MOBILIARIO_EQUIPO: "Mobiliario y Equipo",
  COMPUTACION_OFICINA: "Computación / Oficina",
  HERRAMIENTAS_TALLER: "Herramientas Taller",
  AIRE_REFRIGERACION: "Aire / Refrigeración",
  SEGURIDAD_CAMARAS: "Seguridad / Cámaras",
  TV_SENALIZACION: "TV y Señalización",
  VEHICULOS: "Vehículos",
  OTROS: "Otros",
};

export default function PaginaActivosFijos() {
  const [data, setData] = useState<RespuestaActivos | null>(null);
  const [instrumentos, setInstrumentos] = useState<InstrumentoSimple[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Filtros
  const [fSedeId, setFSedeId] = useState("");
  const [fCategoria, setFCategoria] = useState("");
  const [fEstado, setFEstado] = useState("");
  const [fQuery, setFQuery] = useState("");

  // Modal Registrar / Editar
  const [modalForm, setModalForm] = useState(false);
  const [editando, setEditando] = useState<ActivoItem | null>(null);
  const [formSedeId, setFormSedeId] = useState("");
  const [formUbicacion, setFormUbicacion] = useState("");
  const [formCodigo, setFormCodigo] = useState("");
  const [formCategoria, setFormCategoria] = useState("MOBILIARIO_EQUIPO");
  const [formDesc, setFormDesc] = useState("");
  const [formMarca, setFormMarca] = useState("");
  const [formModelo, setFormModelo] = useState("");
  const [formSerial, setFormSerial] = useState("");
  const [formCantidad, setFormCantidad] = useState("1");
  const [formCostoUnit, setFormCostoUnit] = useState("");
  const [formEstado, setFormEstado] = useState("OPERATIVO");
  const [formFecha, setFormFecha] = useState(fechaHoyCaracas());
  const [formResponsable, setFormResponsable] = useState("");
  const [formObs, setFormObs] = useState("");
  const [formEsApertura, setFormEsApertura] = useState(true);
  const [formFormaPago, setFormFormaPago] = useState<"CONTADO" | "CXP">("CONTADO");
  const [formInstId, setFormInstId] = useState("");
  const [formProveedor, setFormProveedor] = useState("");
  const [formRefPago, setFormRefPago] = useState("");
  const [guardando, setGuardando] = useState(false);

  // Modal Traslado
  const [trasladando, setTrasladando] = useState<ActivoItem | null>(null);
  const [traslSedeId, setTraslSedeId] = useState("");
  const [traslUbicacion, setTraslUbicacion] = useState("");
  const [traslResp, setTraslResp] = useState("");
  const [traslMotivo, setTraslMotivo] = useState("");
  const [ultimoMovId, setUltimoMovId] = useState<number | null>(null);

  // Modal Dar de Baja
  const [dandoBaja, setDandoBaja] = useState<ActivoItem | null>(null);
  const [bajaMotivo, setBajaMotivo] = useState("");

  // Modal Carga Masiva (2 pasos)
  const [modalMasivo, setModalMasivo] = useState(false);
  const [previewData, setPreviewData] = useState<PreviewResp | null>(null);
  const [procesandoMasivo, setProcesandoMasivo] = useState(false);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (fSedeId) qs.set("sucursal_id", fSedeId);
      if (fCategoria) qs.set("categoria", fCategoria);
      if (fEstado) qs.set("estado", fEstado);
      if (fQuery.trim()) qs.set("q", fQuery.trim());
      const [resp, respInst] = await Promise.all([
        solicitarApi<RespuestaActivos>(`/api/activos-fijos${qs.toString() ? `?${qs.toString()}` : ""}`),
        solicitarApi<InstrumentoSimple[]>("/api/finanzas/instrumentos").catch(() => []),
      ]);
      const instLiq = respInst.filter(esInstrumentoLiquido);
      setData(resp);
      setInstrumentos(instLiq);
      if (!formInstId && instLiq.length > 0) setFormInstId(String(instLiq[0].id));
      if (!formSedeId && resp.sucursales.length > 0) setFormSedeId(String(resp.sucursales[0].id));
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el inventario de activos fijos."
      );
    } finally {
      setCargando(false);
    }
  }, [fSedeId, fCategoria, fEstado, fQuery, formInstId, formSedeId]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar);

  const abrirNuevo = () => {
    setEditando(null);
    setFormCodigo("");
    setFormUbicacion("");
    setFormCategoria("MOBILIARIO_EQUIPO");
    setFormDesc("");
    setFormMarca("");
    setFormModelo("");
    setFormSerial("");
    setFormCantidad("1");
    setFormCostoUnit("");
    setFormEstado("OPERATIVO");
    setFormFecha(fechaHoyCaracas());
    setFormResponsable("");
    setFormObs("");
    setFormEsApertura(true);
    setFormFormaPago("CONTADO");
    setFormProveedor("");
    setFormRefPago("");
    if (data?.sucursales[0]) setFormSedeId(String(data.sucursales[0].id));
    setModalForm(true);
  };

  const abrirEditar = (af: ActivoItem) => {
    setEditando(af);
    setFormCodigo(af.codigo_activo);
    setFormSedeId(af.sucursal_id ? String(af.sucursal_id) : "");
    setFormUbicacion(af.ubicacion_interna);
    setFormCategoria(af.categoria);
    setFormDesc(af.descripcion);
    setFormMarca(af.marca);
    setFormModelo(af.modelo);
    setFormSerial(af.serial);
    setFormCantidad(String(af.cantidad));
    setFormCostoUnit(String(af.costo_unitario_usd));
    setFormEstado(af.estado);
    setFormFecha(af.fecha_adquisicion || fechaHoyCaracas());
    setFormResponsable(af.responsable);
    setFormObs(af.observaciones);
    setModalForm(true);
  };

  const guardarActivo = async (e: React.FormEvent) => {
    e.preventDefault();
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      if (editando) {
        await solicitarApi(`/api/activos-fijos/${editando.id}`, {
          method: "PATCH",
          body: JSON.stringify({
            sucursal_id: formSedeId ? Number(formSedeId) : undefined,
            ubicacion_interna: formUbicacion.trim(),
            categoria: formCategoria,
            descripcion: formDesc.trim(),
            marca: formMarca.trim(),
            modelo: formModelo.trim(),
            serial: formSerial.trim(),
            cantidad: Math.max(1, parseInt(formCantidad || "1", 10) || 1),
            costo_unitario_usd: parseFloat(formCostoUnit || "0") || 0,
            estado: formEstado,
            fecha_adquisicion: formFecha || undefined,
            responsable: formResponsable.trim(),
            observaciones: formObs.trim(),
          }),
        });
        setExito(`Activo ${editando.codigo_activo} actualizado correctamente.`);
      } else {
        const res = await solicitarApi<ActivoItem>("/api/activos-fijos", {
          method: "POST",
          body: JSON.stringify({
            codigo_activo: formCodigo.trim(),
            sucursal_id: Number(formSedeId),
            ubicacion_interna: formUbicacion.trim(),
            categoria: formCategoria,
            descripcion: formDesc.trim(),
            marca: formMarca.trim(),
            modelo: formModelo.trim(),
            serial: formSerial.trim(),
            cantidad: Math.max(1, parseInt(formCantidad || "1", 10) || 1),
            costo_unitario_usd: parseFloat(formCostoUnit || "0") || 0,
            estado: formEstado,
            fecha_adquisicion: formFecha || undefined,
            responsable: formResponsable.trim(),
            es_apertura_inicial: formEsApertura,
            forma_pago: formFormaPago,
            instrumento_pago_id:
              !formEsApertura && formFormaPago === "CONTADO" && formInstId
                ? Number(formInstId)
                : null,
            proveedor_nombre: formProveedor.trim(),
            referencia_pago: formRefPago.trim(),
            observaciones: formObs.trim(),
          }),
        });
        setExito(`Activo ${res.codigo_activo} registrado (${formatearUsd(res.valor_total_usd)}).`);
      }
      setModalForm(false);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo guardar el activo.");
    } finally {
      setGuardando(false);
    }
  };

  const confirmarTraslado = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!trasladando) return;
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{ mensaje: string; movimiento_id: number }>(
        `/api/activos-fijos/${trasladando.id}/trasladar`,
        {
          method: "POST",
          body: JSON.stringify({
            sucursal_destino_id: Number(traslSedeId),
            ubicacion_interna: traslUbicacion.trim() || undefined,
            responsable: traslResp.trim() || undefined,
            motivo: traslMotivo.trim(),
          }),
        }
      );
      setUltimoMovId(res.movimiento_id);
      setExito(res.mensaje);
      setTrasladando(null);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo trasladar el activo.");
    } finally {
      setGuardando(false);
    }
  };

  const confirmarBaja = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!dandoBaja) return;
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/activos-fijos/${dandoBaja.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          estado: "DESINCORPORADO",
          motivo_cambio: bajaMotivo.trim(),
        }),
      });
      setExito(`Activo ${dandoBaja.codigo_activo} desincorporado y contabilizado.`);
      setDandoBaja(null);
      setBajaMotivo("");
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo desincorporar el activo.");
    } finally {
      setGuardando(false);
    }
  };

  const manejarSubirPreview = async (archivo: File) => {
    setProcesandoMasivo(true);
    setError(null);
    setPreviewData(null);
    try {
      const fd = new FormData();
      fd.append("archivo", archivo);
      const token = obtenerToken();
      const res = await fetch(`${URL_BASE_API}/api/activos-fijos/importar/preview`, {
        method: "POST",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        body: fd,
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.detail || "No se pudo validar el archivo Excel.");
      setPreviewData(json as PreviewResp);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error procesando archivo Excel.");
    } finally {
      setProcesandoMasivo(false);
    }
  };

  const confirmarCargaMasiva = async () => {
    if (!previewData || !previewData.puede_confirmar) return;
    setProcesandoMasivo(true);
    setError(null);
    setExito(null);
    try {
      const resp = await solicitarApi<{ mensaje: string }>("/api/activos-fijos/importar/confirmar", {
        method: "POST",
        body: JSON.stringify({
          filas: previewData.filas
            .filter((f) => f.valida && f.sucursal_id)
            .map((f) => ({
              sucursal_id: f.sucursal_id,
              ubicacion_interna: f.ubicacion_interna,
              codigo_activo: f.codigo_activo,
              categoria: f.categoria,
              descripcion: f.descripcion,
              marca: f.marca,
              modelo: f.modelo,
              serial: f.serial,
              cantidad: f.cantidad,
              costo_unitario_usd: f.costo_unitario_usd,
              estado: f.estado,
              fecha_adquisicion: f.fecha_adquisicion,
              responsable: f.responsable,
              observaciones: f.observaciones,
            })),
        }),
      });
      setExito(resp.mensaje);
      setModalMasivo(false);
      setPreviewData(null);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo confirmar la carga masiva.");
    } finally {
      setProcesandoMasivo(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Cabecera */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-black text-[#000814] flex items-center gap-2">
            <Building2 className="h-6 w-6 text-[#003566]" />
            Inventario de Activos Fijos por Tienda y Almacén
          </h1>
          <p className="text-sm text-slate-500">
            Control patrimonial (cuenta 1.2.01), traslados entre sedes con comprobante PDF, carga masiva Excel y actas oficiales.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={abrirNuevo}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] px-4 py-2 text-xs font-bold text-white cursor-pointer"
          >
            <Plus className="h-4 w-4" />
            Registrar Activo
          </button>
          <button
            type="button"
            onClick={() =>
              void descargarBinarioAuth(
                "/api/activos-fijos/plantilla-excel",
                "Plantilla_Activos_Fijos.xlsx"
              )
            }
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white hover:border-[#003566] px-3.5 py-2 text-xs font-bold text-slate-700 cursor-pointer"
          >
            <Download className="h-4 w-4 text-[#003566]" />
            Plantilla Excel (.xlsx)
          </button>
          <button
            type="button"
            onClick={() => {
              setPreviewData(null);
              setModalMasivo(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#EDF3FA] border border-[#003566]/30 px-3.5 py-2 text-xs font-bold text-[#003566] cursor-pointer"
          >
            <Upload className="h-4 w-4" />
            Carga Masiva Excel
          </button>
          <button
            type="button"
            onClick={() =>
              void descargarBinarioAuth(
                `/api/activos-fijos/acta-pdf${fSedeId ? `?sucursal_id=${fSedeId}` : ""}`,
                "Acta_Activos_Fijos_Alfa.pdf",
                true
              )
            }
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white hover:border-[#003566] px-3.5 py-2 text-xs font-bold text-[#001D3D] cursor-pointer"
          >
            <FileText className="h-4 w-4 text-[#003566]" />
            Acta por Sede (PDF)
          </button>
          <button
            type="button"
            onClick={() =>
              void descargarBinarioAuth(
                `/api/activos-fijos/reporte-excel${fSedeId ? `?sucursal_id=${fSedeId}` : ""}`,
                "Reporte_Activos_Fijos_Alfa.xlsx"
              )
            }
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white hover:border-emerald-600 px-3.5 py-2 text-xs font-bold text-emerald-700 cursor-pointer"
          >
            <FileSpreadsheet className="h-4 w-4" />
            Exportar Excel
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-semibold text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-700">
          <span className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            {exito}
          </span>
          {ultimoMovId && (
            <button
              type="button"
              onClick={() =>
                void descargarBinarioAuth(
                  `/api/activos-fijos/movimientos/${ultimoMovId}/pdf`,
                  `traslado_activo_${ultimoMovId}.pdf`,
                  true
                )
              }
              className="rounded-lg bg-emerald-700 px-3 py-1 text-[11px] font-bold text-white cursor-pointer"
            >
              Imprimir Comprobante de Traslado (PDF)
            </button>
          )}
        </div>
      )}

      {/* KPIs Globales + Tarjetas dinámicas por Tienda / Almacén */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="rounded-2xl bg-gradient-to-br from-[#001D3D] to-[#003566] p-5 text-white">
          <p className="text-[11px] font-bold uppercase tracking-wider text-sky-200">
            Valor Total Activos Fijos (1.2.01)
          </p>
          <p className="mt-2 text-2xl font-black cifra-tabular">
            {formatearUsd(data?.totales.valor_total_usd ?? 0)}
          </p>
          <p className="mt-1 text-[11px] text-sky-200">
            {data?.totales.cantidad_registros ?? 0} registros · {data?.totales.cantidad_unidades ?? 0} unidades activas
          </p>
        </div>

        {(data?.resumen_por_sede ?? []).map((s) => (
          <button
            key={s.sucursal_id}
            type="button"
            onClick={() =>
              setFSedeId((prev) => (prev === String(s.sucursal_id) ? "" : String(s.sucursal_id)))
            }
            className={`text-left rounded-2xl border p-4 transition cursor-pointer ${
              fSedeId === String(s.sucursal_id)
                ? "border-[#003566] bg-[#EDF3FA]"
                : "border-slate-200 bg-white hover:border-[#003566]/50"
            }`}
          >
            <p className="text-[11px] font-bold uppercase text-slate-500 truncate">
              {s.sucursal}
            </p>
            <p className="mt-1.5 text-xl font-black text-[#001D3D] cifra-tabular">
              {formatearUsd(s.valor_total_usd)}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              {s.cantidad_registros} reg. · {s.cantidad_unidades} und.
            </p>
          </button>
        ))}
      </div>

      {/* Filtros */}
      <div className="rounded-2xl border border-slate-200 bg-white p-4 grid grid-cols-1 sm:grid-cols-4 gap-3">
        <div className="relative">
          <Search className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={fQuery}
            onChange={(e) => setFQuery(e.target.value)}
            placeholder="Buscar código, descripción, serial..."
            className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-xs"
          />
        </div>
        <select
          value={fSedeId}
          onChange={(e) => setFSedeId(e.target.value)}
          className="rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold bg-white"
        >
          <option value="">Todas las sedes / almacenes</option>
          {(data?.sucursales ?? []).map((s) => (
            <option key={s.id} value={String(s.id)}>
              {s.nombre}
            </option>
          ))}
        </select>
        <select
          value={fCategoria}
          onChange={(e) => setFCategoria(e.target.value)}
          className="rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold bg-white"
        >
          <option value="">Todas las categorías</option>
          {(data?.categorias ?? []).map((c) => (
            <option key={c} value={c}>
              {ETIQUETA_CAT[c] || c}
            </option>
          ))}
        </select>
        <select
          value={fEstado}
          onChange={(e) => setFEstado(e.target.value)}
          className="rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold bg-white"
        >
          <option value="">Todos los estados</option>
          {(data?.estados ?? []).map((st) => (
            <option key={st} value={st}>
              {st}
            </option>
          ))}
        </select>
      </div>

      {/* Tabla */}
      <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
        {cargando ? (
          <div className="p-10 text-center text-xs text-slate-500 flex items-center justify-center gap-2">
            <Loader2 className="h-4 w-4 animate-spin text-[#003566]" /> Cargando activos fijos...
          </div>
        ) : !data || data.items.length === 0 ? (
          <p className="p-10 text-center text-xs text-slate-500">
            No hay activos fijos registrados con los filtros seleccionados.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 text-slate-500 uppercase border-b border-slate-200">
                <tr>
                  <th className="px-4 py-3">Código</th>
                  <th className="px-4 py-3">Sede / Ubicación</th>
                  <th className="px-4 py-3">Descripción / Categoría</th>
                  <th className="px-4 py-3 text-center">Cant.</th>
                  <th className="px-4 py-3 text-right">Valor Total</th>
                  <th className="px-4 py-3">Estado</th>
                  <th className="px-4 py-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.items.map((af) => (
                  <tr key={af.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3 font-mono font-bold text-[#003566]">
                      {af.codigo_activo}
                    </td>
                    <td className="px-4 py-3">
                      <p className="font-bold text-[#001D3D]">{af.sucursal}</p>
                      <p className="text-[11px] text-slate-500">
                        {af.ubicacion_interna || "—"} {af.responsable ? `· ${af.responsable}` : ""}
                      </p>
                    </td>
                    <td className="px-4 py-3">
                      <p className="font-semibold text-slate-800">{af.descripcion}</p>
                      <p className="text-[11px] text-slate-500">
                        {ETIQUETA_CAT[af.categoria] || af.categoria}
                        {af.marca ? ` · ${af.marca}` : ""}
                        {af.serial ? ` · S/N: ${af.serial}` : ""}
                      </p>
                    </td>
                    <td className="px-4 py-3 text-center font-bold">{af.cantidad}</td>
                    <td className="px-4 py-3 text-right font-black text-[#001D3D] cifra-tabular">
                      {formatearUsd(af.valor_total_usd)}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                          af.estado === "OPERATIVO"
                            ? "bg-emerald-100 text-emerald-800"
                            : af.estado === "DESINCORPORADO"
                            ? "bg-slate-200 text-slate-600"
                            : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {af.estado}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right space-x-1">
                      <button
                        type="button"
                        onClick={() => abrirEditar(af)}
                        title="Editar"
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-[11px] font-bold text-slate-700 hover:border-[#003566] cursor-pointer"
                      >
                        <Pencil className="h-3 w-3" /> Editar
                      </button>
                      {af.estado !== "DESINCORPORADO" && (
                        <>
                          <button
                            type="button"
                            onClick={() => {
                              setTrasladando(af);
                              const otra = (data.sucursales || []).find((s) => s.id !== af.sucursal_id);
                              setTraslSedeId(otra ? String(otra.id) : "");
                              setTraslUbicacion(af.ubicacion_interna);
                              setTraslResp(af.responsable);
                              setTraslMotivo("");
                            }}
                            title="Trasladar de sede"
                            className="inline-flex items-center gap-1 rounded-lg bg-[#EDF3FA] px-2 py-1 text-[11px] font-bold text-[#003566] cursor-pointer"
                          >
                            <ArrowRightLeft className="h-3 w-3" /> Trasladar
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setDandoBaja(af);
                              setBajaMotivo("");
                            }}
                            title="Dar de baja"
                            className="inline-flex items-center gap-1 rounded-lg bg-red-50 px-2 py-1 text-[11px] font-bold text-red-700 cursor-pointer"
                          >
                            <Trash2 className="h-3 w-3" /> Baja
                          </button>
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

      {/* MODAL REGISTRAR / EDITAR */}
      {modalForm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-xs p-4 overflow-y-auto">
          <form
            onSubmit={guardarActivo}
            className="w-full max-w-2xl rounded-2xl bg-white border border-slate-200 shadow-2xl overflow-hidden my-auto"
          >
            <div className="px-5 py-3.5 bg-[#001D3D] text-white flex items-center justify-between">
              <h3 className="text-sm font-black">
                {editando ? `Editar Activo ${editando.codigo_activo}` : "Registrar Activo Fijo"}
              </h3>
              <button type="button" onClick={() => setModalForm(false)} className="cursor-pointer">
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="p-5 space-y-3 text-xs max-h-[75vh] overflow-y-auto">
              {!editando && (
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => setFormEsApertura(true)}
                    className={`rounded-xl border px-3 py-2 font-bold cursor-pointer ${
                      formEsApertura ? "bg-[#003566] text-white border-[#003566]" : "bg-slate-50 text-slate-700 border-slate-200"
                    }`}
                  >
                    Existente / Apertura Inicial (1.2.01 vs 3.1.01)
                  </button>
                  <button
                    type="button"
                    onClick={() => setFormEsApertura(false)}
                    className={`rounded-xl border px-3 py-2 font-bold cursor-pointer ${
                      !formEsApertura ? "bg-[#003566] text-white border-[#003566]" : "bg-slate-50 text-slate-700 border-slate-200"
                    }`}
                  >
                    Compra Nueva (Caja/Banco o CxP)
                  </button>
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block font-bold text-slate-600 mb-1">Sede / Almacén *</label>
                  <select
                    required
                    value={formSedeId}
                    onChange={(e) => setFormSedeId(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 bg-white"
                  >
                    {(data?.sucursales ?? []).map((s) => (
                      <option key={s.id} value={String(s.id)}>{s.nombre}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block font-bold text-slate-600 mb-1">Ubicación Interna</label>
                  <input
                    type="text"
                    value={formUbicacion}
                    onChange={(e) => setFormUbicacion(e.target.value)}
                    placeholder="Caja, Vitrina, Taller..."
                    className="w-full rounded-xl border border-slate-300 px-3 py-2"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-600 mb-1">Código (opcional)</label>
                  <input
                    type="text"
                    disabled={!!editando}
                    value={formCodigo}
                    onChange={(e) => setFormCodigo(e.target.value)}
                    placeholder="Auto: AF-0001"
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 disabled:bg-slate-100"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block font-bold text-slate-600 mb-1">Categoría *</label>
                  <select
                    value={formCategoria}
                    onChange={(e) => setFormCategoria(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 bg-white"
                  >
                    {(data?.categorias ?? []).map((c) => (
                      <option key={c} value={c}>{ETIQUETA_CAT[c] || c}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block font-bold text-slate-600 mb-1">Descripción *</label>
                  <input
                    type="text"
                    required
                    value={formDesc}
                    onChange={(e) => setFormDesc(e.target.value)}
                    placeholder="Ej. Aire acondicionado Split 18000 BTU"
                    className="w-full rounded-xl border border-slate-300 px-3 py-2"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <input type="text" value={formMarca} onChange={(e) => setFormMarca(e.target.value)} placeholder="Marca" className="rounded-xl border border-slate-300 px-3 py-2" />
                <input type="text" value={formModelo} onChange={(e) => setFormModelo(e.target.value)} placeholder="Modelo" className="rounded-xl border border-slate-300 px-3 py-2" />
                <input type="text" value={formSerial} onChange={(e) => setFormSerial(e.target.value)} placeholder="Serial (opcional)" className="rounded-xl border border-slate-300 px-3 py-2" />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
                <div>
                  <label className="block font-bold text-slate-600 mb-1">Cantidad *</label>
                  <input type="number" min="1" required value={formCantidad} onChange={(e) => setFormCantidad(e.target.value)} className="w-full rounded-xl border border-slate-300 px-3 py-2 font-bold" />
                </div>
                <div>
                  <label className="block font-bold text-slate-600 mb-1">Costo Unit. USD *</label>
                  <input type="number" step="0.01" min="0" required value={formCostoUnit} onChange={(e) => setFormCostoUnit(e.target.value)} className="w-full rounded-xl border border-slate-300 px-3 py-2 font-bold" />
                </div>
                <div>
                  <label className="block font-bold text-slate-600 mb-1">Estado</label>
                  <select value={formEstado} onChange={(e) => setFormEstado(e.target.value)} className="w-full rounded-xl border border-slate-300 px-3 py-2 bg-white">
                    {(data?.estados ?? []).filter((e) => e !== "DESINCORPORADO").map((st) => (
                      <option key={st} value={st}>{st}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block font-bold text-slate-600 mb-1">Fecha Adquisición</label>
                  <input type="date" value={formFecha} onChange={(e) => setFormFecha(e.target.value)} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
                </div>
              </div>

              {!editando && !formEsApertura && (
                <div className="rounded-xl border border-sky-200 bg-sky-50/60 p-3 grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <select value={formFormaPago} onChange={(e) => setFormFormaPago(e.target.value as "CONTADO" | "CXP")} className="rounded-lg border border-slate-300 px-2.5 py-1.5 bg-white font-bold">
                    <option value="CONTADO">Contado (Caja / Banco)</option>
                    <option value="CXP">Crédito (CxP Proveedores)</option>
                  </select>
                  {formFormaPago === "CONTADO" ? (
                    <select value={formInstId} onChange={(e) => setFormInstId(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 bg-white">
                      {instrumentos.map((i) => (
                        <option key={i.id} value={String(i.id)}>{i.nombre} ({i.moneda})</option>
                      ))}
                    </select>
                  ) : (
                    <input type="text" value={formProveedor} onChange={(e) => setFormProveedor(e.target.value)} placeholder="Proveedor" className="rounded-lg border border-slate-300 px-2.5 py-1.5 bg-white" />
                  )}
                  <input type="text" value={formRefPago} onChange={(e) => setFormRefPago(e.target.value)} placeholder="Referencia pago / factura" className="rounded-lg border border-slate-300 px-2.5 py-1.5 bg-white" />
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <input type="text" value={formResponsable} onChange={(e) => setFormResponsable(e.target.value)} placeholder="Responsable / Área asignada" className="rounded-xl border border-slate-300 px-3 py-2" />
                <input type="text" value={formObs} onChange={(e) => setFormObs(e.target.value)} placeholder="Observaciones" className="rounded-xl border border-slate-300 px-3 py-2" />
              </div>
            </div>
            <div className="px-5 py-3.5 bg-slate-50 border-t border-slate-200 flex justify-end gap-2">
              <button type="button" onClick={() => setModalForm(false)} className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-bold text-slate-700 cursor-pointer">
                Cancelar
              </button>
              <button type="submit" disabled={guardando} className="inline-flex items-center gap-1.5 rounded-xl bg-[#003566] px-5 py-2 text-xs font-bold text-white cursor-pointer">
                {guardando && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Guardar Activo
              </button>
            </div>
          </form>
        </div>
      )}

      {/* MODAL TRASLADO */}
      {trasladando && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-xs p-4">
          <form onSubmit={confirmarTraslado} className="w-full max-w-md rounded-2xl bg-white border border-slate-200 shadow-2xl overflow-hidden">
            <div className="px-5 py-3.5 bg-[#001D3D] text-white flex items-center justify-between">
              <h3 className="text-sm font-black">Trasladar {trasladando.codigo_activo}</h3>
              <button type="button" onClick={() => setTrasladando(null)} className="cursor-pointer"><X className="h-4 w-4" /></button>
            </div>
            <div className="p-5 space-y-3 text-xs">
              <p className="text-slate-600">Origen actual: <strong>{trasladando.sucursal}</strong></p>
              <select required value={traslSedeId} onChange={(e) => setTraslSedeId(e.target.value)} className="w-full rounded-xl border border-slate-300 px-3 py-2 bg-white font-bold">
                <option value="">Selecciona sede destino...</option>
                {(data?.sucursales ?? []).filter((s) => s.id !== trasladando.sucursal_id).map((s) => (
                  <option key={s.id} value={String(s.id)}>{s.nombre}</option>
                ))}
              </select>
              <input type="text" value={traslUbicacion} onChange={(e) => setTraslUbicacion(e.target.value)} placeholder="Nueva ubicación interna" className="w-full rounded-xl border border-slate-300 px-3 py-2" />
              <input type="text" value={traslResp} onChange={(e) => setTraslResp(e.target.value)} placeholder="Nuevo responsable" className="w-full rounded-xl border border-slate-300 px-3 py-2" />
              <textarea required rows={2} value={traslMotivo} onChange={(e) => setTraslMotivo(e.target.value)} placeholder="Motivo del traslado *" className="w-full rounded-xl border border-slate-300 px-3 py-2" />
            </div>
            <div className="px-5 py-3 bg-slate-50 border-t border-slate-200 flex justify-end gap-2">
              <button type="button" onClick={() => setTrasladando(null)} className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-bold cursor-pointer">Cancelar</button>
              <button type="submit" disabled={guardando} className="rounded-xl bg-[#003566] px-4 py-2 text-xs font-bold text-white cursor-pointer">Confirmar Traslado</button>
            </div>
          </form>
        </div>
      )}

      {/* MODAL DAR DE BAJA */}
      {dandoBaja && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-xs p-4">
          <form onSubmit={confirmarBaja} className="w-full max-w-md rounded-2xl bg-white border border-slate-200 shadow-2xl overflow-hidden">
            <div className="px-5 py-3.5 bg-red-700 text-white flex items-center justify-between">
              <h3 className="text-sm font-black">Desincorporar {dandoBaja.codigo_activo}</h3>
              <button type="button" onClick={() => setDandoBaja(null)} className="cursor-pointer"><X className="h-4 w-4" /></button>
            </div>
            <div className="p-5 space-y-3 text-xs">
              <p className="text-slate-700">
                Se dará de baja <strong>{dandoBaja.descripcion}</strong> ({formatearUsd(dandoBaja.valor_total_usd)}) y se generará el asiento de baja contable.
              </p>
              <textarea required rows={3} value={bajaMotivo} onChange={(e) => setBajaMotivo(e.target.value)} placeholder="Motivo obligatorio de desincorporación *" className="w-full rounded-xl border border-slate-300 px-3 py-2" />
            </div>
            <div className="px-5 py-3 bg-slate-50 border-t border-slate-200 flex justify-end gap-2">
              <button type="button" onClick={() => setDandoBaja(null)} className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-bold cursor-pointer">Cancelar</button>
              <button type="submit" disabled={guardando} className="rounded-xl bg-red-600 px-4 py-2 text-xs font-bold text-white cursor-pointer">Confirmar Baja</button>
            </div>
          </form>
        </div>
      )}

      {/* MODAL CARGA MASIVA 2 PASOS */}
      {modalMasivo && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-xs p-4">
          <div className="w-full max-w-3xl rounded-2xl bg-white border border-slate-200 shadow-2xl overflow-hidden">
            <div className="px-5 py-3.5 bg-[#001D3D] text-white flex items-center justify-between">
              <h3 className="text-sm font-black">Carga Masiva de Activos Fijos (2 Pasos)</h3>
              <button type="button" onClick={() => setModalMasivo(false)} className="cursor-pointer"><X className="h-4 w-4" /></button>
            </div>
            <div className="p-5 space-y-4 text-xs max-h-[75vh] overflow-y-auto">
              <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-4 text-center space-y-2">
                <input
                  type="file"
                  accept=".xlsx"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) void manejarSubirPreview(f);
                  }}
                  className="text-xs"
                />
                <p className="text-[11px] text-slate-500">
                  Sube tu archivo <code>Plantilla_Activos_Fijos.xlsx</code> para validar fila por fila antes de guardar.
                </p>
              </div>

              {procesandoMasivo && (
                <div className="py-6 text-center flex items-center justify-center gap-2 text-slate-600">
                  <Loader2 className="h-4 w-4 animate-spin text-[#003566]" /> Procesando archivo...
                </div>
              )}

              {previewData && (
                <div className="space-y-3">
                  <div className="flex flex-wrap gap-3 text-xs font-bold">
                    <span className="px-2.5 py-1 rounded-lg bg-slate-100">Total filas: {previewData.total_filas}</span>
                    <span className="px-2.5 py-1 rounded-lg bg-emerald-100 text-emerald-800">Válidas: {previewData.filas_validas}</span>
                    <span className="px-2.5 py-1 rounded-lg bg-red-100 text-red-700">Con error: {previewData.filas_con_error}</span>
                    <span className="px-2.5 py-1 rounded-lg bg-[#EDF3FA] text-[#003566]">Valor total: {formatearUsd(previewData.valor_total_usd)}</span>
                  </div>

                  <div className="max-h-64 overflow-y-auto rounded-xl border border-slate-200">
                    <table className="w-full text-[11px] text-left">
                      <thead className="bg-slate-50 text-slate-500 uppercase">
                        <tr>
                          <th className="px-3 py-2">Fila</th>
                          <th className="px-3 py-2">Sede</th>
                          <th className="px-3 py-2">Descripción</th>
                          <th className="px-3 py-2 text-right">Valor USD</th>
                          <th className="px-3 py-2">Validación</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {previewData.filas.map((f) => (
                          <tr key={f.fila} className={f.valida ? "" : "bg-red-50/70"}>
                            <td className="px-3 py-2 font-mono">{f.fila}</td>
                            <td className="px-3 py-2">{f.sucursal_nombre}</td>
                            <td className="px-3 py-2">{f.descripcion}</td>
                            <td className="px-3 py-2 text-right font-bold">{formatearUsd(f.valor_total_usd)}</td>
                            <td className="px-3 py-2">
                              {f.valida ? (
                                <span className="text-emerald-700 font-bold">OK</span>
                              ) : (
                                <span className="text-red-700 font-bold">{f.errores.join(" · ")}</span>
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
            <div className="px-5 py-3 bg-slate-50 border-t border-slate-200 flex justify-end gap-2">
              <button type="button" onClick={() => setModalMasivo(false)} className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-bold cursor-pointer">Cerrar</button>
              <button
                type="button"
                disabled={!previewData?.puede_confirmar || procesandoMasivo}
                onClick={() => void confirmarCargaMasiva()}
                className="rounded-xl bg-[#003566] disabled:opacity-50 px-5 py-2 text-xs font-bold text-white cursor-pointer"
              >
                Confirmar Importación
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
