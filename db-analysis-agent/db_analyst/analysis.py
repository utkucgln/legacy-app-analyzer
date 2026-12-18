"""Deterministic evidence and an allowlisted, identifier-free projection for AI."""
import re
from collections import Counter

from .catalog import PROFILE_TYPES

TYPES = PROFILE_TYPES | {"text", "mediumtext", "tinytext", "longtext", "binary", "varbinary", "blob",
                         "mediumblob", "tinyblob", "longblob", "json", "geometry"}
DOMAINS = {"customer", "user", "account", "order", "product", "payment", "invoice", "transaction",
           "audit", "log", "setting", "config", "lookup", "role", "permission", "status", "history"}


def assess(inventory: dict) -> list[dict]:
    findings = []

    def flag(ref: str, severity: str, evidence: str, action: str):
        findings.append(dict(ref=ref, severity=severity, evidence=evidence, action=action))

    flag("Server", "High", "MySQL 5.7 is past community support.",
         "Confirm extended support and rehearse an upgrade on a restored copy, including SQL mode and collation checks.")
    for n, schema in enumerate(inventory["schemas"], 1):
        schema["id"] = f"S{n}"
        for i, obj in enumerate(schema["logic"], 1):
            obj["id"] = f"S{n}L{i}"
            if not obj["definition_visible"]:
                flag(obj["id"], "Review", "Definition not visible.", "Request a DBA review; absence of signals is not evidence of no logic.")
            if obj.get("security_type") == "DEFINER":
                flag(obj["id"], "Review", "Definer execution context.", "Validate target ownership and least-privilege execution.")
            if set(obj["signals"]) & {"INSERT", "UPDATE", "DELETE", "REPLACE", "CALL", "PREPARE", "SIGNAL"}:
                flag(obj["id"], "High", "Possible embedded rules or side effects: " + ", ".join(obj["signals"]),
                     "Trace callers and cover rules, failure behaviour and transaction boundaries with parity tests.")
        for i, table in enumerate(schema["tables"], 1):
            ref = table["id"] = f"S{n}T{i}"
            if not table["columns"]:
                flag(ref, "Review", "No visible columns.", "Confirm metadata visibility with the DBA.")
            if table["kind"] != "BASE TABLE":
                continue
            if not any(idx["idx"] == "PRIMARY" for idx in table["indexes"]):
                flag(ref, "High", "No visible primary key.", "Validate a stable unique key before incremental migration or replication.")
            if table["engine"] != "InnoDB":
                flag(ref, "High", f"Engine: {table['engine']}.", "Review locking, transaction and recovery semantics before conversion.")
            if not (table["collation_name"] or "").startswith("utf8mb4_"):
                flag(ref, "Review", "Table default is not known to be utf8mb4.", "Test character conversion, sort order and unique-key collisions.")
            sensitive = [c["col"] for c in table["columns"] if c["sensitive"]]
            if sensitive:
                flag(ref, "Review", "Potential sensitive fields (name heuristic): " + ", ".join(sensitive),
                     "Confirm classification, retention and masking requirements with the data owner.")
            seen = {}
            for idx in table["indexes"]:
                signature = (idx["kind"], idx["non_unique"], tuple((c["col"], c["prefix_length"]) for c in idx["columns"]))
                if signature in seen:
                    flag(ref, "Review", f"Matching index signatures: {seen[signature]}, {idx['idx']}.",
                         "Compare workload plans and constraint ownership before consolidating.")
                seen[signature] = idx["idx"]
            for fk in table["foreign_keys"]:
                if "CASCADE" in (fk["on_delete"], fk["on_update"]):
                    flag(ref, "Review", f"Cascading relationship: {fk['fk']}.", "Include parent/child changes in migration tests.")
            for col in table.get("profile", {}).get("columns", []):
                if col["nulls"] and col["nulls"] == table["profile"]["sampled"]:
                    flag(ref, "Review", f"{col['col']}: all sampled rows are NULL.", "Validate historical use; the sample is not representative.")
    return findings


def model_facts(inventory: dict) -> list[dict]:
    tables = [t for s in inventory["schemas"] for t in s["tables"]]
    ids = {(t["schema"], t["tbl"]): t["id"] for t in tables}
    facts = []
    for table in tables:
        cols = table["columns"]
        types = Counter(c["dtype"] if c["dtype"] in TYPES else "other" for c in cols)
        words = re.findall("[a-z]+", table["tbl"].lower())
        parents = [ids.get((f["parent_schema"], f["parent_table"]), "external") for f in table["foreign_keys"]]
        facts.append({
            "id": table["id"], "view": table["kind"] == "VIEW", "innodb": table["engine"] == "InnoDB",
            "name_hints": sorted({w.removesuffix("s") for w in words} & DOMAINS),
            "utf8mb4": (table["collation_name"] or "").startswith("utf8mb4_"),
            "types": dict(types), "nullable": sum(c["nullable"] == "YES" for c in cols),
            "possible_sensitive": sum(c["sensitive"] for c in cols),
            "primary_key": any(i["idx"] == "PRIMARY" for i in table["indexes"]),
            "indexes": len(table["indexes"]), "unique_indexes": sum(not i["non_unique"] for i in table["indexes"]),
            "parent_count": len(parents), "first_parents": parents[:20],
            "estimated_rows": table["estimated_rows"], "data_bytes": table["data_bytes"], "index_bytes": table["index_bytes"],
        })
    for schema in inventory["schemas"]:
        for obj in schema["logic"]:
            facts.append({"id": obj["id"], "kind": obj["kind"], "definition_visible": obj["definition_visible"],
                          "signals": obj["signals"], "definer_context": obj.get("security_type") == "DEFINER",
                          "table": ids.get((schema["schema"], obj.get("tbl", obj["obj"]))) if obj["kind"] in ("TRIGGER", "VIEW") else None})
    return facts
