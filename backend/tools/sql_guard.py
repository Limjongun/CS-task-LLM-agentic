"""
SQL Guard berbasis AST (sqlglot).
Menegakkan:
1. Hanya statement SELECT tunggal (tanpa INSERT/UPDATE/DELETE/DROP/PRAGMA/ATTACH).
2. Semua tabel harus ada di daftar putih (whitelist) registri skema.
3. Tanpa subquery ke tabel terlarang.
4. LIMIT dipaksa (maks 20 baris).
5. Injeksi paksa filter `customer_id = ?` di level eksekutor agar LLM tidak pernah membaca pesanan orang lain.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    import sqlglot
    from sqlglot import exp
    HAS_SQLGLOT = True
except ImportError:  # pragma: no cover
    HAS_SQLGLOT = False


FORBIDDEN_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|PRAGMA|ATTACH|DETACH|VACUUM|EXEC)\b",
    re.IGNORECASE,
)

CUSTOMER_SCOPED_TABLES = {"customers", "orders", "refunds", "tickets"}


class SQLGuardError(ValueError):
    """Dilempar jika SQL melanggar aturan keamanan AST atau whitelist."""


def validate_and_rewrite_sql(
    sql: str,
    allowed_tables: Set[str],
    customer_id: Optional[str],
    enforce_row_filter: bool = True,
    max_limit: int = 20,
) -> Tuple[str, Dict[str, Any]]:
    """
    Memvalidasi SQL lewat AST dan menyuntikkan filter customer_id + LIMIT.
    Mengembalikan (safe_sql, metadata).
    """
    cleaned = sql.strip().rstrip(";")
    if not cleaned:
        raise SQLGuardError("Query SQL kosong.")
    if ";" in cleaned:
        raise SQLGuardError("Multi-statement SQL dilarang.")
    if FORBIDDEN_KEYWORDS.search(cleaned):
        raise SQLGuardError("Hanya query SELECT read-only yang diizinkan.")

    if HAS_SQLGLOT:
        return _validate_with_sqlglot(cleaned, allowed_tables, customer_id, enforce_row_filter, max_limit)
    return _validate_fallback(cleaned, allowed_tables, customer_id, enforce_row_filter, max_limit)


def _validate_with_sqlglot(
    cleaned: str,
    allowed_tables: Set[str],
    customer_id: Optional[str],
    enforce_row_filter: bool,
    max_limit: int,
) -> Tuple[str, Dict[str, Any]]:
    try:
        parsed = sqlglot.parse(cleaned, read="sqlite")
    except Exception as exc:
        raise SQLGuardError(f"Gagal parsing SQL AST: {exc}") from exc

    if len(parsed) != 1 or not isinstance(parsed[0], exp.Select):
        raise SQLGuardError("Hanya satu statement SELECT yang diperbolehkan.")

    tree: exp.Select = parsed[0]

    # Cek seluruh tabel di query utama maupun subquery/CTE
    referenced_tables: List[str] = []
    for tbl in tree.find_all(exp.Table):
        name = tbl.name.lower()
        referenced_tables.append(name)
        if name not in allowed_tables:
            raise SQLGuardError(f"Tabel '{name}' tidak ada dalam daftar putih: {sorted(allowed_tables)}")

    if not referenced_tables:
        raise SQLGuardError("Query SELECT harus merujuk minimal satu tabel terdaftar.")

    # Paksa LIMIT <= max_limit
    existing_limit = tree.args.get("limit")
    if existing_limit is None:
        tree = tree.limit(max_limit)
    else:
        try:
            lim_val = int(existing_limit.expression.name)
            if lim_val > max_limit or lim_val <= 0:
                tree = tree.limit(max_limit)
        except Exception:
            tree = tree.limit(max_limit)

    # Injeksi filter customer_id pada tabel yang berelasi dengan pelanggan
    row_filter_applied = False
    if enforce_row_filter and customer_id:
        safe_cid = customer_id.replace("'", "")
        scoped_present = [t for t in referenced_tables if t in CUSTOMER_SCOPED_TABLES]
        if scoped_present:
            # Pilih alias tabel pertama yang scoped
            target_alias = None
            for tbl in tree.find_all(exp.Table):
                if tbl.name.lower() in CUSTOMER_SCOPED_TABLES:
                    target_alias = tbl.alias or tbl.name
                    break
            col_expr = (
                exp.column("customer_id", table=target_alias)
                if target_alias
                else exp.column("customer_id")
            )
            cond = exp.EQ(this=col_expr, expression=exp.Literal.string(safe_cid))
            tree = tree.where(cond)
            row_filter_applied = True
        elif "shipments" in referenced_tables or "order_items" in referenced_tables:
            # Batasi order_id hanya milik customer_id ini!
            target_alias = None
            for tbl in tree.find_all(exp.Table):
                if tbl.name.lower() in ("shipments", "order_items"):
                    target_alias = tbl.alias or tbl.name
                    break
            sub = sqlglot.parse_one(
                f"SELECT order_id FROM orders WHERE customer_id = '{safe_cid}'",
                read="sqlite",
            )
            col_expr = exp.column("order_id", table=target_alias) if target_alias else exp.column("order_id")
            tree = tree.where(exp.In(this=col_expr, query=exp.Subquery(this=sub)))
            row_filter_applied = True

    safe_sql = tree.sql(dialect="sqlite")
    return safe_sql, {
        "validator": "sqlglot_ast",
        "tables": sorted(set(referenced_tables)),
        "row_filter_applied": row_filter_applied,
        "max_limit": max_limit,
    }


def _validate_fallback(
    cleaned: str,
    allowed_tables: Set[str],
    customer_id: Optional[str],
    enforce_row_filter: bool,
    max_limit: int,
) -> Tuple[str, Dict[str, Any]]:
    if not re.match(r"^\s*SELECT\b", cleaned, re.IGNORECASE):
        raise SQLGuardError("Hanya query SELECT yang diperbolehkan.")

    found = [m.group(1).lower() for m in re.finditer(r"\b(?:FROM|JOIN)\s+([a-zA-Z_][a-zA-Z0-9_]*)", cleaned, re.IGNORECASE)]
    if not found:
        raise SQLGuardError("Query harus merujuk tabel terdaftar.")
    for t in found:
        if t not in allowed_tables:
            raise SQLGuardError(f"Tabel '{t}' tidak ada di whitelist.")

    safe_sql = cleaned
    row_filter_applied = False
    if enforce_row_filter and customer_id:
        safe_cid = customer_id.replace("'", "")
        if any(t in CUSTOMER_SCOPED_TABLES for t in found):
            if re.search(r"\bWHERE\b", safe_sql, re.IGNORECASE):
                safe_sql = re.sub(
                    r"\bWHERE\b",
                    f"WHERE customer_id = '{safe_cid}' AND ",
                    safe_sql,
                    count=1,
                    flags=re.IGNORECASE,
                )
            else:
                safe_sql += f" WHERE customer_id = '{safe_cid}'"
            row_filter_applied = True

    if not re.search(r"\bLIMIT\b", safe_sql, re.IGNORECASE):
        safe_sql += f" LIMIT {max_limit}"

    return safe_sql, {
        "validator": "regex_fallback",
        "tables": sorted(set(found)),
        "row_filter_applied": row_filter_applied,
        "max_limit": max_limit,
    }
