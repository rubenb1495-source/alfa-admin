import { formatearBs, formatearUsd } from "@/servicios/api";
import type {
  CierreDiarioSnapshot,
  ComisionPorPersonaReporte,
  DetalleVentaComision,
  LiquidacionComisionResumen,
  PagoBandeja,
  VentaResumen,
} from "@/tipos/finanzas";
import type { TrasladoResumen } from "@/tipos/logistica";
import type {
  CotizacionResumen,
  DevolucionGarantiaResumen,
  ListaPreciosRespuesta,
} from "@/tipos/operaciones";

/**
 * Copia texto al portapapeles con fallback seguro para navegadores sin Clipboard API.
 */
export async function copiarTextoPortapapeles(texto: string): Promise<boolean> {
  try {
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(texto);
      return true;
    }
  } catch {
    // Fallback manual abajo
  }
  try {
    const textarea = document.createElement("textarea");
    textarea.value = texto;
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.select();
    document.execCommand("copy");
    document.body.removeChild(textarea);
    return true;
  } catch {
    return false;
  }
}

function formatearFechaHora(fecha: string, creadoEn?: string | null): string {
  if (!creadoEn) return fecha;
  try {
    const d = new Date(creadoEn);
    if (Number.isNaN(d.getTime())) return fecha;
    const hora = d.toLocaleTimeString("es-VE", {
      hour: "2-digit",
      minute: "2-digit",
      hour12: true,
    });
    return `${fecha} · ${hora}`;
  } catch {
    return fecha;
  }
}

/**
 * 1. Mensaje completo de Ventas y Servicios Técnicos (sin costos internos).
 */
export function formatearWhatsAppVenta(venta: VentaResumen): string {
  const esJuridico =
    (venta.cliente_tipo_persona || "NATURAL").toUpperCase() === "JURIDICO";
  const etiquetaDoc = esJuridico ? "RIF" : "Cédula de Identidad";
  const docTxt = venta.cliente_rif
    ? ` · ${etiquetaDoc}: ${venta.cliente_rif}`
    : "";

  const origenTxt =
    (venta.origen_venta || "PASILLO").toUpperCase() === "LEAD"
      ? "Lead (Redes / WhatsApp)"
      : "Pasillo (Tienda)";

  const lineas: string[] = [
    `🧾 *ALFA DIGITAL STORE · Nota ${venta.numero_venta}*`,
    `📅 Fecha: ${formatearFechaHora(venta.fecha, venta.creado_en)}`,
    `🏪 Sucursal: ${venta.sucursal || "Local T38"} · Entrega: ${venta.tipo_entrega} · Canal: ${venta.canal_visita}`,
    `🏷️ Origen de venta: *${origenTxt}*`,
    `👤 Cliente: ${venta.cliente}${docTxt}${venta.cliente_telefono ? ` · Tel: ${venta.cliente_telefono}` : ""}`,
    ...(venta.cliente_direccion && venta.cliente_direccion.trim()
      ? [`📍 Dirección: ${venta.cliente_direccion.trim()}`]
      : []),
    `🤝 Asesor: ${venta.asesor || "Tienda"}${venta.tecnico ? ` · 🔧 Técnico: ${venta.tecnico}` : ""}`,
    `📌 Estado: *${venta.estado === "CON_SALDO" ? "CUENTA POR COBRAR" : venta.estado}*`,
    "",
    "📦 *Detalle:*",
  ];

  for (const d of venta.detalles) {
    const esObsequio =
      Number(d.precio_promo_usd) === 0 && Number(d.precio_regular_usd) === 0;
    const serialTxt = d.serial ? ` [Serial: ${d.serial}]` : "";
    const precioTxt = esObsequio
      ? "*OBSEQUIO ($0.00)*"
      : `${formatearUsd(d.precio_promo_usd)} Promo / ${formatearUsd(d.precio_regular_usd)} Reg.`;
    lineas.push(`• ${d.cantidad}x ${d.descripcion}${serialTxt} — ${precioTxt}`);
    if (d.descripcion_servicio && d.descripcion_servicio.trim()) {
      lineas.push(`  ↳ _Trabajo:_ ${d.descripcion_servicio.trim()}`);
    }
  }

  lineas.push(
    "",
    `💵 *Total Promo:* ${formatearUsd(venta.total_promo_usd)} | *Total Regular:* ${formatearUsd(venta.total_regular_usd)}`
  );

  if (venta.tasa_bcv_snapshot > 0) {
    lineas.push(
      `💱 Tasa BCV: ${formatearBs(venta.tasa_bcv_snapshot)} · Recargo: ${venta.recargo_porcentaje_snapshot}%`
    );
  }

  const pagosActivos = (venta.pagos || []).filter((p) => !p.anulado);
  if (pagosActivos.length > 0) {
    lineas.push("", "💳 *Desglose de pagos:*");
    let totalCashea = 0;
    for (const p of pagosActivos) {
      const montoTxt =
        p.moneda === "BS"
          ? `${formatearBs(p.monto_moneda_origen)} (≈ ${formatearUsd(p.usd_nominal)})`
          : `${formatearUsd(p.monto_moneda_origen)} ${p.moneda}`;
      const refTxt = p.referencia ? ` · Ref: ${p.referencia}` : "";
      lineas.push(`• ${p.instrumento || "Pago"}: ${montoTxt}${refTxt}`);
      if ((p.instrumento || "").toLowerCase().includes("cashea")) {
        totalCashea += Number(p.usd_nominal || 0);
      }
    }
    if (totalCashea > 0) {
      const casheaBs =
        venta.tasa_bcv_snapshot > 0
          ? ` (≈ ${formatearBs(totalCashea * venta.tasa_bcv_snapshot)} BCV)`
          : "";
      lineas.push(
        `🟣 *Financiado Cashea:* ${formatearUsd(totalCashea)}${casheaBs}`
      );
    }
  }

  if (venta.vuelto_caja_chica_usd && venta.vuelto_caja_chica_usd > 0) {
    lineas.push(`🔄 Vuelto entregado: ${formatearUsd(venta.vuelto_caja_chica_usd)}`);
  }

  if (venta.estado === "CON_SALDO") {
    const cubierto = pagosActivos.reduce(
      (acc, p) => acc + Number(p.cubre_promo_usd || 0),
      0
    );
    const saldo = Math.max(0, Number(venta.total_promo_usd) - cubierto);
    if (saldo > 0) {
      lineas.push(`⚠️ *Cuenta por Cobrar:* ${formatearUsd(saldo)}`);
    }
  }

  if (venta.datos_entrega && Object.keys(venta.datos_entrega).length > 0) {
    const de = venta.datos_entrega;
    const esEnvio = venta.tipo_entrega.toLowerCase().includes("env");
    lineas.push(
      "",
      esEnvio
        ? "📦 *Datos de Envío Nacional:*"
        : "🚚 *Datos de Delivery:*"
    );
    if (esEnvio) {
      if (de.destinatario) lineas.push(`• Destinatario: ${de.destinatario}`);
      if (de.cedula) lineas.push(`• Cédula de Identidad: ${de.cedula}`);
      if (de.telefono) lineas.push(`• Teléfono: ${de.telefono}`);
      if (de.empresa_envio) lineas.push(`• Empresa: ${de.empresa_envio}`);
      if (de.estado_ciudad) lineas.push(`• Estado / Ciudad: ${de.estado_ciudad}`);
      if (de.agencia_oficina) lineas.push(`• Agencia / Oficina: ${de.agencia_oficina}`);
      if (de.direccion_oficina) lineas.push(`• Dirección oficina: ${de.direccion_oficina}`);
      if (de.modalidad) lineas.push(`• Modalidad: ${de.modalidad}`);
    } else {
      if (de.nombre_recibe) lineas.push(`• Recibe: ${de.nombre_recibe}`);
      if (de.telefono) lineas.push(`• Teléfono: ${de.telefono}`);
      if (de.zona_municipio) lineas.push(`• Zona / Municipio: ${de.zona_municipio}`);
      if (de.direccion) lineas.push(`• Dirección: ${de.direccion}`);
      if (de.punto_referencia) lineas.push(`• Referencia: ${de.punto_referencia}`);
      if (de.horario_instrucciones) lineas.push(`• Horario / Instrucciones: ${de.horario_instrucciones}`);
    }
  }

  if (venta.nota && venta.nota.trim()) {
    lineas.push("", `📝 *Nota:* ${venta.nota.trim()}`);
  }

  return lineas.join("\n");
}

export interface DatosWhatsAppPago {
  tipo_movimiento?: string;
  tipo_documento?: string;
  fecha: string;
  instrumento?: string | null;
  monto_moneda_origen: number;
  moneda: string;
  usd_nominal?: number;
  tasa_bcv?: number | null;
  tasa_usdt?: number | null;
  referencia?: string;
  cliente_o_venta?: string | null;
  estado_verificacion?: string;
  usuario?: string | null;
  nota?: string;
}

/**
 * 2. Mensaje completo de Movimientos de Banco / Pagos / Abonos / Liquidaciones.
 */
export function formatearWhatsAppPago(
  pago: PagoBandeja | DatosWhatsAppPago,
  extras?: {
    tasa_bcv?: number | null;
    tasa_usdt?: number | null;
    usuario?: string | null;
    tipo_movimiento?: string;
  }
): string {
  const esBandeja = "venta_id" in pago;
  const tipoMov =
    extras?.tipo_movimiento ||
    (!esBandeja && pago.tipo_movimiento) ||
    "INGRESO";
  const tipoDoc = pago.tipo_documento || "PAGO";
  const montoTxt =
    pago.moneda === "BS"
      ? formatearBs(pago.monto_moneda_origen)
      : `${formatearUsd(pago.monto_moneda_origen)} ${pago.moneda}`;
  const usdEq =
    pago.usd_nominal !== undefined ? formatearUsd(pago.usd_nominal) : "N/A";
  const tasaBcv = extras?.tasa_bcv ?? (!esBandeja ? pago.tasa_bcv : null);
  const tasaUsdt = extras?.tasa_usdt ?? (!esBandeja ? pago.tasa_usdt : null);
  const vinculo = esBandeja
    ? pago.numero_venta || (pago.venta_id ? `Venta #${pago.venta_id}` : "Sin venta")
    : pago.cliente_o_venta || "N/A";
  const usuarioTxt =
    extras?.usuario ||
    (esBandeja ? pago.verificado_por : pago.usuario) ||
    "Sistema";

  const lineas: string[] = [
    `🏦 *ALFA DIGITAL STORE · Movimiento Bancario*`,
    `📌 Tipo: *${tipoMov}* · Documento: *${tipoDoc}*`,
    `📅 Fecha: ${pago.fecha}`,
    `💳 Instrumento / Banco: *${pago.instrumento || "Instrumento"}*`,
    `💵 Monto: *${montoTxt}* (Equiv. USD: *${usdEq}*)`,
  ];

  if (tasaBcv || tasaUsdt) {
    const partes: string[] = [];
    if (tasaBcv) partes.push(`BCV: ${formatearBs(tasaBcv)}`);
    if (tasaUsdt) partes.push(`USDT: ${formatearBs(tasaUsdt)}`);
    lineas.push(`💱 Tasa del día: ${partes.join(" · ")}`);
  }

  lineas.push(
    `🔖 Referencia: ${pago.referencia || "Sin referencia"}`,
    `🔗 Venta / Cliente: ${vinculo}`,
    `✅ Verificación: *${pago.estado_verificacion || "CONFIRMADO"}*`,
    `👤 Registrado / Verificado por: ${usuarioTxt}`
  );

  if (pago.nota && pago.nota.trim()) {
    lineas.push(`📝 Nota: ${pago.nota.trim()}`);
  }

  return lineas.join("\n");
}

/**
 * 3. Mensaje completo de Traslados de Inventario (sin costos internos).
 */
export function formatearWhatsAppTraslado(traslado: TrasladoResumen): string {
  const lineas: string[] = [
    `🚚 *ALFA DIGITAL STORE · Traslado ${traslado.numero_traslado}*`,
    `📅 Fecha despacho: ${traslado.fecha_envio}${traslado.fecha_recepcion ? ` · Recepción: ${traslado.fecha_recepcion}` : ""}`,
    `📍 Ruta: *${traslado.origen || "Origen"}* ➔ *${traslado.destino || "Destino"}*`,
    `📌 Estado: *${traslado.estado}*`,
    `👤 Despacha: ${traslado.enviado_por || "N/A"} · Recibe: ${traslado.recibido_por || "Pendiente"}`,
    "",
    "📦 *Detalle trasladado:*",
  ];

  for (const d of traslado.detalles ?? []) {
    if (d.serial) {
      lineas.push(`• 💻 ${d.modelo || "Equipo"} — Serial: \`${d.serial}\``);
    } else {
      const nombreItem = d.descripcion || d.modelo;
      lineas.push(
        `• 🧩 ${d.cantidad}x ${d.sku || "SKU"}${nombreItem ? ` — ${nombreItem}` : ""}`
      );
    }
  }

  if (traslado.nota && traslado.nota.trim()) {
    lineas.push("", `📝 *Observaciones:* ${traslado.nota.trim()}`);
  }

  return lineas.join("\n");
}

const ETIQUETAS_DEVOLUCION: Record<string, string> = {
  CAMBIO_IGUAL: "Cambio por Equipo Igual",
  GARANTIA_COMPONENTE: "Garantía de Componente / Taller",
  CAMBIO_UPGRADE: "Cambio con Upgrade",
  CAMBIO_DOWNGRADE: "Cambio con Downgrade",
  REEMBOLSO_TOTAL: "Reembolso Total",
};

/**
 * 4. Mensaje WhatsApp para Devoluciones, Cambios y Garantías (nunca expone costos internos).
 */
export function formatearWhatsAppDevolucion(
  dev: DevolucionGarantiaResumen
): string {
  const lineas: string[] = [
    `🔄 *ALFA DIGITAL STORE · ${dev.numero_operacion}*`,
    `📋 Resolución: *${ETIQUETAS_DEVOLUCION[dev.tipo_resolucion] || dev.tipo_resolucion}*`,
    `📅 Fecha: ${dev.fecha} · Venta original: *${dev.numero_venta || "N/A"}*`,
    `👤 Cliente: ${dev.cliente}${dev.cliente_telefono ? ` · Tel: ${dev.cliente_telefono}` : ""}`,
    `🏪 Sucursal: ${dev.sucursal || "Local T38"} · Autorizado por: ${dev.autorizado_por || "Alfa"}`,
    "",
  ];

  if (dev.equipo_origen_serial) {
    lineas.push(
      `📥 *Equipo recibido:* ${dev.equipo_origen_modelo || "Equipo"} · Serial: \`${dev.equipo_origen_serial}\` (Reingreso: ${dev.estado_reingreso_origen})`
    );
  }
  if (dev.equipo_destino_serial) {
    lineas.push(
      `📤 *Equipo entregado:* ${dev.equipo_destino_modelo || "Equipo"} · Serial: \`${dev.equipo_destino_serial}\``
    );
  }
  if (dev.caso_taller_numero) {
    lineas.push(`🔧 *Caso Taller (Garantía):* ${dev.caso_taller_numero}`);
  }
  if (dev.articulo_repuesto_descripcion) {
    lineas.push(
      `🧩 *Repuesto cubierto:* ${dev.articulo_repuesto_descripcion} ($0.00 al cliente)`
    );
  }

  if (dev.tipo_resolucion === "CAMBIO_IGUAL" || dev.tipo_resolucion === "GARANTIA_COMPONENTE") {
    lineas.push("💵 *Diferencia:* $0.00 (Cubierto por garantía Alfa Digital Store)");
  } else if (dev.tipo_resolucion === "CAMBIO_UPGRADE") {
    lineas.push(
      `💵 *Diferencia abonada:* ${formatearUsd(Math.abs(dev.diferencia_usd))}${dev.instrumento ? ` · ${dev.instrumento}` : ""}${dev.referencia_pago ? ` · Ref: ${dev.referencia_pago}` : ""}`
    );
  } else if (dev.tipo_resolucion === "CAMBIO_DOWNGRADE") {
    lineas.push(
      dev.dejar_saldo_favor
        ? `💳 *Saldo a favor del cliente:* ${formatearUsd(Math.abs(dev.diferencia_usd))}`
        : `💸 *Diferencia reembolsada:* ${formatearUsd(Math.abs(dev.diferencia_usd))}${dev.instrumento ? ` · ${dev.instrumento}` : ""}`
    );
  } else if (dev.tipo_resolucion === "REEMBOLSO_TOTAL") {
    lineas.push(
      `💸 *Reembolso total:* ${formatearUsd(Math.abs(dev.diferencia_usd))}${dev.instrumento ? ` · ${dev.instrumento}` : ""}${dev.referencia_pago ? ` · Ref: ${dev.referencia_pago}` : ""}`
    );
  }

  if (dev.motivo) {
    lineas.push("", `📝 *Motivo:* ${dev.motivo}`);
  }
  return lineas.join("\n");
}

/**
 * 5. Lista de Precios para WhatsApp (agrupada por Modelo y Características, solo LISTO,
 *    mostrando exclusivamente Precio Promo USD o Precio Regular USD/Bs según selección).
 */
export function formatearWhatsAppListaPrecios(
  lista: ListaPreciosRespuesta
): string {
  const esRegular = lista.tipo_precio === "REGULAR";
  const lineas: string[] = [
    `💻 *ALFA DIGITAL STORE · EQUIPOS DISPONIBLES*`,
    `📅 Fecha: ${lista.fecha_emision} · 🏪 ${lista.sucursal}`,
    ...(esRegular && lista.tasa_bcv && lista.tasa_bcv > 0
      ? [`💱 Tasa BCV ref.: ${formatearBs(lista.tasa_bcv)}`]
      : []),
    "",
  ];

  if (lista.items.length === 0) {
    lineas.push("_Actualmente no hay equipos disponibles para esta sucursal._");
  } else {
    for (const item of lista.items) {
      const titulo = item.caracteristicas
        ? `*${item.modelo}* — ${item.caracteristicas}`
        : `*${item.modelo}*`;
      const dispTxt =
        item.disponibles === 1
          ? "1 disponible"
          : `${item.disponibles} disponibles`;
      if (esRegular) {
        const bsTxt =
          item.precio_bs && item.precio_bs > 0
            ? ` / *${formatearBs(item.precio_bs)}*`
            : "";
        lineas.push(
          `• ${titulo} (${dispTxt})\n  💵 *${formatearUsd(item.precio_usd)} USD*${bsTxt}`
        );
      } else {
        lineas.push(
          `• ${titulo} (${dispTxt})\n  💵 *${formatearUsd(item.precio_usd)} USD*`
        );
      }
    }
  }

  const contacto = lista.contacto_asesora;
  const lineaContacto =
    contacto?.nombre && contacto?.telefono
      ? `📲 *Asesoría y Pedidos:* ${contacto.nombre} · ${contacto.telefono}`
      : contacto?.etiqueta_contacto
        ? `📲 *Asesoría y Pedidos:* ${contacto.etiqueta_contacto}`
        : "📍 CC Free Market, Local T38 / V30-V31 · Naguanagua, Valencia";

  lineas.push(
    "",
    "────────────────────────",
    "ℹ️ *CONDICIONES DE NUESTROS EQUIPOS:*",
    "• Equipos *Refurbished (usados certificados)* en excelente estado.",
    "• *6 meses de garantía*.",
    "• Batería con *aval mínimo de duración de 2 horas*.",
    "────────────────────────",
    lineaContacto
  );
  return lineas.join("\n");
}

/**
 * 6. Mensaje WhatsApp para Cotizaciones (sin costos internos).
 */
export function formatearWhatsAppCotizacion(cot: CotizacionResumen): string {
  const esDivisas = cot.modalidad_precio === "DIVISAS";
  const esCashea = cot.modalidad_precio === "CASHEA";
  const esJuridico =
    (cot.cliente_tipo_persona || "NATURAL").toUpperCase() === "JURIDICO";
  const etiquetaDoc = esJuridico ? "RIF" : "Cédula de Identidad";

  const lineas: string[] = [
    `📋 *ALFA DIGITAL STORE · COTIZACIÓN ${cot.numero_cotizacion}*`,
    `📅 Emisión: ${cot.fecha} · ⏳ Vigencia: ${cot.vigencia_horas}h`,
    `👤 Cliente: ${cot.cliente}${cot.cliente_rif ? ` · ${etiquetaDoc}: ${cot.cliente_rif}` : ""}`,
    `🏪 Sucursal: ${cot.sucursal || "Local T38"} · 🤝 Asesor: ${cot.asesor || "Tienda"}`,
    "",
    "📦 *Detalle cotizado:*",
  ];

  for (const d of cot.detalles) {
    const unit = esDivisas ? d.precio_promo_usd : d.precio_regular_usd;
    const sub = unit * d.cantidad;
    const obsTxt = unit === 0 ? " *[OBSEQUIO]*" : ` — ${formatearUsd(sub)}`;
    lineas.push(`• ${d.cantidad}x ${d.descripcion}${obsTxt}`);
    if (d.descripcion_servicio) {
      lineas.push(`  ↳ _${d.descripcion_servicio}_`);
    }
  }

  const totalUsd = esDivisas ? cot.total_promo_usd : cot.total_regular_usd;
  lineas.push(
    "",
    `💵 *Monto Total:* *${formatearUsd(totalUsd)} USD*` +
      (!esDivisas && cot.total_regular_bs > 0
        ? ` (≈ *${formatearBs(cot.total_regular_bs)}* a tasa BCV ${formatearBs(cot.tasa_bcv_snapshot)})`
        : "")
  );

  if (esCashea) {
    const ini = totalUsd * 0.4;
    const cuota = (totalUsd - ini) / 3;
    lineas.push(
      `🟣 _Ref. Cashea (40%):_ Inicial aprox. ${formatearUsd(ini)} + 3 cuotas de ${formatearUsd(cuota)}`
    );
  }

  if (cot.nota) {
    lineas.push(`📝 Nota: ${cot.nota}`);
  }
  lineas.push(
    "",
    "⚠️ _Presupuesto sujeto a disponibilidad de inventario y tasa BCV vigente al momento del pago._"
  );
  return lineas.join("\n");
}

/**
 * Normaliza un número venezolano para enlaces https://wa.me/<numero>:
 * limpia espacios/guiones/símbolos y convierte prefijo local 04... en 584...
 */
export function normalizarTelefonoVenezuela(
  telefono?: string | null
): string {
  if (!telefono) return "";
  const soloDigitos = telefono.replace(/\D+/g, "");
  if (!soloDigitos) return "";
  if (soloDigitos.startsWith("04") && soloDigitos.length === 11) {
    return `58${soloDigitos.slice(1)}`;
  }
  if (soloDigitos.startsWith("0058")) {
    return soloDigitos.slice(2);
  }
  if (soloDigitos.startsWith("4") && soloDigitos.length === 10) {
    return `58${soloDigitos}`;
  }
  return soloDigitos;
}

export function construirUrlWhatsApp(
  mensaje: string,
  telefono?: string | null
): string {
  const tel = normalizarTelefonoVenezuela(telefono);
  const textoCodificado = encodeURIComponent(mensaje);
  return tel
    ? `https://wa.me/${tel}?text=${textoCodificado}`
    : `https://wa.me/?text=${textoCodificado}`;
}

/**
 * 7. Resumen de Comisiones para enviar por WhatsApp a un asesor o encargado.
 */
export function formatearWhatsAppComisionPersona(
  persona: ComisionPorPersonaReporte,
  detalles: DetalleVentaComision[],
  fechaInicio: string,
  fechaFin: string,
  tasaBcv?: number | null
): string {
  const rolTexto = persona.es_encargado
    ? "Encargado de Tienda"
    : persona.rol === "ASESORA"
    ? "Asesor de Ventas"
    : persona.rol;
  const modTexto = persona.modalidad === "ONLINE" ? " (Online)" : "";

  const lineas: string[] = [
    `📊 *ALFA DIGITAL STORE · Resumen de Comisiones*`,
    `📅 Período: *${fechaInicio}* al *${fechaFin}*`,
    `👤 Colaborador: *${persona.nombre}* (${rolTexto}${modTexto})`,
    "",
    "💼 *Desglose por origen (Base Precio Promo USD):*",
    `• Pasillo (${persona.porcentaje_pasillo}%): ${persona.cantidad_pasillo} venta(s) · Base ${formatearUsd(persona.base_pasillo_usd)} → *${formatearUsd(persona.comision_pasillo_usd)}*`,
    `• Lead (${persona.porcentaje_lead}%): ${persona.cantidad_lead} venta(s) · Base ${formatearUsd(persona.base_lead_usd)} → *${formatearUsd(persona.comision_lead_usd)}*`,
    "",
    `💵 *TOTAL COMISIÓN A PAGAR:* *${formatearUsd(persona.total_comision_usd)} USD*`,
  ];

  if (tasaBcv && tasaBcv > 0 && persona.total_comision_usd > 0) {
    const equivBs = persona.total_comision_usd * tasaBcv;
    lineas.push(
      `💱 _Ref. BCV (${formatearBs(tasaBcv)}):_ ≈ ${formatearBs(equivBs)}`
    );
  }

  if (detalles.length > 0) {
    lineas.push("", "🧾 *Detalle de ventas incluidas:*");
    for (const d of detalles) {
      const oriTag = d.origen === "LEAD" ? "Lead" : "Pasillo";
      const prodCorto =
        d.producto.length > 42 ? `${d.producto.slice(0, 42)}…` : d.producto;
      lineas.push(
        `• ${d.fecha} · *${d.numero_venta}* · ${prodCorto} (${oriTag} ${d.porcentaje_aplicado}%) → *${formatearUsd(d.comision_usd)}*`
      );
    }
  }

  lineas.push("", "✅ _ALFA IMPORTACIONES, C.A. · RIF J-50793794-1_");
  return lineas.join("\n");
}

/**
 * 8. Comprobante oficial de Liquidación de Comisiones pagada para WhatsApp.
 */
export function formatearWhatsAppLiquidacion(
  liq: LiquidacionComisionResumen
): string {
  const lineas: string[] = [
    `✅ *ALFA DIGITAL STORE · Comprobante de Pago de Comisiones*`,
    `🧾 Código: *${liq.codigo}*`,
    `👤 Colaborador: *${liq.personal_nombre}*`,
    `📅 Período liquidado: *${liq.fecha_inicio}* al *${liq.fecha_fin}*`,
    "",
    `💼 *Resumen (${liq.cantidad_ventas} venta(s)):*`,
    `• Pasillo: ${liq.cantidad_pasillo} venta(s) → ${formatearUsd(liq.monto_pasillo_usd)}`,
    `• Lead: ${liq.cantidad_lead} venta(s) → ${formatearUsd(liq.monto_lead_usd)}`,
    "",
    `💵 *TOTAL PAGADO:* *${formatearUsd(liq.monto_total_usd)} USD*`,
  ];

  if (liq.monto_bs && liq.tasa_bcv_aplicada) {
    lineas.push(
      `💱 *Pagado en Bs:* *${formatearBs(liq.monto_bs)}* (Tasa BCV: ${formatearBs(liq.tasa_bcv_aplicada)})`
    );
  }

  lineas.push(
    `💳 Método de pago: *${liq.metodo_pago}*` +
      (liq.referencia ? ` · Ref: *${liq.referencia}*` : "")
  );

  if (liq.observaciones) {
    lineas.push(`📝 Nota: ${liq.observaciones}`);
  }

  lineas.push("", "🏢 _ALFA IMPORTACIONES, C.A. · RIF J-50793794-1_");
  return lineas.join("\n");
}

/**
 * 9. Reporte oficial de Cierre Diario de Tienda para WhatsApp (sin comisiones ni liquidaciones).
 */
export function formatearWhatsAppCierreDiario(
  cierre: CierreDiarioSnapshot,
  encargadoNombre: string,
  observaciones?: string
): string {
  const j = cierre.jornada;
  const v = cierre.ventas_dia;
  const r = cierre.recibido_por_instrumento;
  const rec = cierre.recepciones_almacen;
  const inv = cierre.inventario;
  const g = cierre.garantias_casos;

  const lineas: string[] = [
    `*CIERRE DIARIO DE TIENDA — ALFA*`,
    `📅 Fecha: *${j.fecha}* · 🏪 ${j.sucursal_nombre}`,
    `👤 Encargado de Tienda: *${encargadoNombre || j.encargado_sugerido_nombre || "Sin asignar"}*`,
    `💱 Tasas: BCV *${formatearBs(j.tasa_bcv)}* | USDT *${formatearBs(j.tasa_usdt)}* | Recargo *${j.porcentaje_recargo}%*`,
    "",
    `*VENTAS DEL DÍA:*`,
    `• Total: *${v.cantidad_total} venta(s)* · *${formatearUsd(v.total_promo_usd)}*`,
    `• Pasillo: ${v.pasillo_cantidad} (${formatearUsd(v.pasillo_usd)}) | Lead: ${v.lead_cantidad} (${formatearUsd(v.lead_usd)})`,
  ];

  if (v.cashea_cantidad > 0) {
    lineas.push(
      `• Cashea: ${v.cashea_cantidad} venta(s) · Inicial ${formatearUsd(v.cashea_inicial_usd)} | Financiado ${formatearUsd(v.cashea_financiado_usd)}`
    );
  }

  lineas.push("", `*RECIBIDO POR INSTRUMENTO DE PAGO:*`);
  if (r.items.length === 0) {
    lineas.push("• Sin cobros registrados hoy.");
  } else {
    for (const item of r.items) {
      const montoStr =
        item.moneda === "BS"
          ? `${formatearBs(item.total_moneda_origen)} (≈ ${formatearUsd(item.total_usd)})`
          : `${formatearUsd(item.total_moneda_origen)} ${item.moneda}`;
      lineas.push(`• ${item.instrumento}: *${montoStr}*`);
    }
    lineas.push(`💵 *Total recibido equiv. USD:* *${formatearUsd(r.total_usd)}*`);
  }

  lineas.push("", `*RECEPCIONES DE ALMACÉN:*`);
  if (rec.items.length === 0) {
    lineas.push("• Sin recepciones de almacén hoy.");
  } else {
    lineas.push(`• Total ingresado: *${rec.total_unidades} unidad(es)*`);
    for (const item of rec.items.slice(0, 12)) {
      const ser = item.serial ? ` [${item.serial}]` : "";
      lineas.push(`  - ${item.cantidad}x ${item.descripcion}${ser} (${item.origen})`);
    }
    if (rec.items.length > 12) {
      lineas.push(`  - ... y ${rec.items.length - 12} ítem(s) más.`);
    }
  }

  lineas.push(
    "",
    `*INVENTARIO (SALIDAS / DISPONIBLE):*`,
    `• Salieron hoy: *${inv.salidas_hoy.total_unidades} unidad(es)*`
  );
  for (const s of inv.salidas_hoy.items.slice(0, 10)) {
    const ser = s.serial ? ` [${s.serial}]` : "";
    lineas.push(`  - ${s.cantidad}x ${s.descripcion}${ser} (${s.motivo} ${s.documento})`);
  }
  if (inv.salidas_hoy.items.length > 10) {
    lineas.push(`  - ... y ${inv.salidas_hoy.items.length - 10} salida(s) más.`);
  }
  lineas.push(
    `• Disponible al cierre: *${inv.disponible_cierre.total_equipos} equipo(s)* y *${inv.disponible_cierre.total_componentes} componente(s)* (Total: *${inv.disponible_cierre.total_unidades}*)`
  );

  lineas.push(
    "",
    `*GARANTÍAS Y CASOS:*`,
    `• Recibidas hoy: *${g.recibidas_hoy.length}* | Resueltas hoy: *${g.resueltas_hoy.length}* | Pendientes abiertas: *${g.pendientes.total}*`
  );
  for (const rItem of g.recibidas_hoy.slice(0, 5)) {
    lineas.push(`  - Recibida: ${rItem.numero_caso} · ${rItem.equipo} (${rItem.cliente})`);
  }
  for (const resItem of g.resueltas_hoy.slice(0, 5)) {
    lineas.push(`  - Resuelta: ${resItem.numero} · ${resItem.equipo} (${resItem.resolucion})`);
  }

  const obsTxt = (observaciones ?? j.observaciones_guardadas ?? "").trim();
  if (obsTxt) {
    lineas.push("", `*OBSERVACIONES:*`, obsTxt);
  }

  lineas.push("", "---", `*RESUMEN DE VENTAS POR ASESOR:*`);
  if (cierre.ventas_por_asesor.length === 0 && cierre.ventas_tienda_sin_asesor.cantidad === 0) {
    lineas.push("• Sin ventas registradas hoy.");
  } else {
    for (const a of cierre.ventas_por_asesor) {
      const mod = a.modalidad === "ONLINE" ? " [Online]" : "";
      lineas.push(
        `• *${a.nombre}*${mod}: ${a.total_ventas} venta(s) (P:${a.cantidad_pasillo} / L:${a.cantidad_lead}) — *${formatearUsd(a.total_usd)}*`
      );
    }
    if (cierre.ventas_tienda_sin_asesor.cantidad > 0) {
      lineas.push(
        `• *Tienda (sin asesor)*: ${cierre.ventas_tienda_sin_asesor.cantidad} venta(s) — *${formatearUsd(cierre.ventas_tienda_sin_asesor.total_usd)}*`
      );
    }
  }

  return lineas.join("\n");
}

function formatearFechaLatamTasas(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
  if (!m) return iso || "";
  return `${m[3]}/${m[2]}/${m[1]}`;
}

/**
 * Mensaje matutino oficial de tasas para el equipo (incluye etiqueta de próximo día hábil en fines de semana).
 */
export function formatearWhatsAppTasasMatutinas(tasa: {
  fecha: string;
  tasa_bcv: number | null;
  tasa_usdt: number | null;
  recargo_porcentaje: number | null;
  brecha_porcentaje?: number | null;
  etiqueta_vigencia_bcv?: string | null;
}): string {
  const bcvTxt = tasa.tasa_bcv ? formatearBs(tasa.tasa_bcv) : "Pendiente";
  const vigenciaTxt = tasa.etiqueta_vigencia_bcv ? ` (${tasa.etiqueta_vigencia_bcv})` : "";
  const usdtTxt = tasa.tasa_usdt ? formatearBs(tasa.tasa_usdt) : "Pendiente";
  const recargoTxt =
    tasa.recargo_porcentaje !== null && tasa.recargo_porcentaje !== undefined
      ? `${tasa.recargo_porcentaje.toFixed(2)}%`
      : "—";
  return [
    "☀️ *TASAS DEL DÍA · ALFA IMPORTACIONES*",
    `📅 Fecha operación: *${formatearFechaLatamTasas(tasa.fecha)}*`,
    `💱 *Tasa BCV:* ${bcvTxt}${vigenciaTxt}`,
    `💵 *Tasa USDT:* ${usdtTxt}`,
    `📈 *Recargo del día:* ${recargoTxt}`,
  ].join("\n");
}
