#!/usr/bin/env python3
"""
Datenbankmodul für den Moodle Plugin Collector.
Verwaltet eine SQLite-Datenbank mit Plugin- und Nutzungsdaten.
"""

import sqlite3
import json
from datetime import datetime
from pathlib import Path


SCHEMA = """
CREATE TABLE IF NOT EXISTS instances (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    url         TEXT NOT NULL,
    status      TEXT NOT NULL,
    error       TEXT,
    plugin_count INTEGER DEFAULT 0,
    last_seen   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS plugins (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    instance_id INTEGER NOT NULL REFERENCES instances(id) ON DELETE CASCADE,
    component   TEXT NOT NULL,
    name        TEXT NOT NULL,
    type        TEXT NOT NULL,
    version     TEXT,
    release     TEXT,
    enabled     INTEGER,
    source      TEXT,
    path        TEXT,
    requires    TEXT,
    maturity    TEXT,
    last_seen   TEXT NOT NULL,
    UNIQUE(instance_id, component)
);

CREATE TABLE IF NOT EXISTS usage_stats (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    instance_id  INTEGER NOT NULL REFERENCES instances(id) ON DELETE CASCADE,
    category     TEXT NOT NULL,
    component    TEXT NOT NULL,
    name         TEXT NOT NULL,
    usage_count  INTEGER NOT NULL DEFAULT 0,
    last_seen    TEXT NOT NULL,
    UNIQUE(instance_id, category, component)
);

CREATE TABLE IF NOT EXISTS scrape_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    scraped_at  TEXT NOT NULL,
    instances_ok INTEGER DEFAULT 0,
    instances_err INTEGER DEFAULT 0,
    total_plugins INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_plugins_instance ON plugins(instance_id);
CREATE INDEX IF NOT EXISTS idx_plugins_component ON plugins(component);
CREATE INDEX IF NOT EXISTS idx_plugins_type ON plugins(type);
CREATE INDEX IF NOT EXISTS idx_usage_instance ON usage_stats(instance_id);
CREATE INDEX IF NOT EXISTS idx_usage_category ON usage_stats(category);
"""


class Database:
    def __init__(self, db_path: str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        return conn

    def _init(self):
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def save_results(self, data: dict) -> None:
        """Speichert alle Ergebnisse eines Collector-Laufs."""
        now = datetime.now().isoformat()
        ok_count = sum(1 for v in data.values() if v["status"] == "ok")
        err_count = len(data) - ok_count
        total_plugins = sum(v["plugin_count"] for v in data.values())

        with self._connect() as conn:
            # Scrape-Historie
            conn.execute(
                "INSERT INTO scrape_history (scraped_at, instances_ok, instances_err, total_plugins) VALUES (?, ?, ?, ?)",
                (now, ok_count, err_count, total_plugins)
            )

            for inst_name, inst_data in data.items():
                # Instanz upsert
                conn.execute("""
                    INSERT INTO instances (name, url, status, error, plugin_count, last_seen)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(name) DO UPDATE SET
                        url=excluded.url, status=excluded.status, error=excluded.error,
                        plugin_count=excluded.plugin_count, last_seen=excluded.last_seen
                """, (
                    inst_name, inst_data["url"], inst_data["status"],
                    inst_data.get("error"), inst_data["plugin_count"], now
                ))

                inst_id = conn.execute(
                    "SELECT id FROM instances WHERE name = ?", (inst_name,)
                ).fetchone()["id"]

                if inst_data["status"] != "ok":
                    continue

                # Plugins upsert
                for p in inst_data.get("plugins", []):
                    conn.execute("""
                        INSERT INTO plugins
                            (instance_id, component, name, type, version, release,
                             enabled, source, path, requires, maturity, last_seen)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(instance_id, component) DO UPDATE SET
                            name=excluded.name, type=excluded.type, version=excluded.version,
                            release=excluded.release, enabled=excluded.enabled,
                            source=excluded.source, path=excluded.path,
                            requires=excluded.requires, maturity=excluded.maturity,
                            last_seen=excluded.last_seen
                    """, (
                        inst_id, p["component"], p["name"], p["type"],
                        p.get("version"), p.get("release"), p.get("enabled"),
                        p.get("source"), p.get("path"), p.get("requires"),
                        p.get("maturity"), now
                    ))

                # Nutzungsdaten upsert
                usage = inst_data.get("usage", {})
                category_map = {
                    "activities":    "mod",
                    "formats":       "format",
                    "questiontypes": "qtype",
                    "blocks":        "block",
                    "filters":       "filter",
                }
                for cat_key, cat_name in category_map.items():
                    for item in usage.get(cat_key, []):
                        conn.execute("""
                            INSERT INTO usage_stats
                                (instance_id, category, component, name, usage_count, last_seen)
                            VALUES (?, ?, ?, ?, ?, ?)
                            ON CONFLICT(instance_id, category, component) DO UPDATE SET
                                name=excluded.name, usage_count=excluded.usage_count,
                                last_seen=excluded.last_seen
                        """, (
                            inst_id, cat_name, item["component"],
                            item["name"], item["usage_count"], now
                        ))

    # ── Abfragen ──────────────────────────────────────────────────────────

    def get_instances(self) -> list:
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM instances ORDER BY name"
            ).fetchall()]

    def get_instance(self, name: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM instances WHERE name = ?", (name,)
            ).fetchone()
            return dict(row) if row else None

    def get_plugins(self, instance_name: str = None, plugin_type: str = None,
                    source: str = None, search: str = None,
                    enabled: str = None) -> list:
        sql = """
            SELECT p.*, i.name as instance_name, i.url as instance_url
            FROM plugins p
            JOIN instances i ON i.id = p.instance_id
            WHERE 1=1
        """
        params = []
        if instance_name:
            sql += " AND i.name = ?"
            params.append(instance_name)
        if plugin_type:
            sql += " AND p.type = ?"
            params.append(plugin_type)
        if source:
            sql += " AND p.source = ?"
            params.append(source)
        if search:
            sql += " AND (p.component LIKE ? OR p.name LIKE ?)"
            params += [f"%{search}%", f"%{search}%"]
        if enabled == "true":
            sql += " AND p.enabled = 1"
        elif enabled == "false":
            sql += " AND p.enabled = 0"
        sql += " ORDER BY p.component"
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

    def get_usage(self, instance_name: str = None, category: str = None) -> list:
        sql = """
            SELECT u.*, i.name as instance_name
            FROM usage_stats u
            JOIN instances i ON i.id = u.instance_id
            WHERE 1=1
        """
        params = []
        if instance_name:
            sql += " AND i.name = ?"
            params.append(instance_name)
        if category:
            sql += " AND u.category = ?"
            params.append(category)
        sql += " ORDER BY u.usage_count DESC, u.component"
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

    def get_unused_plugins(self, instance_name: str = None, plugin_type: str = None) -> list:
        """Gibt installierte Plugins zurück die keine Nutzung haben."""
        type_to_category = {
            "mod":    "mod",
            "format": "format",
            "qtype":  "qtype",
            "block":  "block",
            "filter": "filter",
        }
        results = []
        types = [plugin_type] if plugin_type else list(type_to_category.keys())

        with self._connect() as conn:
            for ptype in types:
                cat = type_to_category.get(ptype)
                if not cat:
                    continue
                sql = """
                    SELECT p.component, p.name, p.type, p.version, p.source,
                           p.enabled, i.name as instance_name
                    FROM plugins p
                    JOIN instances i ON i.id = p.instance_id
                    WHERE p.type = ?
                    AND NOT EXISTS (
                        SELECT 1 FROM usage_stats u
                        WHERE u.instance_id = p.instance_id
                        AND u.category = ?
                        AND u.component = p.component
                    )
                """
                params = [ptype, cat]
                if instance_name:
                    sql += " AND i.name = ?"
                    params.append(instance_name)
                sql += " ORDER BY p.component"
                results.extend([dict(r) for r in conn.execute(sql, params).fetchall()])
        return results

    def get_diverging_plugins(self) -> list:
        """Gibt Plugins zurück die zwischen Instanzen abweichen."""
        sql = """
            SELECT component, COUNT(DISTINCT version) as version_count,
                   COUNT(DISTINCT instance_id) as instance_count,
                   GROUP_CONCAT(DISTINCT version) as versions
            FROM plugins
            GROUP BY component
            HAVING version_count > 1 OR instance_count < (SELECT COUNT(*) FROM instances WHERE status='ok')
            ORDER BY component
        """
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(sql).fetchall()]

    def get_plugin_types(self) -> list:
        with self._connect() as conn:
            return [r[0] for r in conn.execute(
                "SELECT DISTINCT type FROM plugins ORDER BY type"
            ).fetchall()]

    def get_stats(self) -> dict:
        with self._connect() as conn:
            instances = conn.execute("SELECT COUNT(*) FROM instances").fetchone()[0]
            ok = conn.execute("SELECT COUNT(*) FROM instances WHERE status='ok'").fetchone()[0]
            plugins = conn.execute("SELECT COUNT(DISTINCT component) FROM plugins").fetchone()[0]
            third_party = conn.execute("SELECT COUNT(*) FROM plugins WHERE source='extension'").fetchone()[0]
            diverging = len(self.get_diverging_plugins())
            last_scrape = conn.execute(
                "SELECT scraped_at FROM scrape_history ORDER BY id DESC LIMIT 1"
            ).fetchone()
            return {
                "instances_total": instances,
                "instances_ok": ok,
                "unique_plugins": plugins,
                "third_party": third_party,
                "diverging": diverging,
                "last_scrape": last_scrape[0] if last_scrape else None,
            }
