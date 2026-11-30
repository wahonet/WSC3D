# -*- coding: utf-8 -*-
"""SQLite 轻量迁移：create_all 不会修改已存在的表，这里用 ALTER 为旧库补列。

每条规则：(表名, 列名, DDL)。幂等，可反复执行。
补列之后运行少量数据迁移（DATA_FIXES），同样幂等。
"""
from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from sqlalchemy import Engine, text

log = logging.getLogger("stonelab.migrate")

RULES: list[tuple[str, str, str]] = [
    ("stones", "carving", "VARCHAR(128) DEFAULT ''"),
    ("annotations", "desc_start", "INTEGER"),
    ("annotations", "desc_end", "INTEGER"),
    ("annotations", "desc_text", "TEXT DEFAULT ''"),
    ("annotations", "desc_source", "VARCHAR(32) DEFAULT 'description'"),
    ("annotations", "updated_at", "DATETIME"),
    # 结构树（阶段 1）
    ("annotations", "parent_id", "INTEGER"),
    ("annotations", "level", "VARCHAR(16) DEFAULT ''"),
    ("annotations", "category", "VARCHAR(32) DEFAULT ''"),
    ("annotations", "seq", "INTEGER"),
    ("annotations", "review_status", "VARCHAR(16) DEFAULT 'reviewed'"),
    ("annotations", "quality", "VARCHAR(8) DEFAULT ''"),
    ("annotations", "geometry_intent", "VARCHAR(24) DEFAULT ''"),
    ("annotations", "semantics", "JSON"),
    # 数字主键可能在删除后复用，研究引用需另外核对来源的持久身份。
    ("documents", "reference_identity", "VARCHAR(32)"),
    ("doc_pages", "reference_identity", "VARCHAR(32)"),
    ("segments", "reference_identity", "VARCHAR(32)"),
    ("figures", "reference_identity", "VARCHAR(32)"),
    ("annotation_references", "document_identity", "VARCHAR(32)"),
    ("annotation_references", "page_identity", "VARCHAR(32)"),
    ("annotation_references", "source_identity", "VARCHAR(32)"),
]

# (键, 说明, SQL)：每条只执行一次（记录在 schema_fixes 表），之后人工修改不会被重复覆盖
DATA_FIXES: list[tuple[str, str, str]] = [
    ("2026-09-structure-candidates", "历史机器候选标为 candidate",
     "UPDATE annotations SET review_status='candidate' "
     "WHERE tool='segment' AND note LIKE 'machine_proposal%' "
     "AND (desc_text IS NULL OR desc_text='')"),
    ("2026-09-annotation-references", "将既有单条释文关联迁移为引用",
     "INSERT INTO annotation_references "
     "(annotation_id, kind, desc_source, desc_start, desc_end, text, figure_label, created_at) "
     "SELECT a.id, 'description', COALESCE(a.desc_source, 'description'), a.desc_start, a.desc_end, "
     "a.desc_text, '', CURRENT_TIMESTAMP FROM annotations a "
     "WHERE a.desc_start IS NOT NULL AND a.desc_end IS NOT NULL AND COALESCE(a.desc_text, '') != '' "
     "AND NOT EXISTS (SELECT 1 FROM annotation_references r WHERE r.annotation_id=a.id "
     "AND r.kind='description' AND r.desc_source=COALESCE(a.desc_source, 'description') "
     "AND r.desc_start=a.desc_start AND r.desc_end=a.desc_end AND r.text=a.desc_text)"),
]

# 无条件的空值兜底：只碰 NULL，重复执行无副作用
NULL_FIXES: list[str] = [
    "UPDATE annotations SET semantics='{}' WHERE semantics IS NULL",
    "UPDATE annotations SET review_status='reviewed' WHERE review_status IS NULL OR review_status=''",
    "UPDATE annotations SET level='' WHERE level IS NULL",
    "UPDATE annotations SET category='' WHERE category IS NULL",
    "UPDATE annotations SET quality='' WHERE quality IS NULL",
    "UPDATE annotations SET geometry_intent='' WHERE geometry_intent IS NULL",
]


# 统一平台（2026-09-11 之后）新增的列：无论是否为合并库都需要补齐。
UNIFIED_RULES: list[tuple[str, str, str]] = [
    ("annotation_references", "excerpts", "JSON DEFAULT '[]'"),
    ("annotation_knowledge_links", "reference_ids", "JSON DEFAULT '[]'"),
    ("documents", "collection", "VARCHAR(16) DEFAULT 'core'"),   # 文献中心：core 核心10本 / extension 扩展库
    ("documents", "book_id", "VARCHAR(64) DEFAULT ''"),          # 扩展库文献对应的 extension_books.id
]


# 统一库的版本化迁移：(编号, 说明, [SQL, ...])。每条只执行一次，记录在 unified_migrations 表，
# 执行前自动备份数据库到 data/backups/pre-migrate-*.db。统一库上新的结构或数据修改一律写在这里。
# 上面的 RULES / DATA_FIXES / NULL_FIXES 只用于把 2026-09 之前的旧研究库升级到统一结构，已冻结：
# 写在那里的修改不会在统一库执行，启动时会在日志中告警。
UNIFIED_STEPS: list[tuple[str, str, list[str]]] = []
KEEP_BACKUPS = 3   # 迁移前备份只保留最近几份；交接与人工备份不受影响


def _missing_columns(conn, rules: list[tuple[str, str, str]]) -> list[str]:
    cols: dict[str, set[str]] = {}
    missing = []
    for table, col, _ in rules:
        if table not in cols:
            cols[table] = {r[1] for r in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()}
        if cols[table] and col not in cols[table]:
            missing.append(f"{table}.{col}")
    return missing


def _table_exists(conn, name: str) -> bool:
    return conn.execute(text("SELECT 1 FROM sqlite_master WHERE name=:n"), {"n": name}).first() is not None


def backup_database(engine: Engine, reason: str) -> Path | None:
    """Copy the database (WAL-safe) before a migration changes it; in-memory databases are skipped."""
    database = engine.url.database
    if not database or database == ":memory:" or not Path(database).is_file():
        return None
    source = Path(database)
    folder = source.parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"pre-migrate-{datetime.now():%Y%m%d-%H%M%S}.db"
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)
    for old in sorted(folder.glob("pre-migrate-*.db"))[:-KEEP_BACKUPS]:
        old.unlink(missing_ok=True)
    log.warning("迁移前已备份数据库（%s）：%s", reason, target)
    return target


def _add_columns(conn, rules: list[tuple[str, str, str]]) -> list[str]:
    applied: list[str] = []
    cols_cache: dict[str, set[str]] = {}
    for table, col, ddl in rules:
        if table not in cols_cache:
            rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            cols_cache[table] = {r[1] for r in rows}
        if not cols_cache[table] or col in cols_cache[table]:
            continue
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}"))
        cols_cache[table].add(col)
        applied.append(f"{table}.{col}")
    return applied


def _pending(engine: Engine) -> tuple[bool, list[str], list[tuple[str, str, list[str]]]]:
    """Read-only look ahead: is this a unified DB, what will change, which steps are due."""
    with engine.connect() as conn:
        unified = _table_exists(conn, "unified_migrations")
        changes = _missing_columns(conn, UNIFIED_RULES)
        if unified:
            done = {r[0] for r in conn.execute(text("SELECT id FROM unified_migrations")).fetchall()}
            steps = [step for step in UNIFIED_STEPS if step[0] not in done]
            fixes = {r[0] for r in conn.execute(text("SELECT key FROM schema_fixes")).fetchall()} if _table_exists(conn, "schema_fixes") else set()
            ignored = _missing_columns(conn, RULES) + [key for key, _, _ in DATA_FIXES if key not in fixes]
            if ignored:
                log.warning("以下旧库迁移规则不会在统一库执行，请改写到 migrations.UNIFIED_STEPS：%s", ", ".join(ignored))
            return True, changes + [key for key, _, _ in steps], steps
        fixes = {r[0] for r in conn.execute(text("SELECT key FROM schema_fixes")).fetchall()} if _table_exists(conn, "schema_fixes") else set()
        changes += _missing_columns(conn, RULES) + [key for key, _, _ in DATA_FIXES if key not in fixes]
        if not _table_exists(conn, "segments_fts"):
            changes.append("segments_fts")
        return False, changes, []


def migrate(engine: Engine) -> list[str]:
    unified, changes, steps = _pending(engine)
    if changes:
        backup_database(engine, "、".join(changes)[:200])
    with engine.begin() as connection:
        added = _add_columns(connection, UNIFIED_RULES)
        if added:
            connection.execute(text("UPDATE documents SET collection='core' WHERE collection IS NULL OR collection=''"))
            connection.execute(text("UPDATE documents SET book_id='' WHERE book_id IS NULL"))
            log.info("migrated: %s", ", ".join(added))
        if unified:
            for action in ("INSERT", "UPDATE"):
                connection.execute(text(f"CREATE TRIGGER IF NOT EXISTS catalogue_identity_{action.lower()} BEFORE {action} ON stones "
                                        "WHEN NEW.id != NEW.code OR length(NEW.id) != 4 OR NEW.id NOT GLOB '武[0-9][0-9][0-9]' "
                                        "BEGIN SELECT RAISE(ABORT,'文物必须使用唯一馆藏编号'); END"))
            # Steps share the transaction: a failing step leaves the database exactly as before.
            for key, description, statements in steps:
                rows = sum(max(connection.execute(text(sql)).rowcount, 0) for sql in statements)
                connection.execute(text("INSERT INTO unified_migrations (id, applied_at, report) VALUES (:id, :at, :report)"),
                                   {"id": key, "at": datetime.now().isoformat(),
                                    "report": json.dumps({"description": description, "rows": rows}, ensure_ascii=False)})
                added.append(f"{description} x{rows}")
                log.info("unified migration %s: %s x%s", key, description, rows)
            return added
    # 除应用启动的 create_all 外，也支持单独调用迁移入口。
    from .models import AnnotationReference
    AnnotationReference.__table__.create(engine, checkfirst=True)
    applied: list[str] = list(added)
    with engine.connect() as conn:
        applied.extend(_add_columns(conn, RULES))

        # 文段全文检索（FTS5 trigram：两字以上子串即可命中；内容与 segments 表由服务代码同步）
        for table in ("documents", "doc_pages", "segments", "figures"):
            conn.execute(text(f"UPDATE {table} SET reference_identity=lower(hex(randomblob(16))) "
                              "WHERE reference_identity IS NULL OR reference_identity=''"))
        # 不用现存数字 ID 给历史引用补身份：来源可能早已删除且 ID 已复用。
        # 无身份的引用仍保留快照，序列化时标记来源不可验证。
        conn.execute(text(
            "CREATE VIRTUAL TABLE IF NOT EXISTS segments_fts USING fts5("
            "text, segment_id UNINDEXED, document_id UNINDEXED, page_no UNINDEXED, tokenize='trigram')"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS schema_fixes (key VARCHAR(64) PRIMARY KEY, applied_at DATETIME)"))
        done = {r[0] for r in conn.execute(text("SELECT key FROM schema_fixes")).fetchall()}
        for key, desc, sql in DATA_FIXES:
            if key in done:
                continue
            n = conn.execute(text(sql)).rowcount
            conn.execute(text("INSERT INTO schema_fixes (key, applied_at) VALUES (:k, CURRENT_TIMESTAMP)"), {"k": key})
            applied.append(f"{desc} x{n}")
        for sql in NULL_FIXES:
            conn.execute(text(sql))
        conn.commit()
    if applied:
        log.info("migrated: %s", ", ".join(applied))
    return applied
