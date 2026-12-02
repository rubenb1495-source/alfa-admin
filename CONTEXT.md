# CONTEXTO DEL PROYECTO: Sistema Administrativo Alfa Importaciones

## 1. Visión General
- **Empresa:** Alfa Importaciones
- **Origen:** Clon limpio e independiente del sistema administrativo base (FastAPI + SQLAlchemy + Next.js 15 + TypeScript + Tailwind CSS v4 + ReportLab).
- **Objetivo:** Personalizar identidad visual (paleta, tipografía, logos, marca de agua PDF, razón social, RIF, garantías, sucursales) y conectar su propia base de datos PostgreSQL (Neon) y despliegue independiente en Vercel.

## 2. Arquitectura y Convenciones
- **Backend (`/backend-python`):** FastAPI + SQLAlchemy 2.0 + Pydantic v2 + ReportLab (PDFs con marca de agua) + PyJWT.
- **Frontend (`/frontend`):** Next.js 15 (App Router) + React 19 + TypeScript estricto + Tailwind CSS v4 + Lucide Icons.
- **Idioma:** Todo el código, variables, rutas, base de datos, textos de UI, PDFs y commits estrictamente en **español**.
- **Seguridad y RBAC:** Roles `DIRECCION`, `ADMINISTRACION`, `LOGISTICA`, `TECNICO`, `LIDER`, `ASESORA`. Nunca exponer costos internos, márgenes ni proveedores a `ASESORA` o `TECNICO`.

## 3. Personalización Aplicada para Alfa Importaciones
1. **Identidad Visual (`/frontend` y PDFs) — COMPLETADO:**
   - **Tema claro corporativo** en `frontend/src/app/globals.css`: blanco `#FFFFFF`, fondo `#F7F9FC`, Azul Alfa primario `#003566`, hover `#001D3D`, texto marino `#000814` y acento suave `#EDF3FA`.
   - **Logos y marca de agua:** Generados desde el logo oficial **ALFA Digital Store** en `frontend/public/brand/` (`alfa-logo-horizontal.png`, `alfa-logo-horizontal-blanco.png`, `alfa-isotipo.png`) y `backend-python/assets/` (`alfa-logo-horizontal.png`, `alfa-isotipo.png`, `alfa-watermark.png` al 7% de opacidad).
   - **Componentes y textos:** Reemplazados por `LogoAlfa.tsx`, `SplashAlfa.tsx`, encabezados PDF (`pdf_nota.py`, `pdf_documentos.py`, `pdf_branding.py`) y plantillas WhatsApp (`whatsapp.ts`) con razón social `ALFA IMPORTACIONES, C.A.`, RIF `J-50793794-1` y dirección `CC Free Market, Local T38, Naguanagua, Valencia`.
2. **Semilla y Datos Iniciales — COMPLETADO:**
   - `backend-python/app/semilla.py` actualizado con las 3 sedes: **Almacén Guaparo Norte**, **Local T38** (sede central por defecto) y **Local V30-V31**, y usuario administrador inicial `direccion@alfaimportaciones.com` (clave inicial `Alfa2026!`).
3. **Infraestructura Independiente y Producción — COMPLETADO:**
   - Repositorio GitHub: `https://github.com/rubenb1495-source/alfa-admin.git` (`main`).
   - Base de datos: Neon PostgreSQL con migraciones idempotentes al inicio (`asegurar_columnas_compatibles()`).
   - Despliegue Vercel: `https://alfa-admin-api.vercel.app` (Backend) y `https://alfa-admin-web.vercel.app` (Frontend).
4. **Módulos Operativos Recientes — COMPLETADO:**
   - Alerta obligatoria de cargador al vender equipos en POS (`sin_cargador`) con botón de desbloqueo y constancia en Nota PDF.
   - Compras Internacionales por lote → Recepción con Primer Costo → Preparación con Costo Final → Trazabilidad Total por Serial.
   - Recuperación / regeneración de clave olvidada (`¿Olvidaste tu contraseña?`, modal temporal y CLI de emergencia).
   - Vueltos en Bolívares por Pago Móvil a Tasa USDT (POS → Alertas → Administración → Tesorería/Contabilidad `2.1.05` → Cierre Diario).
   - Tasa BCV del próximo día hábil en fines de semana directo desde `bcv.org.ve` (`America/Caracas`).
   - Rol `LIDER_VENTAS`, 2 Equipos de Venta con Metas (`Equipo 1`, `Equipo 2`), Reporte Excel de ventas/comisiones y Pantalla de Ventas en Vivo con Modo TV.
   - Captura obligatoria del `N° de Orden Cashea` en POS, conciliación rápida, edición auditada por `ADMIN`, PDF, Excel y Cierre Diario.
   - **Generación automática de SKU desde la descripción** (`app/utils/sku.py` + `frontend/src/servicios/sku.ts`) para componentes, repuestos y accesorios en Catálogo, Ingresos/Compras, Carga Masiva `.xlsx`/`.csv`, Tránsito y Plantillas de Apertura, con unicidad garantizada (`-02`, `-03`, etc.) y vista previa en tiempo real (`GET /api/inventario/componentes/sugerir-sku`).
   - **Inicio de sesión "Continuar con Google" (OAuth 2.0 / GIS sin auto-registro):** `POST /api/auth/google` con verificación de `GOOGLE_CLIENT_ID`, columnas `usuarios.google_sub` y `usuarios.ultimo_acceso_en`, rechazo `403`/`423`/`401`, auditoría `LOGIN_GOOGLE` en `audit_logs` y botón en `/login` usando `NEXT_PUBLIC_GOOGLE_CLIENT_ID` (oculto limpiamente si no está configurado).

## 4. Última Actualización
- **Fecha:** 2026-11-29
- **Último cambio:** Implementación de **Iniciar sesión con Google** (`POST /api/auth/google`, `test_auth_google.py` y botón Google Identity Services en `/login`) manteniendo intacto el login tradicional y la estética clara de Alfa (`#003566`).

- **Lista de Precios (WhatsApp + PDF):** Incluye de forma fija las condiciones comerciales (*Equipos Refurbished usados certificados*, *6 meses de garantía* y *batería con aval mínimo de 2 horas*) y resuelve automáticamente el teléfono de contacto de la **Asesora Comercial** (`ASESORA`, `LIDER_VENTAS`, `LIDER`, `ENCARGADO_TIENDA`) sin exponer jamás el teléfono de Administración. Para `DIRECCION` / `ADMINISTRACION` / `DIRECTOR`, `BarraListaPrecios` ofrece el selector opcional **Asesora de contacto** (`GET /api/catalogo/asesoras-contacto`, `?asesora_id=...`). Verificado en `tests/test_lista_precios_asesora.py`.
- **Paridad operativa Tekio → Alfa (2026-12-01):**
  - **Vueltos Pago Móvil (Bs):** Selector de tasa `USDT`, `BCV` o `BS_EXACTO` tanto al emitir la venta en POS (`nueva/page.tsx`) como al confirmar el pago en Administración (`PanelVueltosBs.tsx`, `rutas/vueltos.py`, `rutas/ventas.py`).
  - **Cierre Diario y Tesorería:** Exclusión estricta de movimientos `APERTURA` (`APERTURA_CAJAS_BANCOS`) y traslados internos (`TRASLADO_CAJA_ADMIN`) en el cierre diario por tienda, endpoint `POST /api/cierre-diario/recibir-caja`, y desglose de ventas a **Precio Regular** en pantalla (`cierre-diario/page.tsx`) y WhatsApp (`cierre_diario_servicio.py`).
  - **Préstamos y Nómina Rápida:** Modalidades de pago de préstamos (`SOLO_INTERES`, `CUOTA_COMPLETA`, `ABONO_CAPITAL`) en `contabilidad.py`, y panel **Pago Rápido Quincenal / Adelanto de Sueldo / Préstamo al Personal** (`PanelNominaPagoRapido.tsx`, `GET /api/admin/nominas/personal-rapido`, `POST /api/admin/nominas/pago-rapido`) con buscador por nombre/cédula, descuento FIFO total o parcial y asientos contables cuadrados. Verificado en `tests/test_paridad_tekio_alfa.py`.
  - **Compras en Tránsito (`1.1.06`), Financiamiento Mixto y Comisiones ST:** Cuenta `1.1.06 Inventario en Tránsito` en Balance General (`contabilidad.py` + `semilla_contabilidad.py`), compras con toggle *Recibida en Almacén* vs *En Tránsito (1.1.06)* y financiamiento mixto (`CONTADO` / `CREDITO` / `PRESTAMO`) en `logistica.py`, `logistica_avanzada.py` y `compras/page.tsx`, más recepción directa `POST /api/logistica/compras/{id}/recibir` con reclasificación automática `1.1.06 → 1.1.03/1.1.04/1.1.05`. Además se blindaron `finanzas.py` y `taller.py` para evitar doble comisión del 50 % cuando un caso ST ya está unido a una venta POS (`venta_id != None`).
  - **Paridad total de Menú Lateral y Reparto de Utilidades (2026-12-02):** Se habilitaron los accesos directos en el menú Finanzas (`layout.tsx`) igual que en Tekio: Vueltos Pago Móvil (`/dashboard/finanzas/vueltos`), Reparto Utilidades (`/dashboard/finanzas/utilidades`, con `GET /api/contabilidad/utilidades` y `POST /api/contabilidad/utilidades/repartir`), Nómina y Laboral (`/dashboard/finanzas/nomina`), Fiscal · SENIAT (`/dashboard/finanzas/fiscal`), Auditoría Interna (`/dashboard/finanzas/auditoria`), Préstamos (`/dashboard/finanzas/prestamos`), Estados Financieros (`/dashboard/finanzas/estados-financieros`), Mis Comisiones para asesores y Cierre de Caja.
  - **Cashea estrictamente como Cuenta por Cobrar (`1.1.07`) y Doble Momento Contable (2026-12-02):** Helper central `app/servicios/instrumentos.py` que bloquea con `400 Bad Request` cualquier intento de usar `CASHEA` o `CXC` como instrumento líquido en gastos, compras, nómina, comisiones, préstamos, reparto de utilidades, liquidaciones Cashea y traslados/cambios de tesorería. Cuenta dedicada `1.1.07 Cuentas por Cobrar — Cashea` separada de `1.1.02 Cuentas por Cobrar — Clientes` en Plan de Cuentas y Balance General (excluyendo `CASHEA`/`CXC` de `1.1.01 Cajas y Bancos` y del dinero líquido recibido del Cierre Diario). Doble momento contable en `ventas.py` (inicial líquida en `1.1.01` + 100 % financiado en `1.1.07`, sin gastos de comisión aún) y `cashea_finanzas.py` (al liquidar: neto en `1.1.01` + comisiones reales en `8.1.01` vs cancelación 100 % de `1.1.07`). Selectores de pago filtrados en frontend con `esInstrumentoLiquido` (manteniendo Cashea visible en el POS). Verificado en `tests/test_cashea_cxc_contabilidad.py`.
  - **Flujo obligatorio de Ambiente de Pruebas (`staging` → Producción):** Todo cambio nuevo debe probarse primero con `pytest` + `npm run build`, subirse a la rama **`staging`** y desplegarse como **Preview en Vercel** (`vercel`, sin `--prod`) para validación visual del usuario. Solo tras aprobación explícita del usuario se hace merge a `main` y despliegue a producción (`vercel --prod`).
  - **Acceso Seguro Propietario sin Contraseña (`CREATOR_EMAIL` — 2026-12-02):** Combo Passkey Biométrico WebAuthn (`usuario_passkeys`, `POST /api/auth/passkey/*`, `ModalDispositivosPasskey.tsx`), Google OAuth con whitelist/desbloqueo automático para `CREATOR_EMAIL` (`POST /api/auth/google`, auditoría `LOGIN_GOOGLE_CREATOR`), y Magic Link de 1 solo uso (`auth_magic_links`, SHA-256, 5 min TTL, Resend/SMTP, `/login/magic`). Verificado en `tests/test_auth_creator_passwordless.py`.
