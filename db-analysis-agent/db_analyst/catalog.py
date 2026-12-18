"""MySQL 5.7 catalog reads and optional server-side aggregate sampling."""
import re
from pathlib import Path

import pymysql

from . import AnalysisError
from .connection import SYSTEM, connect

MAX_TABLES, MAX_COLUMNS, MAX_ROWS = 50, 20, 1000
PROFILE_TYPES = {
    "tinyint", "smallint", "mediumint", "int", "bigint", "decimal", "float", "double",
    "char", "varchar", "date", "time", "datetime", "timestamp", "year", "enum", "set", "bit",
}
SENSITIVE = re.compile(r"passw|pwd|secret|token|credential|key_hash|salt|pin_code|email|phone|address|"
                       r"birth|ssn|national_id|passport|iban|card|account_number|full_name|first_name|last_name", re.I)

TABLES = """SELECT TABLE_NAME AS tbl, TABLE_TYPE AS kind, ENGINE AS engine, TABLE_ROWS AS estimated_rows,
    DATA_LENGTH AS data_bytes, INDEX_LENGTH AS index_bytes, TABLE_COLLATION AS collation_name
    FROM information_schema.TABLES WHERE TABLE_SCHEMA=BINARY %s ORDER BY TABLE_NAME"""
COLUMNS = """SELECT TABLE_NAME AS tbl, COLUMN_NAME AS col, DATA_TYPE AS dtype,
    CASE WHEN DATA_TYPE IN ('enum','set') THEN DATA_TYPE ELSE COLUMN_TYPE END AS type_display,
    IS_NULLABLE AS nullable, COLUMN_KEY AS key_type, EXTRA AS extra, COLLATION_NAME AS collation_name,
    CHARACTER_OCTET_LENGTH AS max_bytes, COLUMN_DEFAULT IS NOT NULL AS has_default
    FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=BINARY %s ORDER BY TABLE_NAME, ORDINAL_POSITION"""
INDEXES = """SELECT TABLE_NAME AS tbl, INDEX_NAME AS idx, NON_UNIQUE AS non_unique, INDEX_TYPE AS kind,
    COLUMN_NAME AS col, SUB_PART AS prefix_length, CARDINALITY AS cardinality
    FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=BINARY %s ORDER BY TABLE_NAME, INDEX_NAME, SEQ_IN_INDEX"""
FOREIGN_KEYS = """SELECT k.TABLE_NAME AS tbl, k.CONSTRAINT_NAME AS fk, k.COLUMN_NAME AS col,
    k.REFERENCED_TABLE_SCHEMA AS parent_schema, k.REFERENCED_TABLE_NAME AS parent_table,
    k.REFERENCED_COLUMN_NAME AS parent_col, r.UPDATE_RULE AS on_update, r.DELETE_RULE AS on_delete
    FROM information_schema.KEY_COLUMN_USAGE k
    LEFT JOIN information_schema.REFERENTIAL_CONSTRAINTS r
    ON BINARY r.CONSTRAINT_SCHEMA=k.CONSTRAINT_SCHEMA AND BINARY r.CONSTRAINT_NAME=k.CONSTRAINT_NAME
    AND BINARY r.TABLE_NAME=k.TABLE_NAME
    WHERE k.TABLE_SCHEMA=BINARY %s AND k.REFERENCED_TABLE_NAME IS NOT NULL
    ORDER BY k.TABLE_NAME, k.CONSTRAINT_NAME, k.ORDINAL_POSITION"""
LOGIC = {
    "views": """SELECT TABLE_NAME AS obj, 'VIEW' AS kind, SECURITY_TYPE AS security_type,
        VIEW_DEFINITION AS body FROM information_schema.VIEWS WHERE TABLE_SCHEMA=BINARY %s ORDER BY TABLE_NAME""",
    "routines": """SELECT ROUTINE_NAME AS obj, ROUTINE_TYPE AS kind, SECURITY_TYPE AS security_type,
        SQL_DATA_ACCESS AS access_mode, ROUTINE_DEFINITION AS body
        FROM information_schema.ROUTINES WHERE ROUTINE_SCHEMA=BINARY %s ORDER BY ROUTINE_NAME""",
    "triggers": """SELECT TRIGGER_NAME AS obj, 'TRIGGER' AS kind, EVENT_OBJECT_TABLE AS tbl,
        EVENT_MANIPULATION AS operation, ACTION_TIMING AS timing, ACTION_STATEMENT AS body
        FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=BINARY %s ORDER BY TRIGGER_NAME""",
    "events": """SELECT EVENT_NAME AS obj, 'EVENT' AS kind, STATUS AS event_status, EVENT_TYPE AS schedule_type,
        INTERVAL_VALUE AS frequency, INTERVAL_FIELD AS units, EVENT_DEFINITION AS body
        FROM information_schema.EVENTS WHERE EVENT_SCHEMA=BINARY %s ORDER BY EVENT_NAME""",
}


def _rows(cur, sql: str, schema: str) -> list[dict]:
    cur.execute(sql, (schema,))
    return list(cur.fetchall())


def _logic(cur, schema: str, warnings: list[str]) -> list[dict]:
    result = []
    for group, query in LOGIC.items():
        try:
            rows = _rows(cur, query, schema)
        except pymysql.MySQLError as exc:
            if exc.args[0] not in (1044, 1142, 1227, 1370):
                raise
            warnings.append(f"{group}: access denied ({exc.args[0]}); coverage unknown.")
            continue
        for row in rows:
            body = row.pop("body") or ""
            row["definition_visible"] = bool(body)
            # Signals only: do not persist SQL, comments, literals or definers.
            code = re.sub(r"'(?:''|\\.|[^'\\])*'|\"[^\"]*\"|`[^`]*`|/\*.*?\*/|(?:-- |#)[^\n]*", " ", body, flags=re.S)
            row["signals"] = sorted(set(re.findall(
                r"\b(?:SELECT|JOIN|INSERT|UPDATE|DELETE|REPLACE|CALL|SIGNAL|IF|CASE|LOOP|CURSOR|PREPARE|COMMIT|ROLLBACK)\b",
                code.upper())))
            result.append(row)
    return result


def _quote(identifier: str) -> str:
    return "`" + identifier.replace("`", "``") + "`"


def _profile(cur, table: dict) -> dict:
    columns = [c["col"] for c in table["columns"]
               if not c["sensitive"] and c["dtype"] in PROFILE_TYPES and (c["max_bytes"] or 0) <= 1024
               and "GENERATED" not in c["extra"].upper()][:MAX_COLUMNS]
    if not columns:
        return {"skipped": "no eligible columns"}
    names = [_quote(c) for c in columns]
    parts = [f"COUNT({name}) AS n{i}, COUNT(DISTINCT {name}) AS d{i}" for i, name in enumerate(names)]
    source = f"{_quote(table['schema'])}.{_quote(table['tbl'])}"
    # LIMIT prevents merging the derived table. Only counts cross the connection.
    cur.execute(f"SELECT /*+ MAX_EXECUTION_TIME(5000) */ COUNT(*) AS sampled, {', '.join(parts)} "
                f"FROM (SELECT {', '.join(names)} FROM {source} LIMIT {MAX_ROWS}) AS bounded_sample")
    counts = cur.fetchone()
    return {"sampled": counts["sampled"], "columns": [
        {"col": col, "nulls": counts["sampled"] - counts[f"n{i}"], "distinct_non_null": counts[f"d{i}"]}
        for i, col in enumerate(columns)]}


def _inventory(cur, schema: str, tables: list[dict]) -> dict:
    by_name = {table["tbl"]: table for table in tables}
    warnings: list[str] = []
    for table in tables:
        table.update(schema=schema, columns=[], indexes=[], foreign_keys=[])
    for col in _rows(cur, COLUMNS, schema):
        col["sensitive"] = bool(SENSITIVE.search(col["col"]))
        by_name[col.pop("tbl")]["columns"].append(col)
    for query, group, key in ((INDEXES, "indexes", "idx"), (FOREIGN_KEYS, "foreign_keys", "fk")):
        grouped: dict = {}
        for row in _rows(cur, query, schema):
            name = row.pop("tbl")
            component = {"col": row.pop("col")}
            for field in ("prefix_length", "cardinality", "parent_col"):
                if field in row:
                    component[field] = row.pop(field)
            identity = (name, row[key])
            if identity not in grouped:
                grouped[identity] = dict(row, columns=[])
                by_name[name][group].append(grouped[identity])
            grouped[identity]["columns"].append(component)
    return {"schema": schema, "tables": tables, "logic": _logic(cur, schema, warnings), "warnings": warnings}


def collect(fields: dict, ca_file: Path | None, *, check: bool, profile: bool) -> dict:
    conn = connect(fields, ca_file)
    try:
        with conn.cursor() as cur:
            cur.execute("SET SESSION TRANSACTION READ ONLY")
            cur.execute("START TRANSACTION READ ONLY")
            cur.execute("SELECT VERSION() AS version, @@session.tx_read_only AS ro, DATABASE() AS selected_db")
            server = cur.fetchone()
            if server["ro"] != 1:
                raise AnalysisError("MySQL did not confirm read-only mode; stopped before discovery.")
            if not server["version"].startswith("5.7."):
                raise AnalysisError("This analyst requires MySQL 5.7 (target 5.7.39).")
            if fields.get("database"):
                selected = server["selected_db"]
                if not selected or selected.lower() in SYSTEM or selected.casefold() != fields["database"].casefold():
                    raise AnalysisError("Could not confirm the requested schema. Discovery stopped.")
                names = [selected]
            else:
                cur.execute("SELECT SCHEMA_NAME AS db_name FROM information_schema.SCHEMATA ORDER BY SCHEMA_NAME")
                names = [r["db_name"] for r in cur.fetchall() if r["db_name"].lower() not in SYSTEM]
            result = {"version": server["version"], "schemas": [], "profiling": profile}
            attempts = 0
            for schema in names:
                tables = _rows(cur, TABLES, schema)
                if check:
                    result["schemas"].append({"schema": schema, "tables": tables})
                    continue
                inventory = _inventory(cur, schema, tables)
                result["schemas"].append(inventory)
                if not tables:
                    inventory["warnings"].append("No tables visible; check grants with the DBA.")
                if profile:
                    for table in tables:
                        if table["kind"] != "BASE TABLE" or table["engine"] != "InnoDB":
                            table["profile"] = {"skipped": "not an InnoDB base table"}
                        elif attempts >= MAX_TABLES:
                            table["profile"] = {"skipped": "table budget reached"}
                        else:
                            try:
                                table["profile"] = _profile(cur, table)
                                attempts += int("sampled" in table["profile"])
                            except pymysql.MySQLError as exc:
                                if exc.args[0] not in (1142, 1143, 3024):
                                    raise
                                attempts += 1
                                table["profile"] = {"skipped": f"MySQL {exc.args[0]}: access denied or timeout"}
            if not any(s["tables"] for s in result["schemas"]):
                raise AnalysisError("No visible application tables or views. Check schema and SELECT grants.")
            return result
    except KeyError:
        raise AnalysisError("Inconsistent MySQL catalog; check server version and retry outside schema changes.") from None
    finally:
        try:
            conn.rollback()
        finally:
            conn.close()
