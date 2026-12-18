"""Accept connection strings as data, never as arbitrary driver options."""
import re
import ssl
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

import pymysql

from . import AnalysisError

SYSTEM = {"information_schema", "performance_schema", "mysql", "sys", "ndbinfo"}
ALIASES = {
    "server": "host", "host": "host", "port": "port", "database": "database",
    "initialcatalog": "database", "uid": "user", "user": "user", "userid": "user",
    "username": "user", "password": "password", "pwd": "password",
}
TLS_OPTIONS = {
    "sslmode": {"verifyidentity", "verifyfull", "verifyca", "required"},
    "usessl": {"true"}, "requiressl": {"true"}, "verifyservercertificate": {"true"},
    "charset": {"utf8", "utf8mb4"}, "characterencoding": {"utf8", "utf8mb4"},
}


def _windows_pairs(text: str):
    while text.strip():
        key, sep, text = text.partition("=")
        if not sep or ";" in key:
            raise ValueError
        text = text.lstrip()
        if text.startswith(("'", '"')):
            quote = text[0]
            pattern = rf"{quote}((?:[^{quote}]|{quote}{quote})*){quote}\s*(?:;|$)"
            match = re.match(pattern, text)
            if not match:
                raise ValueError
            value = match[1].replace(quote * 2, quote)
            text = text[match.end():]
        else:
            value, _, text = text.partition(";")
            value = value.strip()
        yield key, value


def parse_connection(text: str) -> dict:
    try:
        text = text.strip()
        if any(ord(c) < 32 for c in text):
            raise ValueError
        if text.lower().startswith(("mysql://", "jdbc:mysql://")):
            if re.search(r"%(?![0-9a-fA-F]{2})", text) or "#" in text:
                raise ValueError
            url = urlsplit(text[5:] if text.lower().startswith("jdbc:") else text)
            if not url.hostname or "/" in url.path[1:]:
                raise ValueError
            pairs = [("host", url.hostname)]
            if url.port is not None:
                pairs.append(("port", str(url.port)))
            for key, value in (("user", url.username), ("password", url.password), ("database", url.path[1:] or None)):
                if value is not None:
                    pairs.append((key, unquote(value, errors="strict")))
            pairs.extend(parse_qsl(url.query, keep_blank_values=True, strict_parsing=True, errors="strict"))
        else:
            pairs = list(_windows_pairs(text))
        fields: dict = {}
        for key, value in pairs:
            key = key.lower().replace(" ", "")
            if key in TLS_OPTIONS and re.sub("[-_]", "", value.lower()) in TLS_OPTIONS[key]:
                continue
            name = ALIASES[key]
            if name in fields or "\0" in value:
                raise ValueError
            fields[name] = value
        if not all(fields.get(key) for key in ("host", "user", "password")):
            raise ValueError
        fields["port"] = int(fields.get("port", 3306))
        if not 1 <= fields["port"] <= 65535 or fields.get("database", "").lower() in SYSTEM:
            raise ValueError
        if not fields.get("database"):
            fields.pop("database", None)
        return fields
    except (KeyError, ValueError):
        raise AnalysisError("Invalid MySQL connection string. Check host, user, password, port, schema and supported TLS options.") from None


def connect(fields: dict, ca_file: Path | None):
    context = ssl.create_default_context(cafile=ca_file)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return pymysql.connect(**fields, ssl=context, charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
                           autocommit=True, local_infile=False, connect_timeout=10, read_timeout=35, write_timeout=10)
