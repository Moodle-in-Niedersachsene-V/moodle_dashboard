#!/usr/bin/env python3
"""
Moodle Plugin Dashboard – Flask Web-App
=======================================
Startet ein Web-Dashboard für die Moodle Plugin Datenbank.

Nutzung:
    python app.py --db moodle_plugins.db
    python app.py --db moodle_plugins.db --host 0.0.0.0 --port 5000
"""

import argparse
import json
from flask import Flask, render_template, request, jsonify, g
from database import Database

app = Flask(__name__)
DB_PATH = "moodle_plugins.db"


def get_db() -> Database:
    if "db" not in g:
        g.db = Database(DB_PATH)
    return g.db


# ── Routen ────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    db = get_db()
    stats = db.get_stats()
    instances = db.get_instances()
    return render_template("index.html", stats=stats, instances=instances)


@app.route("/plugins")
def plugins():
    db = get_db()
    instance = request.args.get("instance")
    plugin_type = request.args.get("type")
    source = request.args.get("source")
    search = request.args.get("search")
    enabled = request.args.get("enabled")

    plugins = db.get_plugins(
        instance_name=instance, plugin_type=plugin_type,
        source=source, search=search, enabled=enabled
    )
    instances = db.get_instances()
    types = db.get_plugin_types()
    return render_template("plugins.html", plugins=plugins, instances=instances,
                           types=types, filters=request.args)


@app.route("/usage")
def usage():
    db = get_db()
    instance = request.args.get("instance")
    category = request.args.get("category")

    usage_data = db.get_usage(instance_name=instance, category=category)
    instances = db.get_instances()

    # Gruppieren nach Kategorie
    grouped = {}
    for item in usage_data:
        cat = item["category"]
        if cat not in grouped:
            grouped[cat] = []
        grouped[cat].append(item)

    cat_labels = {
        "mod": "Aktivitäten", "format": "Kursformate",
        "qtype": "Fragetypen", "block": "Blöcke", "filter": "Filter"
    }
    return render_template("usage.html", grouped=grouped, instances=instances,
                           cat_labels=cat_labels, filters=request.args)


@app.route("/unused")
def unused():
    db = get_db()
    instance = request.args.get("instance")
    plugin_type = request.args.get("type")

    unused = db.get_unused_plugins(instance_name=instance, plugin_type=plugin_type)
    instances = db.get_instances()

    # Gruppieren nach Typ
    grouped = {}
    for item in unused:
        t = item["type"]
        if t not in grouped:
            grouped[t] = []
        grouped[t].append(item)

    type_labels = {
        "mod": "Aktivitäten", "format": "Kursformate",
        "qtype": "Fragetypen", "block": "Blöcke", "filter": "Filter"
    }
    return render_template("unused.html", grouped=grouped, instances=instances,
                           type_labels=type_labels, filters=request.args)


@app.route("/compare")
def compare():
    db = get_db()
    diverging = db.get_diverging_plugins()
    instances = [i for i in db.get_instances() if i["status"] == "ok"]

    # Versionen pro Instanz für jedes abweichende Plugin
    plugin_matrix = []
    for d in diverging:
        comp = d["component"]
        row = {"component": comp, "versions": {}}
        for inst in instances:
            plugins = db.get_plugins(instance_name=inst["name"], search=comp)
            match = next((p for p in plugins if p["component"] == comp), None)
            row["versions"][inst["name"]] = match["version"] if match else None
        plugin_matrix.append(row)

    return render_template("compare.html", plugin_matrix=plugin_matrix,
                           instances=instances, total=len(diverging))


@app.route("/api/stats")
def api_stats():
    return jsonify(get_db().get_stats())


@app.route("/api/plugins")
def api_plugins():
    db = get_db()
    plugins = db.get_plugins(
        instance_name=request.args.get("instance"),
        plugin_type=request.args.get("type"),
        source=request.args.get("source"),
        search=request.args.get("search"),
    )
    return jsonify(plugins)


# ── Start ──────────────────────────────────────────────────────────────────

def main():
    global DB_PATH
    parser = argparse.ArgumentParser(description="Moodle Plugin Dashboard")
    parser.add_argument("--db",   default="moodle_plugins.db", help="Pfad zur SQLite-Datenbank")
    parser.add_argument("--host", default="127.0.0.1", help="Host (Standard: 127.0.0.1)")
    parser.add_argument("--port", default=5000, type=int, help="Port (Standard: 5000)")
    parser.add_argument("--debug", action="store_true", help="Debug-Modus")
    args = parser.parse_args()

    DB_PATH = args.db
    print(f"Moodle Plugin Dashboard")
    print(f"Datenbank: {args.db}")
    print(f"URL: http://{args.host}:{args.port}")
    app.run(host=args.host, port=args.port, debug=args.debug)


if __name__ == "__main__":
    main()
