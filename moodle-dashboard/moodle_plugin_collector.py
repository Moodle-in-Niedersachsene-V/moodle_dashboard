#!/usr/bin/env python3
"""
Moodle Plugin Collector
=======================
Liest installierte Plugins und deren tatsächliche Nutzung aus mehreren
Moodle-Instanzen via REST API aus (Local Plugin: local_plugininfo).

Nutzung:
    python moodle_plugin_collector.py --config instances.json
    python moodle_plugin_collector.py --config instances.json --usage
    python moodle_plugin_collector.py --config instances.json --prometheus
    python moodle_plugin_collector.py --config instances.json --prometheus --prom-dir /var/lib/node_exporter/textfile_collector
"""

import argparse
import csv
import json
import sys
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime
from pathlib import Path


# ──────────────────────────────────────────────
# Moodle API
# ──────────────────────────────────────────────

def _call_api(base_url: str, token: str, wsfunction: str, timeout: int = 30):
    """Führt einen Moodle REST API Aufruf durch."""
    endpoint = f"{base_url.rstrip('/')}/webservice/rest/server.php"
    params = urllib.parse.urlencode({
        "wstoken": token,
        "wsfunction": wsfunction,
        "moodlewsrestformat": "json",
    })
    url = f"{endpoint}?{params}"

    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            data = json.loads(resp.read().decode())
    except urllib.error.URLError as exc:
        raise ConnectionError(f"Verbindungsfehler zu {base_url}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Ungültige JSON-Antwort von {base_url}") from exc

    if isinstance(data, dict) and "exception" in data:
        raise PermissionError(
            f"Moodle-Fehler bei {base_url}: {data.get('message', data['exception'])}"
        )
    return data


def fetch_plugins(base_url: str, token: str, timeout: int = 30) -> list[dict]:
    """Ruft alle installierten Plugins einer Moodle-Instanz ab."""
    data = _call_api(base_url, token, "local_plugininfo_get_plugins", timeout)
    plugins = data.get("plugins", []) if isinstance(data, dict) else data
    return [_normalize_plugin(p) for p in plugins]


def fetch_usage(base_url: str, token: str, timeout: int = 30) -> dict:
    """Ruft die tatsächliche Plugin-Nutzung in Kursen ab."""
    data = _call_api(base_url, token, "local_plugininfo_get_usage", timeout)
    return data if isinstance(data, dict) else {}


def _normalize_plugin(raw: dict) -> dict:
    """Vereinheitlicht ein Plugin-Objekt aus der API-Antwort."""
    return {
        "component":   raw.get("component", ""),
        "name":        raw.get("name", ""),
        "type":        raw.get("type", ""),
        "version":     str(raw.get("version", "")),
        "release":     raw.get("release", ""),
        "enabled":     raw.get("enabled", None),
        "path":        raw.get("pluginpath", raw.get("path", "")),
        "requires":    str(raw.get("requires", "")),
        "maturity":    raw.get("maturity", ""),
        "source":      raw.get("source", ""),
    }


# ──────────────────────────────────────────────
# Konfiguration laden
# ──────────────────────────────────────────────

def load_config(config_path: str) -> list[dict]:
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Konfigurationsdatei nicht gefunden: {config_path}")
    with open(path, encoding="utf-8") as f:
        config = json.load(f)
    if not isinstance(config, list) or not config:
        raise ValueError("Konfigurationsdatei muss eine nicht-leere JSON-Liste sein.")
    for i, inst in enumerate(config):
        for key in ("name", "url", "token"):
            if key not in inst:
                raise ValueError(f"Eintrag {i} fehlt Pflichtfeld '{key}'.")
    return config


# ──────────────────────────────────────────────
# Verarbeitung & Ausgabe
# ──────────────────────────────────────────────

def collect_all(instances: list[dict], include_usage: bool = False, verbose: bool = False) -> dict:
    """Sammelt Plugin-Daten (und optional Nutzungsdaten) von allen Instanzen."""
    results = {}
    for inst in instances:
        name = inst["name"]
        url  = inst["url"]
        to   = inst.get("timeout", 30)
        if verbose:
            print(f"  → Abfrage: {name} ({url}) …", end=" ", flush=True)
        try:
            plugins = fetch_plugins(url, inst["token"], timeout=to)
            entry = {
                "url": url, "status": "ok",
                "plugins": plugins, "plugin_count": len(plugins),
            }
            if include_usage:
                entry["usage"] = fetch_usage(url, inst["token"], timeout=to)
            results[name] = entry
            if verbose:
                cnt = f"{len(plugins)} Plugins"
                if include_usage:
                    u = entry.get("usage", {})
                    cnt += f", {sum(x['usage_count'] for x in u.get('activities', []))} Aktivitäten"
                print(f"✓  {cnt}")
        except Exception as exc:
            results[name] = {"url": url, "status": "error", "error": str(exc),
                             "plugins": [], "plugin_count": 0, "usage": {}}
            if verbose:
                print(f"✗  FEHLER: {exc}")
    return results


def save_json(data: dict, output_path: str) -> str:
    path = Path(output_path).with_suffix(".json")
    payload = {"generated_at": datetime.now().isoformat(), "instances": data}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return str(path)


def save_csv(data: dict, output_path: str) -> str:
    path = Path(output_path).with_suffix(".csv")
    fieldnames = ["instance", "instance_url", "component", "name", "type",
                  "version", "release", "enabled", "source", "maturity", "requires", "path"]
    rows = []
    for inst_name, inst_data in data.items():
        for plugin in inst_data.get("plugins", []):
            rows.append({"instance": inst_name, "instance_url": inst_data.get("url", ""),
                         **{k: plugin.get(k, "") for k in fieldnames[2:]}})
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return str(path)


def save_usage_csv(data: dict, output_path: str) -> str:
    """Speichert die Nutzungsstatistiken als CSV."""
    path = Path(output_path + "_usage").with_suffix(".csv")
    fieldnames = ["instance", "category", "component", "name", "usage_count"]
    rows = []
    category_map = {
        "activities":    "Aktivität",
        "formats":       "Kursformat",
        "questiontypes": "Fragetyp",
        "blocks":        "Block",
        "filters":       "Filter",
    }
    for inst_name, inst_data in data.items():
        usage = inst_data.get("usage", {})
        for cat, label in category_map.items():
            for item in usage.get(cat, []):
                rows.append({
                    "instance":    inst_name,
                    "category":    label,
                    "component":   item.get("component", ""),
                    "name":        item.get("name", ""),
                    "usage_count": item.get("usage_count", 0),
                })
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return str(path)


def print_usage(data: dict) -> None:
    """Gibt Nutzungsstatistiken auf der Konsole aus."""
    category_map = {
        "activities":    "Aktivitäten",
        "formats":       "Kursformate",
        "questiontypes": "Fragetypen",
        "blocks":        "Blöcke",
        "filters":       "Filter",
    }
    for inst_name, inst_data in data.items():
        if inst_data["status"] != "ok":
            continue
        usage = inst_data.get("usage", {})
        if not usage:
            continue
        print(f"\n{'═'*60}")
        print(f"  {inst_name}")
        print(f"{'═'*60}")
        for cat, label in category_map.items():
            items = usage.get(cat, [])
            if not items:
                continue
            print(f"\n  {label}:")
            for item in items:
                print(f"    {item['component']:<40} {item['usage_count']:>5}x")


def print_comparison(data: dict) -> None:
    all_components: dict[str, dict[str, str]] = {}
    instances = list(data.keys())
    for inst_name, inst_data in data.items():
        for plugin in inst_data.get("plugins", []):
            comp = plugin["component"]
            if comp not in all_components:
                all_components[comp] = {}
            all_components[comp][inst_name] = plugin.get("version", "–")
    diverging = {
        comp: versions for comp, versions in all_components.items()
        if len(versions) < len(instances) or len(set(versions.values())) > 1
    }
    print(f"\n{'═'*70}")
    print(f"  PLUGIN-VERGLEICH  ({len(diverging)} abweichende / {len(all_components)} gesamt)")
    print(f"{'═'*70}")
    header = f"{'Plugin':<45}" + "".join(f"{n[:12]:<14}" for n in instances)
    print(header)
    print("─" * max(70, len(header)))
    for comp in sorted(diverging):
        row = f"{comp:<45}"
        for inst in instances:
            v = diverging[comp].get(inst, "FEHLT")
            row += f"{v:<14}"
        print(row)
    print(f"\n  ✓ In allen Instanzen identisch: {len(all_components) - len(diverging)} Plugins\n")


# ──────────────────────────────────────────────
# Prometheus Textfile Exporter
# ──────────────────────────────────────────────

def _prom_label(value: str) -> str:
    return value.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n')


def save_prometheus(data: dict, prom_dir: str) -> str:
    path = Path(prom_dir) / "moodle_plugins.prom"
    ts   = datetime.now().timestamp()
    lines = [
        "# HELP moodle_instance_up Erreichbarkeit der Moodle-Instanz (1=OK, 0=Fehler)",
        "# TYPE moodle_instance_up gauge",
    ]
    for inst_name, inst_data in data.items():
        lbl = f'instance="{_prom_label(inst_name)}",url="{_prom_label(inst_data["url"])}"'
        lines.append(f"moodle_instance_up{{{lbl}}} {1 if inst_data['status'] == 'ok' else 0}")

    lines += ["# HELP moodle_plugins_total Gesamtanzahl installierter Plugins",
              "# TYPE moodle_plugins_total gauge"]
    for inst_name, inst_data in data.items():
        lbl = f'instance="{_prom_label(inst_name)}",url="{_prom_label(inst_data["url"])}"'
        lines.append(f"moodle_plugins_total{{{lbl}}} {inst_data['plugin_count']}")

    lines += ["# HELP moodle_plugins_third_party_total Anzahl Drittanbieter-Plugins",
              "# TYPE moodle_plugins_third_party_total gauge"]
    for inst_name, inst_data in data.items():
        lbl = f'instance="{_prom_label(inst_name)}",url="{_prom_label(inst_data["url"])}"'
        ext = sum(1 for p in inst_data.get("plugins", []) if p.get("source") == "extension")
        lines.append(f"moodle_plugins_third_party_total{{{lbl}}} {ext}")

    lines += ["# HELP moodle_plugins_disabled_total Anzahl deaktivierter Plugins",
              "# TYPE moodle_plugins_disabled_total gauge"]
    for inst_name, inst_data in data.items():
        lbl = f'instance="{_prom_label(inst_name)}",url="{_prom_label(inst_data["url"])}"'
        dis = sum(1 for p in inst_data.get("plugins", []) if p.get("enabled") is False or p.get("enabled") == 0)
        lines.append(f"moodle_plugins_disabled_total{{{lbl}}} {dis}")

    lines += ["# HELP moodle_plugin_version Plugin-Version als Label (Wert immer 1)",
              "# TYPE moodle_plugin_version gauge"]
    for inst_name, inst_data in data.items():
        for plugin in inst_data.get("plugins", []):
            lbl = (f'instance="{_prom_label(inst_name)}",'
                   f'component="{_prom_label(plugin["component"])}",'
                   f'type="{_prom_label(plugin["type"])}",'
                   f'version="{_prom_label(plugin["version"])}",'
                   f'source="{_prom_label(plugin.get("source",""))}"')
            lines.append(f"moodle_plugin_version{{{lbl}}} 1")

    # Nutzungsmetriken
    category_map = {
        "activities":    ("moodle_activity_usage", "Aktivitäts-Nutzung in Kursen"),
        "formats":       ("moodle_format_usage",   "Kursformat-Nutzung"),
        "questiontypes": ("moodle_qtype_usage",    "Fragetyp-Nutzung"),
        "blocks":        ("moodle_block_usage",    "Block-Nutzung"),
        "filters":       ("moodle_filter_usage",   "Filter-Nutzung"),
    }
    for cat, (metric, help_text) in category_map.items():
        lines += [f"# HELP {metric} {help_text}", f"# TYPE {metric} gauge"]
        for inst_name, inst_data in data.items():
            usage = inst_data.get("usage", {})
            for item in usage.get(cat, []):
                lbl = (f'instance="{_prom_label(inst_name)}",'
                       f'component="{_prom_label(item["component"])}",'
                       f'name="{_prom_label(item["name"])}"')
                lines.append(f"{metric}{{{lbl}}} {item['usage_count']}")

    # Abweichungen
    all_comp: dict[str, dict[str, str]] = {}
    ok_inst = [n for n in data if data[n]["status"] == "ok"]
    for n in ok_inst:
        for p in data[n].get("plugins", []):
            c = p["component"]
            if c not in all_comp:
                all_comp[c] = {}
            all_comp[c][n] = p["version"]
    diverging = sum(
        1 for v in all_comp.values()
        if len(v) < len(ok_inst) or len(set(v.values())) > 1
    )
    lines += ["# HELP moodle_plugin_divergence_total Plugins mit abweichenden Versionen",
              "# TYPE moodle_plugin_divergence_total gauge",
              f"moodle_plugin_divergence_total {diverging}"]

    lines += ["# HELP moodle_scrape_timestamp_seconds Unix-Zeitstempel des letzten Scrapes",
              "# TYPE moodle_scrape_timestamp_seconds gauge",
              f"moodle_scrape_timestamp_seconds {ts:.0f}"]

    tmp = path.with_suffix(".prom.tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.rename(path)
    return str(path)


# ──────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Moodle Plugin Collector – installierte und genutzte Plugins aus mehreren Instanzen.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("--config",     required=True, help="Pfad zur instances.json")
    p.add_argument("--output",     default="moodle_plugins_report",
                   help="Ausgabe-Dateiname ohne Endung")
    p.add_argument("--format",     choices=["json", "csv", "both", "none"], default="both",
                   help="Ausgabeformat (Standard: both)")
    p.add_argument("--usage",      action="store_true",
                   help="Tatsächliche Plugin-Nutzung in Kursen abfragen")
    p.add_argument("--compare",    action="store_true",
                   help="Vergleichstabelle mit abweichenden Plugins")
    p.add_argument("--prometheus", action="store_true",
                   help="Schreibt .prom-Datei für Prometheus Textfile Collector")
    p.add_argument("--prom-dir",   default="/var/lib/node_exporter/textfile_collector",
                   help="Zielverzeichnis für die .prom-Datei")
    p.add_argument("--db",         default=None, help="Pfad zur SQLite-Datenbank (optional)")
    p.add_argument("--verbose",    "-v", action="store_true", help="Ausführliche Ausgabe")
    return p


def main() -> int:
    parser = build_parser()
    args   = parser.parse_args()

    print("Moodle Plugin Collector")
    print(f"Konfiguration: {args.config}")

    try:
        instances = load_config(args.config)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(f"FEHLER beim Laden der Konfiguration: {exc}", file=sys.stderr)
        return 1

    print(f"Instanzen: {len(instances)}")
    if args.verbose:
        for inst in instances:
            print(f"  • {inst['name']} – {inst['url']}")
    print()

    data = collect_all(instances, include_usage=args.usage or args.prometheus, verbose=args.verbose)

    ok    = sum(1 for v in data.values() if v["status"] == "ok")
    err   = len(data) - ok
    total = sum(v["plugin_count"] for v in data.values())
    print(f"\nErgebnis: {ok} OK / {err} Fehler / {total} Plugins gesamt")

    for name, inst_data in data.items():
        if inst_data["status"] == "error":
            print(f"  ✗ {name}: {inst_data['error']}", file=sys.stderr)

    saved = []
    if args.format in ("json", "both"):
        saved.append(save_json(data, args.output))
    if args.format in ("csv", "both"):
        saved.append(save_csv(data, args.output))
        if args.usage:
            saved.append(save_usage_csv(data, args.output))
    if saved:
        print(f"\nGespeichert:")
        for s in saved:
            print(f"  → {s}")

    if args.prometheus:
        try:
            p = save_prometheus(data, args.prom_dir)
            print(f"  → Prometheus: {p}")
        except Exception as exc:
            print(f"FEHLER beim Schreiben der .prom-Datei: {exc}", file=sys.stderr)
            return 1

    if args.usage:
        print_usage(data)

    if args.db:
        try:
            p = save_database(data, args.db)
            print(f"  → Datenbank: {p}")
        except Exception as exc:
            print(f"FEHLER beim Schreiben der Datenbank: {exc}", file=sys.stderr)
            return 1

    if args.compare and len(data) > 1:
        print_comparison(data)

    return 0 if err == 0 else 2


if __name__ == "__main__":
    sys.exit(main())


# ── SQLite Integration (wird nur genutzt wenn --db angegeben) ─────────────

def save_database(data: dict, db_path: str) -> str:
    """Speichert Ergebnisse in SQLite-Datenbank."""
    try:
        from database import Database
    except ImportError:
        raise ImportError("database.py nicht gefunden – muss im gleichen Verzeichnis liegen.")
    db = Database(db_path)
    db.save_results(data)
    return db_path
