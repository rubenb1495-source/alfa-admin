const PALABRAS_CONECTORAS = new Set([
  "DE",
  "DEL",
  "LA",
  "EL",
  "LOS",
  "LAS",
  "PARA",
  "CON",
  "EN",
  "Y",
  "A",
  "AL",
  "POR",
]);

const PREFIJOS_CATEGORIA: Record<string, string> = {
  RAM: "RAM",
  MEMORIA: "RAM",
  MEMORIAS: "RAM",
  SSD: "SSD",
  DISCO: "SSD",
  DISCOS: "SSD",
  NVME: "SSD",
  ALMACENAMIENTO: "SSD",
  HDD: "HDD",
  CARG: "CARG",
  CARGADOR: "CARG",
  CARGADORES: "CARG",
  ADAPTADOR: "CARG",
  BAT: "BAT",
  BATERIA: "BAT",
  BATERIAS: "BAT",
  PANT: "PANT",
  PANTALLA: "PANT",
  PANTALLAS: "PANT",
  DISPLAY: "PANT",
  TEC: "TEC",
  TECLADO: "TEC",
  TECLADOS: "TEC",
  REP: "REP",
  REPUESTO: "REP",
  REPUESTOS: "REP",
  ACC: "ACC",
  ACCESORIO: "ACC",
  ACCESORIOS: "ACC",
  COMP: "COMP",
  COMPONENTE: "COMP",
  COMPONENTES: "COMP",
};

const SINONIMOS_POR_PREFIJO: Record<string, Set<string>> = {
  RAM: new Set(["MEMORIA", "MEMORIAS", "RAM"]),
  SSD: new Set(["DISCO", "DISCOS", "SOLIDO", "SSD", "UNIDAD"]),
  HDD: new Set(["DISCO", "DISCOS", "DURO", "HDD"]),
  CARG: new Set(["CARG", "CARGADOR", "CARGADORES", "ADAPTADOR"]),
  BAT: new Set(["BAT", "BATERIA", "BATERIAS"]),
  PANT: new Set(["PANT", "PANTALLA", "PANTALLAS", "DISPLAY"]),
  TEC: new Set(["TEC", "TECLADO", "TECLADOS"]),
  REP: new Set(["REP", "REPUESTO", "REPUESTOS"]),
  ACC: new Set(["ACC", "ACCESORIO", "ACCESORIOS"]),
  COMP: new Set(["COMP", "COMPONENTE", "COMPONENTES"]),
};

const MAX_LARGO_BASE = 30;

function quitarAcentosMayus(texto: string): string {
  return (texto || "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toUpperCase();
}

function resolverPrefijoCategoria(categoria?: string | null): string | null {
  if (!categoria) return null;
  const limpia = quitarAcentosMayus(categoria).trim();
  if (!limpia || ["GENERAL", "OTRO", "OTROS", "SIN CATEGORIA"].includes(limpia)) {
    return null;
  }
  const tokens = limpia.match(/[A-Z0-9]+/g) || [];
  if (tokens.length === 0) return null;
  for (const tok of tokens) {
    if (PREFIJOS_CATEGORIA[tok]) return PREFIJOS_CATEGORIA[tok];
  }
  const primero = tokens[0] ?? "";
  if (!primero) return null;
  return primero.length > 5 ? primero.slice(0, 5) : primero;
}

/**
 * Genera en tiempo real el SKU sugerido a partir de la descripción y categoría.
 * Espejo exacto de `construir_sku_base` en el backend (`/backend-python/app/utils/sku.py`).
 */
export function generarSkuSugeridoCliente(
  descripcion: string,
  categoria?: string | null
): string {
  const limpia = quitarAcentosMayus(descripcion).trim();
  if (!limpia) return "";

  const tokensRaw = limpia.match(/[A-Z0-9]+/g) || [];
  let tokens = tokensRaw.filter((t) => !PALABRAS_CONECTORAS.has(t));
  if (tokens.length === 0) tokens = tokensRaw;

  let prefijo = resolverPrefijoCategoria(categoria);
  const primerToken = tokens[0];
  if (!prefijo && primerToken) {
    const inferido = PREFIJOS_CATEGORIA[primerToken];
    if (
      inferido &&
      ["RAM", "SSD", "HDD", "CARG", "BAT", "PANT", "TEC"].includes(inferido)
    ) {
      prefijo = inferido;
    }
  }

  let partes: string[];
  if (prefijo) {
    const sinonimos = SINONIMOS_POR_PREFIJO[prefijo] || new Set([prefijo]);
    while (tokens.length > 0 && tokens[0] !== undefined && sinonimos.has(tokens[0])) {
      tokens = tokens.slice(1);
    }
    partes = tokens.length > 0 ? [prefijo, ...tokens] : [prefijo];
  } else {
    partes = tokens.length > 0 ? tokens : ["ITEM"];
  }

  let codigo = partes.join("-").replace(/-{2,}/g, "-").replace(/^-+|-+$/g, "");
  if (codigo.length > MAX_LARGO_BASE) {
    codigo = codigo.slice(0, MAX_LARGO_BASE).replace(/-+$/g, "");
  }
  return codigo;
}
