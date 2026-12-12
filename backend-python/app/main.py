from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import inspect, text

from app.base_datos import Base, SesionLocal, motor
from app.configuracion import configuracion
from app import modelos_admin as _modelos_admin  # noqa: F401
from app import modelos_contabilidad as _modelos_contabilidad  # noqa: F401
from app import modelos_finanzas as _modelos_finanzas  # noqa: F401
from app import modelos_logistica as _modelos_logistica  # noqa: F401
from app import modelos_operaciones as _modelos_operaciones  # noqa: F401
from app import modelos_taller as _modelos_taller  # noqa: F401
from app.rutas import activos_fijos, admin_importacion, administracion, alertas, apertura, auditoria_inventario, auth_creator, autenticacion, cashea_finanzas, catalogo, cierre_diario, componentes_danados, contabilidad, direccion, finanzas, importaciones_trazabilidad, lider_ventas, logistica, logistica_avanzada, metodos_pago_pos, operaciones, operaciones_extendidas, operaciones_rapidas, preparacion_masiva, recepcion_compras, recepcion_tecnica, recuperacion_clave, respaldo, taller, tasas, tesoreria, transito, usuarios, ventas, ventas_vivo, vueltos
from app.semilla import ejecutar_semilla
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.semilla_finanzas import ejecutar_semilla_finanzas


def asegurar_columnas_compatibles() -> None:
    """Agrega columnas nuevas de forma idempotente en PostgreSQL y SQLite sin perder datos."""
    inspector = inspect(motor)
    if inspector.has_table("activos_fijos"):
        columnas_af = {col["name"] for col in inspector.get_columns("activos_fijos")}
        nuevas_af = [
            ("ubicacion_interna", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("marca", "VARCHAR(100) NOT NULL DEFAULT ''"),
            ("modelo", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("serial", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("cantidad", "INTEGER NOT NULL DEFAULT 1"),
            ("costo_unitario_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("valor_total_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("es_apertura_inicial", "BOOLEAN NOT NULL DEFAULT TRUE"),
            ("observaciones", "TEXT NOT NULL DEFAULT ''"),
            ("actualizado_en", "TIMESTAMP NULL"),
        ]
        for nombre_col, ddl_col in nuevas_af:
            if nombre_col not in columnas_af:
                with motor.begin() as conexion:
                    conexion.execute(text(f"ALTER TABLE activos_fijos ADD COLUMN {nombre_col} {ddl_col}"))

    if inspector.has_table("usuarios"):
        columnas_usr_eq = {col["name"] for col in inspector.get_columns("usuarios")}
        if "equipo_venta_id" not in columnas_usr_eq:
            with motor.begin() as conexion:
                conexion.execute(text("ALTER TABLE usuarios ADD COLUMN equipo_venta_id INTEGER NULL"))
        if "meta_mensual_usd" not in columnas_usr_eq:
            with motor.begin() as conexion:
                conexion.execute(text("ALTER TABLE usuarios ADD COLUMN meta_mensual_usd NUMERIC(14, 2) NOT NULL DEFAULT 0"))

    if inspector.has_table("tasas_diarias"):
        columnas_tasa = {col["name"] for col in inspector.get_columns("tasas_diarias")}
        if "fecha_valor_bcv" not in columnas_tasa:
            with motor.begin() as conexion:
                conexion.execute(text("ALTER TABLE tasas_diarias ADD COLUMN fecha_valor_bcv DATE NULL"))

    if inspector.has_table("ventas_detalle"):
        columnas = {col["name"] for col in inspector.get_columns("ventas_detalle")}
        if "descripcion_servicio" not in columnas:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE ventas_detalle "
                        "ADD COLUMN descripcion_servicio TEXT NOT NULL DEFAULT ''"
                    )
                )
    if inspector.has_table("terceros"):
        columnas_ter = {col["name"] for col in inspector.get_columns("terceros")}
        nuevas_terceros = [
            ("tipo_persona", "VARCHAR(20) NOT NULL DEFAULT 'NATURAL'"),
            ("tipo_documento", "VARCHAR(5) NOT NULL DEFAULT ''"),
            ("documento", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("direccion", "VARCHAR(255) NOT NULL DEFAULT ''"),
            ("saldo_favor_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
        ]
        for nombre_col, ddl_col in nuevas_terceros:
            if nombre_col not in columnas_ter:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE terceros ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("ventas"):
        columnas_vta = {col["name"] for col in inspector.get_columns("ventas")}
        if "datos_entrega_json" not in columnas_vta:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE ventas "
                        "ADD COLUMN datos_entrega_json TEXT NOT NULL DEFAULT ''"
                    )
                )
        if "origen_venta" not in columnas_vta:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE ventas "
                        "ADD COLUMN origen_venta VARCHAR(20) NOT NULL DEFAULT 'PASILLO'"
                    )
                )
        if "estado_comision" not in columnas_vta:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE ventas "
                        "ADD COLUMN estado_comision VARCHAR(20) NOT NULL DEFAULT 'PENDIENTE'"
                    )
                )
        if "liquidacion_id" not in columnas_vta:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE ventas "
                        "ADD COLUMN liquidacion_id INTEGER NULL"
                    )
                )
        nuevas_cashea_vta = [
            ("es_cashea", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("numero_orden_cashea", "VARCHAR(80) NULL"),
            ("cashea_inicial_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("cashea_financiado_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("cashea_comision_venta_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("cashea_comision_financiado_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("cashea_iva_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("cashea_islr_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("cashea_total_cargos_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("cashea_neto_por_cobrar_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("tasa_bcv_aplicada", "NUMERIC(14, 4) NOT NULL DEFAULT 0"),
            ("tasa_usdt_aplicada", "NUMERIC(14, 4) NOT NULL DEFAULT 0"),
            ("sin_cargador", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("motivo_sin_cargador", "VARCHAR(255) NOT NULL DEFAULT ''"),
        ]
        for nombre_col, ddl_col in nuevas_cashea_vta:
            if nombre_col not in columnas_vta:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE ventas ADD COLUMN {nombre_col} {ddl_col}")
                    )
        with motor.begin() as conexion:
            conexion.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_ventas_numero_orden_cashea "
                    "ON ventas (numero_orden_cashea)"
                )
            )
    if inspector.has_table("ventas_cashea_finanzas"):
        columnas_vcf = {col["name"] for col in inspector.get_columns("ventas_cashea_finanzas")}
        if "numero_orden_cashea" not in columnas_vcf:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE ventas_cashea_finanzas "
                        "ADD COLUMN numero_orden_cashea VARCHAR(80) NULL"
                    )
                )
        with motor.begin() as conexion:
            conexion.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_ventas_cashea_finanzas_numero_orden_cashea "
                    "ON ventas_cashea_finanzas (numero_orden_cashea)"
                )
            )
    if inspector.has_table("equipos"):
        columnas_eq = {col["name"] for col in inspector.get_columns("equipos")}
        nuevas_equipos = [
            ("lote_internacional_id", "INTEGER NULL"),
            ("grado_estetico", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("proceso_inicial", "VARCHAR(30) NOT NULL DEFAULT ''"),
            ("primer_costo_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("costo_componentes_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("comision_preparacion_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("costo_final_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("windows_os", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("licencia_bios", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("gpu_video", "VARCHAR(180) NOT NULL DEFAULT ''"),
            ("ram_detectada", "VARCHAR(180) NOT NULL DEFAULT ''"),
            ("disco_detectado", "VARCHAR(220) NOT NULL DEFAULT ''"),
            ("bateria_salud_real", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("mac_address", "VARCHAR(80) NOT NULL DEFAULT ''"),
            ("observaciones_tecnico", "TEXT NOT NULL DEFAULT ''"),
        ]
        for nombre_col, ddl_col in nuevas_equipos:
            if nombre_col not in columnas_eq:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE equipos ADD COLUMN {nombre_col} {ddl_col}")
                    )

    if inspector.has_table("tasas_diarias"):
        columnas_tasas = {col["name"] for col in inspector.get_columns("tasas_diarias")}
        if "recargo_confirmado" not in columnas_tasas:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE tasas_diarias "
                        "ADD COLUMN recargo_confirmado BOOLEAN NOT NULL DEFAULT FALSE"
                    )
                )
        if "fuente_tasa" not in columnas_tasas:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE tasas_diarias "
                        "ADD COLUMN fuente_tasa VARCHAR(30) NOT NULL DEFAULT 'MANUAL'"
                    )
                )

    if inspector.has_table("usuarios"):
        columnas_usr = {col["name"] for col in inspector.get_columns("usuarios")}
        nuevas_usuarios = [
            ("modalidad", "VARCHAR(20) NOT NULL DEFAULT 'PRESENCIAL'"),
            ("telefono", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("cedula", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("tiene_acceso", "BOOLEAN NOT NULL DEFAULT TRUE"),
            ("debe_cambiar_clave", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("usuario", "VARCHAR(120) NULL"),
            ("intentos_fallidos", "INTEGER NOT NULL DEFAULT 0"),
            ("cuenta_bloqueada", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("fecha_bloqueo", "TIMESTAMP NULL"),
            ("google_sub", "VARCHAR(255) NULL"),
            ("ultimo_acceso_en", "TIMESTAMP NULL"),
            ("fecha_ingreso", "DATE NULL"),
            ("fecha_egreso", "DATE NULL"),
            ("horas_jornada_diaria", "NUMERIC(4, 2) NOT NULL DEFAULT 8.00"),
            ("cargo", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("salario_base_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("bono_alimentacion_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("bonos_fijos_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("tipo_contrato", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("cuenta_bancaria_pago", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("categoria_laboral", "VARCHAR(40) NOT NULL DEFAULT 'ASESOR'"),
            ("esquema_comision", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("porcentaje_comision", "NUMERIC(6, 2) NOT NULL DEFAULT 0"),
            ("comision_pasillo_pct", "NUMERIC(5, 2) NOT NULL DEFAULT 0.00"),
            ("comision_leads_pct", "NUMERIC(5, 2) NOT NULL DEFAULT 0.00"),
            ("comision_liderazgo_pct", "NUMERIC(5, 4) NOT NULL DEFAULT 0.0000"),
            ("notas_laborales", "TEXT NOT NULL DEFAULT ''"),
        ]
        for nombre_col, ddl_col in nuevas_usuarios:
            if nombre_col not in columnas_usr:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE usuarios ADD COLUMN {nombre_col} {ddl_col}")
                    )
        if "permisos_personalizados" not in columnas_usr:
            ddl_perm = (
                "JSONB NULL" if motor.dialect.name == "postgresql" else "TEXT NULL"
            )
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        f"ALTER TABLE usuarios ADD COLUMN permisos_personalizados {ddl_perm}"
                    )
                )
        if motor.dialect.name == "postgresql":
            with motor.begin() as conexion:
                conexion.execute(
                    text("ALTER TABLE usuarios ALTER COLUMN correo DROP NOT NULL")
                )
                conexion.execute(
                    text("ALTER TABLE usuarios ALTER COLUMN clave_hash DROP NOT NULL")
                )
    if inspector.has_table("facturas_gastos_fiscales"):
        columnas_fgf = {col["name"] for col in inspector.get_columns("facturas_gastos_fiscales")}
        for nombre_col, ddl_col in (
            ("subcategoria_servicio", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("referencia_pago", "VARCHAR(120) NOT NULL DEFAULT ''"),
        ):
            if nombre_col not in columnas_fgf:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE facturas_gastos_fiscales ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("pagos"):
        columnas_pagos = {col["name"] for col in inspector.get_columns("pagos")}
        nuevas_pagos = [
            ("categoria", "VARCHAR(80) NOT NULL DEFAULT ''"),
            ("origen_tipo", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("origen_id", "INTEGER NULL"),
        ]
        for nombre_col, ddl_col in nuevas_pagos:
            if nombre_col not in columnas_pagos:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE pagos ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("liquidaciones_comisiones"):
        columnas_liq = {col["name"] for col in inspector.get_columns("liquidaciones_comisiones")}
        nuevas_liq = [
            ("instrumento_pago_id", "INTEGER NULL"),
            ("movimiento_financiero_id", "INTEGER NULL"),
        ]
        for nombre_col, ddl_col in nuevas_liq:
            if nombre_col not in columnas_liq:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE liquidaciones_comisiones ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("equipos"):
        columnas_eq = {col["name"] for col in inspector.get_columns("equipos")}
        nuevas_eq = [
            ("es_consignacion", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("consignante_nombre", "VARCHAR(160) NOT NULL DEFAULT ''"),
            ("costo_acordado_usd", "NUMERIC(12, 2) NULL"),
        ]
        for nombre_col, ddl_col in nuevas_eq:
            if nombre_col not in columnas_eq:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE equipos ADD COLUMN {nombre_col} {ddl_col}")
                    )
        # Normalización segura de estados en equipos existentes
        with motor.begin() as conexion:
            conexion.execute(
                text(
                    "UPDATE equipos SET estado = 'PENDIENTE_REVISION' "
                    "WHERE estado IS NULL OR TRIM(estado) = ''"
                )
            )
            conexion.execute(
                text(
                    "UPDATE equipos SET estado = 'LISTO' "
                    "WHERE UPPER(TRIM(estado)) = 'DISPONIBLE'"
                )
            )
    if inspector.has_table("compras"):
        columnas_cmp = {col["name"] for col in inspector.get_columns("compras")}
        nuevas_cmp = [
            ("proveedor_nombre", "VARCHAR(160) NOT NULL DEFAULT ''"),
            ("tracking_guia", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("fecha_vencimiento", "DATE NULL"),
        ]
        for nombre_col, ddl_col in nuevas_cmp:
            if nombre_col not in columnas_cmp:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE compras ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("catalogo_articulos"):
        columnas_cat = {col["name"] for col in inspector.get_columns("catalogo_articulos")}
        if "stock_minimo" not in columnas_cat:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE catalogo_articulos "
                        "ADD COLUMN stock_minimo INTEGER NOT NULL DEFAULT 2"
                    )
                )
    if inspector.has_table("traslados_detalle"):
        columnas_td = {col["name"] for col in inspector.get_columns("traslados_detalle")}
        nuevas_td = [
            ("verificado", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("cantidad_recibida", "INTEGER NULL"),
            ("observacion_recepcion", "VARCHAR(255) NOT NULL DEFAULT ''"),
        ]
        for nombre_col, ddl_col in nuevas_td:
            if nombre_col not in columnas_td:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE traslados_detalle ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("instrumentos_financieros"):
        columnas_inst = {col["name"] for col in inspector.get_columns("instrumentos_financieros")}
        tipo_json_inst = "JSONB" if motor.dialect.name == "postgresql" else "TEXT"
        nuevas_inst = [
            ("tipo_instrumento", "VARCHAR(30) NOT NULL DEFAULT ''"),
            ("cuenta_contable", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("sucursal_id", "INTEGER NULL"),
            ("visible_en_pos", "BOOLEAN NOT NULL DEFAULT TRUE"),
            ("nombre_pos", "VARCHAR(120) NULL"),
            ("orden_pos", "INTEGER NOT NULL DEFAULT 100"),
            ("sedes_permitidas_pos", f"{tipo_json_inst} NULL"),
            ("requiere_referencia", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("requiere_titular", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("requiere_orden_cashea", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("permite_vuelto_bs", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("datos_pago_cliente", "TEXT NULL"),
        ]
        for nombre_col, ddl_col in nuevas_inst:
            if nombre_col not in columnas_inst:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE instrumentos_financieros ADD COLUMN {nombre_col} {ddl_col}")
                    )

    if inspector.has_table("cierres_diarios"):
        # 1. Deduplicar cierres diarios repetidos por (fecha, COALESCE(sucursal_id, -1)),
        #    conservando prioritariamente el ya recibido en Administración o el más reciente por id DESC,
        #    sin eliminar cierres con traslados de tesorería asociados.
        tiene_tabla_pagos = inspector.has_table("pagos")
        with motor.begin() as conexion:
            filas = conexion.execute(
                text(
                    """
                    SELECT id, fecha, sucursal_id, resumen_json
                    FROM cierres_diarios
                    ORDER BY fecha ASC, COALESCE(sucursal_id, -1) ASC, id DESC
                    """
                )
            ).fetchall()
            por_clave: dict[tuple[str, int], list[tuple[int, bool]]] = {}
            for row in filas:
                cid = int(row[0])
                clave = (str(row[1]), int(row[2]) if row[2] is not None else -1)
                resumen_txt = str(row[3] or "")
                recibido = '"recibido": true' in resumen_txt or '"recibido":true' in resumen_txt
                por_clave.setdefault(clave, []).append((cid, recibido))

            for _clave, grupo in por_clave.items():
                if len(grupo) <= 1:
                    continue
                grupo_ordenado = sorted(grupo, key=lambda x: (0 if x[1] else 1, -x[0]))
                for dup_id, _rec in grupo_ordenado[1:]:
                    tiene_traslado = None
                    if tiene_tabla_pagos:
                        tiene_traslado = conexion.execute(
                            text(
                                "SELECT 1 FROM pagos "
                                "WHERE referencia = :ref "
                                "OR (origen_tipo = 'TRASLADO_CAJA_ADMIN' AND origen_id = :cid) "
                                "LIMIT 1"
                            ),
                            {"ref": f"REC-CIERRE-{dup_id}", "cid": dup_id},
                        ).fetchone()
                    if not tiene_traslado:
                        conexion.execute(
                            text("DELETE FROM cierres_diarios WHERE id = :cid"),
                            {"cid": dup_id},
                        )

            # 2. Índice único para impedir cierres diarios duplicados por fecha y sucursal
            conexion.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_cierres_diarios_fecha_sucursal "
                    "ON cierres_diarios (fecha, COALESCE(sucursal_id, -1))"
                )
            )

    es_pg = motor.dialect.name == "postgresql"
    tipo_pk = "SERIAL PRIMARY KEY" if es_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    tipo_ts = "TIMESTAMPTZ" if es_pg else "TIMESTAMP"
    with motor.begin() as conexion:
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS auditorias_inventario (
                    id {tipo_pk},
                    codigo VARCHAR(40) NOT NULL UNIQUE,
                    sucursal_id INTEGER NULL REFERENCES sucursales(id),
                    fecha_inicio_periodo DATE NOT NULL,
                    fecha_corte DATE NOT NULL,
                    conteo_ciego BOOLEAN NOT NULL DEFAULT TRUE,
                    estado VARCHAR(20) NOT NULL DEFAULT 'ABIERTA',
                    observaciones TEXT NOT NULL DEFAULT '',
                    creado_por_id INTEGER NOT NULL REFERENCES usuarios(id),
                    cerrado_por_id INTEGER NULL REFERENCES usuarios(id),
                    creado_en {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    cerrado_en {tipo_ts} NULL
                )
                """
            )
        )
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS auditorias_inventario_detalle (
                    id {tipo_pk},
                    auditoria_id INTEGER NOT NULL REFERENCES auditorias_inventario(id) ON DELETE CASCADE,
                    tipo_item VARCHAR(20) NOT NULL,
                    sucursal_id INTEGER NULL REFERENCES sucursales(id),
                    equipo_id INTEGER NULL REFERENCES equipos(id),
                    articulo_id INTEGER NULL REFERENCES catalogo_articulos(id),
                    serial VARCHAR(100) NOT NULL DEFAULT '',
                    sku VARCHAR(80) NOT NULL DEFAULT '',
                    descripcion VARCHAR(255) NOT NULL DEFAULT '',
                    categoria VARCHAR(100) NOT NULL DEFAULT '',
                    estado_equipo VARCHAR(30) NOT NULL DEFAULT '',
                    cantidad_teorica INTEGER NOT NULL DEFAULT 0,
                    cantidad_contada INTEGER NULL,
                    diferencia INTEGER NOT NULL DEFAULT 0,
                    estado_verificacion VARCHAR(25) NOT NULL DEFAULT 'PENDIENTE',
                    costo_unitario_usd NUMERIC(12, 2) NOT NULL DEFAULT 0,
                    precio_venta_usd NUMERIC(12, 2) NOT NULL DEFAULT 0,
                    observacion TEXT NOT NULL DEFAULT '',
                    verificado_en {tipo_ts} NULL
                )
                """
            )
        )
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS sistema_sync_estado (
                    id INTEGER PRIMARY KEY,
                    version BIGINT NOT NULL DEFAULT 1,
                    ultimo_modulo VARCHAR(100) NOT NULL DEFAULT '',
                    actualizado_en {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        if motor.dialect.name == "postgresql":
            conexion.execute(
                text(
                    "INSERT INTO sistema_sync_estado (id, version, ultimo_modulo) VALUES (1, 1, 'inicio') ON CONFLICT (id) DO NOTHING"
                )
            )
        else:
            conexion.execute(
                text(
                    "INSERT OR IGNORE INTO sistema_sync_estado (id, version, ultimo_modulo) VALUES (1, 1, 'inicio')"
                )
            )

    if inspector.has_table("equipos"):
        columnas_eq_et = {col["name"] for col in inspector.get_columns("equipos")}
        tipo_ts_eq = "TIMESTAMPTZ" if motor.dialect.name == "postgresql" else "DATETIME"
        nuevas_eq_et = [
            ("marca", "VARCHAR(100) NOT NULL DEFAULT ''"),
            ("procesador", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("fecha_revision_tecnica", "DATE NULL"),
            ("tecnico_revision", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("serial_provisional", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("especificaciones_verificadas", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("version_etiqueta", "INTEGER NOT NULL DEFAULT 1"),
            ("etiqueta_impresa_en", f"{tipo_ts_eq} NULL"),
            ("incluye_cargador", "BOOLEAN NOT NULL DEFAULT TRUE"),
        ]
        for nombre_col, ddl_col in nuevas_eq_et:
            if nombre_col not in columnas_eq_et:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE equipos ADD COLUMN {nombre_col} {ddl_col}")
                    )

    if inspector.has_table("ordenes_recepcion_tecnica"):
        columnas_ort = {col["name"] for col in inspector.get_columns("ordenes_recepcion_tecnica")}
        nuevas_ort = [
            ("monto_pagado_ingreso_usd", "NUMERIC(10, 2) NOT NULL DEFAULT 0"),
            ("tipo_pago_ingreso", "VARCHAR(30) NOT NULL DEFAULT ''"),
            ("instrumento_pago_id", "INTEGER NULL"),
            ("referencia_pago_ingreso", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("pago_ingreso_id", "INTEGER NULL"),
        ]
        for nombre_col, ddl_col in nuevas_ort:
            if nombre_col not in columnas_ort:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE ordenes_recepcion_tecnica ADD COLUMN {nombre_col} {ddl_col}")
                    )


@asynccontextmanager
async def ciclo_vida(_app: FastAPI) -> AsyncIterator[None]:
    Base.metadata.create_all(bind=motor)
    asegurar_columnas_compatibles()
    bd = SesionLocal()
    try:
        ejecutar_semilla(bd)
        ejecutar_semilla_finanzas(bd)
        ejecutar_semilla_contabilidad(bd)
        # Migración segura: asignar usuario = nombre a usuarios existentes con acceso sin usuario
        from app.modelos import Usuario

        usrs_sin_usuario = (
            bd.query(Usuario)
            .filter(
                Usuario.tiene_acceso.is_(True),
                (Usuario.usuario.is_(None)) | (Usuario.usuario == ""),
            )
            .all()
        )
        if usrs_sin_usuario:
            existentes_lower = {
                (u.usuario or "").strip().lower()
                for u in bd.query(Usuario.usuario).filter(Usuario.usuario.isnot(None)).all()
                if u.usuario
            }
            for u in usrs_sin_usuario:
                base_u = " ".join((u.nombre or f"usuario_{u.id}").split())
                candidato = base_u
                if candidato.lower() in existentes_lower:
                    candidato = f"{base_u} {u.id}"
                u.usuario = candidato
                existentes_lower.add(candidato.lower())
            bd.commit()

        # Restauración idempotente del esquema oficial de comisiones de Alfa Importaciones (Asesor Pasillo 1%)
        try:
            from decimal import Decimal as _D1pct

            _roles_1pct = {"ASESORA", "LIDER_VENTAS"}
            _restaurados_1pct = 0
            for _u in bd.query(Usuario).all():
                if (_u.rol or "").upper() not in _roles_1pct:
                    continue
                if _u.comision_pasillo_pct is not None and _D1pct(str(_u.comision_pasillo_pct)) == _D1pct("2"):
                    _u.comision_pasillo_pct = _D1pct("1.00")
                    _restaurados_1pct += 1
            if _restaurados_1pct:
                bd.commit()
                print(
                    f"[SYNC-COMISIONES-ALFA-1PCT] Restaurados {_restaurados_1pct} colaboradores de 2% a 1%",
                    flush=True,
                )
        except Exception as _exc_1pct:
            print(f"[SYNC-COMISIONES-ALFA-1PCT] ERROR {_exc_1pct}", flush=True)
            bd.rollback()

        # Saneamiento idempotente: corregir saldo negativo en "Efectivo Tienda (Por Entregar a Admin)"
        # causado por confirmar cierres históricos cuyo efectivo ya había entrado directo a Efectivo divisas.
        try:
            from decimal import Decimal as _DEf
            from app.modelos_finanzas import (
                InstrumentoFinanciero as _InstEf,
                Pago as _PagoEf,
                TipoMovimientoPago as _TmpEf,
            )

            _inst_tienda = (
                bd.query(_InstEf)
                .filter(_InstEf.nombre.ilike("%efectivo tienda%"))
                .first()
            )
            if _inst_tienda is not None:
                _pagos_t = (
                    bd.query(_PagoEf)
                    .filter(
                        _PagoEf.instrumento_id == _inst_tienda.id,
                        _PagoEf.anulado.is_(False),
                        _PagoEf.estado_verificacion != "ANULADO",
                    )
                    .order_by(_PagoEf.id.desc())
                    .all()
                )
                _saldo_t = _DEf(str(_inst_tienda.saldo_inicial or 0))
                for _pt in _pagos_t:
                    _v = _DEf(str(_pt.monto_moneda_origen or 0))
                    _saldo_t = (_saldo_t - _v) if _pt.tipo_movimiento == _TmpEf.EGRESO.value else (_saldo_t + _v)

                _refs_borradas: list[str] = []
                if _saldo_t < _DEf("0.00"):
                    _egresos_trasl = [
                        _p
                        for _p in _pagos_t
                        if _p.tipo_movimiento == _TmpEf.EGRESO.value
                        and _p.tipo_documento == "TRASLADO_CAJA_ADMIN"
                        and (_p.referencia or "").startswith("REC-CIERRE-")
                    ]
                    for _eg in _egresos_trasl:
                        if _saldo_t >= _DEf("0.00"):
                            break
                        _ref_eg = _eg.referencia
                        _monto_eg = _DEf(str(_eg.monto_moneda_origen or 0))
                        _pares = (
                            bd.query(_PagoEf)
                            .filter(
                                _PagoEf.tipo_documento == "TRASLADO_CAJA_ADMIN",
                                _PagoEf.referencia == _ref_eg,
                            )
                            .all()
                        )
                        for _pr in _pares:
                            bd.delete(_pr)
                        _saldo_t += _monto_eg
                        _refs_borradas.append(_ref_eg)
                    if _refs_borradas:
                        bd.commit()
                        print(
                            f"[SYNC-FIX-EFECTIVO-TIENDA-NEG] Revertidos traslados duplicados={_refs_borradas} nuevo_saldo={_saldo_t}",
                            flush=True,
                        )
        except Exception as _exc_ef:
            print(f"[SYNC-FIX-EFECTIVO-TIENDA-NEG] ERROR {_exc_ef}", flush=True)
            bd.rollback()

        # Permitir cuentas_por_cobrar.venta_id NULL en PostgreSQL para CxC manuales
        if motor.dialect.name == "postgresql":
            try:
                with motor.begin() as _con_cxc:
                    _con_cxc.execute(
                        text("ALTER TABLE cuentas_por_cobrar ALTER COLUMN venta_id DROP NOT NULL")
                    )
            except Exception:
                pass
    finally:
        bd.close()
    yield


app = FastAPI(
    title=configuracion.NOMBRE_APP,
    version="1.0.0",
    lifespan=ciclo_vida,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=configuracion.lista_origenes_cors,
    allow_origin_regex=r"^https://alfa-admin-[a-z0-9-]+-ruben-bonilla\.vercel\.app$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Backup-Filename"],
)


@app.get("/api/salud", tags=["Sistema"])
def verificar_salud() -> dict[str, str]:
    return {"estado": "activo", "servicio": "Alfa Importaciones API"}


def _extraer_modulo_sync(path: str) -> str:
    partes = [p for p in path.strip("/").split("/") if p and p != "api"]
    if not partes:
        return "sistema"
    if len(partes) >= 2 and not partes[1].isdigit():
        return f"{partes[0]}/{partes[1]}"[:100]
    return partes[0][:100]


def _bump_version_sync(modulo: str) -> None:
    try:
        with motor.begin() as conexion:
            res = conexion.execute(
                text(
                    """
                    UPDATE sistema_sync_estado
                    SET version = version + 1,
                        ultimo_modulo = :mod,
                        actualizado_en = CURRENT_TIMESTAMP
                    WHERE id = 1
                    """
                ),
                {"mod": modulo[:100]},
            )
            if (res.rowcount or 0) == 0:
                if motor.dialect.name == "postgresql":
                    conexion.execute(
                        text(
                            "INSERT INTO sistema_sync_estado (id, version, ultimo_modulo) VALUES (1, 2, :mod) ON CONFLICT (id) DO UPDATE SET version = sistema_sync_estado.version + 1, ultimo_modulo = EXCLUDED.ultimo_modulo, actualizado_en = CURRENT_TIMESTAMP"
                        ),
                        {"mod": modulo[:100]},
                    )
                else:
                    conexion.execute(
                        text(
                            "INSERT OR IGNORE INTO sistema_sync_estado (id, version, ultimo_modulo) VALUES (1, 2, :mod)"
                        ),
                        {"mod": modulo[:100]},
                    )
    except Exception:
        # Nunca interrumpir una operación de negocio por el marcador de sincronización
        pass


@app.middleware("http")
async def middleware_sync_cambios(request: Request, call_next):
    respuesta = await call_next(request)
    if (
        request.method in ("POST", "PUT", "PATCH", "DELETE")
        and 200 <= respuesta.status_code < 300
        and request.url.path.startswith("/api/")
        and not request.url.path.startswith("/api/auth")
        and not request.url.path.startswith("/api/sistema/sync-version")
    ):
        _bump_version_sync(_extraer_modulo_sync(request.url.path))
    return respuesta


@app.get("/api/sistema/sync-version", tags=["Sistema"])
def obtener_version_sync() -> JSONResponse:
    try:
        with motor.connect() as conexion:
            fila = conexion.execute(
                text(
                    "SELECT version, ultimo_modulo, actualizado_en FROM sistema_sync_estado WHERE id = 1"
                )
            ).first()
    except Exception:
        fila = None

    if not fila:
        datos = {"version": 1, "ultimo_modulo": "", "actualizado_en": None}
    else:
        ts = fila[2]
        datos = {
            "version": int(fila[0] or 1),
            "ultimo_modulo": str(fila[1] or ""),
            "actualizado_en": ts.isoformat() if hasattr(ts, "isoformat") else (str(ts) if ts else None),
        }
    return JSONResponse(
        content=datos,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


app.include_router(autenticacion.enrutador)
app.include_router(auth_creator.enrutador)
app.include_router(recuperacion_clave.enrutador)
app.include_router(usuarios.enrutador)
app.include_router(tasas.enrutador)
app.include_router(catalogo.enrutador)
app.include_router(catalogo.enrutador_sku_componentes)
app.include_router(logistica.enrutador)
app.include_router(componentes_danados.enrutador)
app.include_router(recepcion_compras.enrutador)
app.include_router(logistica_avanzada.enrutador)
app.include_router(auditoria_inventario.enrutador)
app.include_router(transito.enrutador)
app.include_router(importaciones_trazabilidad.enrutador)
app.include_router(taller.enrutador)
app.include_router(preparacion_masiva.enrutador)
app.include_router(recepcion_tecnica.enrutador)
app.include_router(ventas_vivo.enrutador)
app.include_router(lider_ventas.enrutador)
app.include_router(ventas.enrutador)
app.include_router(finanzas.enrutador)
app.include_router(cashea_finanzas.enrutador)
app.include_router(finanzas.enrutador_comisiones)
app.include_router(tesoreria.enrutador)
app.include_router(metodos_pago_pos.enrutador)
app.include_router(direccion.enrutador)
app.include_router(alertas.enrutador)
app.include_router(administracion.enrutador)
app.include_router(activos_fijos.enrutador)
app.include_router(vueltos.enrutador)
app.include_router(admin_importacion.enrutador)
app.include_router(respaldo.enrutador)
app.include_router(apertura.enrutador)
app.include_router(contabilidad.enrutador)
app.include_router(cierre_diario.enrutador)
app.include_router(operaciones.enrutador)
app.include_router(operaciones_extendidas.enrutador)
app.include_router(operaciones_rapidas.enrutador)
