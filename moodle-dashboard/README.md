# Moodle Plugin Dashboard – Installationsanleitung

Eigenständiges Web-Dashboard für die Plugin-Verwaltung mehrerer Moodle-Instanzen.
Kein Prometheus, kein Grafana – nur Python und eine SQLite-Datenbank.

---

## Voraussetzungen

- Python 3.9+
- Netzwerkzugang zu den Moodle-Instanzen
- Local Plugin `local_plugininfo` auf jeder Moodle-Instanz installiert

---

## Installation

```bash
# 1. Verzeichnis anlegen
mkdir -p /opt/moodle-dashboard
cd /opt/moodle-dashboard

# 2. Dateien kopieren (alle Dateien aus diesem Paket)
cp -r * /opt/moodle-dashboard/

# 3. Abhängigkeiten installieren
pip install -r requirements.txt --break-system-packages

# 4. Konfiguration anlegen
cp instances.example.json instances.json
nano instances.json   # echte URLs und Tokens eintragen
```

---

## Nutzung

### Daten sammeln

```bash
# Einmalig manuell
python3 moodle_plugin_collector.py \
  --config instances.json \
  --format none \
  --usage \
  --db moodle_plugins.db \
  --verbose

# Cronjob (täglich um 02:00)
0 2 * * * /usr/bin/python3 /opt/moodle-dashboard/moodle_plugin_collector.py \
  --config /opt/moodle-dashboard/instances.json \
  --format none \
  --usage \
  --db /opt/moodle-dashboard/moodle_plugins.db \
  >> /var/log/moodle-collector.log 2>&1
```

### Dashboard starten

```bash
# Lokal (nur lokaler Zugriff)
python3 app.py --db moodle_plugins.db

# Im Netzwerk erreichbar
python3 app.py --db moodle_plugins.db --host 0.0.0.0 --port 5000
```

Dashboard aufrufen: http://SERVER-IP:5000

---

## Als Systemd-Service betreiben

```bash
cat > /etc/systemd/system/moodle-dashboard.service << 'EOF'
[Unit]
Description=Moodle Plugin Dashboard
After=network.target

[Service]
User=www-data
WorkingDirectory=/opt/moodle-dashboard
ExecStart=/usr/bin/python3 app.py --db /opt/moodle-dashboard/moodle_plugins.db --host 0.0.0.0 --port 5000
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now moodle-dashboard
```

---

## Dashboard-Seiten

| Seite | URL | Beschreibung |
|-------|-----|--------------|
| Übersicht | / | Status aller Instanzen, Statistiken |
| Plugins | /plugins | Alle installierten Plugins mit Suche und Filter |
| Nutzung | /usage | Tatsächlich genutzte Aktivitäten, Formate, Fragetypen, Blöcke |
| Nicht genutzt | /unused | Installierte Plugins ohne Nutzung in Kursen |
| Vergleich | /compare | Versionsabweichungen zwischen Instanzen |

---

## Skalierung (270+ Instanzen)

Das Skript fragt alle Instanzen sequenziell ab. Bei 270 Instanzen mit
je ~500ms Antwortzeit dauert ein Lauf ~2-3 Minuten – für einen Cronjob
problemlos. Die SQLite-Datenbank skaliert bis mehrere GB ohne Probleme.

Falls parallele Abfragen gewünscht sind, kann `--workers N` hinzugefügt
werden (dann mit `concurrent.futures.ThreadPoolExecutor`).

---

## Verzeichnisstruktur

```
/opt/moodle-dashboard/
├── app.py                      ← Flask Web-App
├── database.py                 ← SQLite-Datenbankmodul  
├── moodle_plugin_collector.py  ← Collector-Skript
├── instances.json              ← Konfiguration (Tokens – nicht ins Repo!)
├── moodle_plugins.db           ← SQLite-Datenbank (wird automatisch erstellt)
├── requirements.txt            ← Python-Abhängigkeiten
└── templates/                  ← HTML-Templates
    ├── base.html
    ├── index.html
    ├── plugins.html
    ├── usage.html
    ├── unused.html
    └── compare.html
```
