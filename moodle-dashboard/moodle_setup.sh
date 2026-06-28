#!/bin/bash
# ============================================================
# Moodle Plugin Installer & Token Generator
# ============================================================
# Installiert local_plugininfo auf einem Moodle-Server und
# generiert einen Webservice-Token via Moodle PHP CLI.
#
# Nutzung:
#   ./moodle_setup.sh --moodle-path /var/www/moodle/public --plugin-zip /tmp/local_plugininfo.zip
#   ./moodle_setup.sh --moodle-path /var/www/moodle/public --plugin-zip /tmp/local_plugininfo.zip --admin-user admin
#
# Voraussetzungen:
#   - SSH-Zugriff auf den Server
#   - PHP CLI verfügbar
#   - Moodle-Pfad bekannt
# ============================================================

set -euo pipefail

# ── Standardwerte ─────────────────────────────────────────
MOODLE_PATH=""
PLUGIN_ZIP=""
ADMIN_USER="admin"
PHP_BIN="$(which php 2>/dev/null || echo 'php')"
SERVICE_NAME="Moodle mobile web service"

# ── Argumente parsen ──────────────────────────────────────
while [[ $# -gt 0 ]]; do
  case "$1" in
    --moodle-path) MOODLE_PATH="$2"; shift 2 ;;
    --plugin-zip)  PLUGIN_ZIP="$2";  shift 2 ;;
    --admin-user)  ADMIN_USER="$2";  shift 2 ;;
    --php)         PHP_BIN="$2";     shift 2 ;;
    *) echo "Unbekannter Parameter: $1"; exit 1 ;;
  esac
done

# ── Validierung ───────────────────────────────────────────
if [[ -z "$MOODLE_PATH" ]]; then
  echo "FEHLER: --moodle-path ist erforderlich"
  echo "Beispiel: $0 --moodle-path /var/www/moodle/public --plugin-zip /tmp/local_plugininfo.zip"
  exit 1
fi

if [[ ! -f "$MOODLE_PATH/config.php" ]]; then
  echo "FEHLER: Kein gültiges Moodle-Verzeichnis: $MOODLE_PATH"
  exit 1
fi

echo "============================================"
echo "  Moodle Plugin Setup"
echo "  Pfad:  $MOODLE_PATH"
echo "  Admin: $ADMIN_USER"
echo "============================================"

# ── 1. Plugin installieren ────────────────────────────────
PLUGIN_DIR="$MOODLE_PATH/local/plugininfo"

if [[ -d "$PLUGIN_DIR" ]]; then
  echo ""
  echo "[1/4] Plugin bereits vorhanden – wird aktualisiert..."
  # Aktuelle Version prüfen
  CURRENT_VER=$(grep "version" "$PLUGIN_DIR/version.php" 2>/dev/null | grep -o '[0-9]\{10\}' | head -1 || echo "unbekannt")
  echo "      Aktuelle Version: $CURRENT_VER"
else
  echo ""
  echo "[1/4] Plugin wird installiert..."
fi

if [[ -n "$PLUGIN_ZIP" && -f "$PLUGIN_ZIP" ]]; then
  # Aus ZIP installieren
  TMPDIR=$(mktemp -d)
  unzip -q "$PLUGIN_ZIP" -d "$TMPDIR"
  
  # Ordner im ZIP finden (kann local_plugininfo/ sein)
  EXTRACTED=$(find "$TMPDIR" -maxdepth 1 -type d | tail -1)
  
  if [[ -d "$PLUGIN_DIR" ]]; then
    rm -rf "$PLUGIN_DIR"
  fi
  mkdir -p "$MOODLE_PATH/local"
  cp -r "$EXTRACTED" "$PLUGIN_DIR"
  rm -rf "$TMPDIR"
  echo "      Plugin-Dateien kopiert nach: $PLUGIN_DIR"
else
  if [[ -d "$PLUGIN_DIR" ]]; then
    echo "      Plugin-Verzeichnis vorhanden, überspringe Datei-Kopieren."
  else
    echo "FEHLER: --plugin-zip nicht angegeben oder Datei nicht gefunden."
    echo "        Gib --plugin-zip /pfad/zur/local_plugininfo.zip an."
    exit 1
  fi
fi

# ── 2. Moodle Upgrade ausführen ───────────────────────────
echo ""
echo "[2/4] Moodle Datenbank-Upgrade (Plugin registrieren)..."
"$PHP_BIN" "$MOODLE_PATH/admin/cli/upgrade.php" --non-interactive 2>&1 | tail -5
echo "      Upgrade abgeschlossen."

# ── 3. Webservice aktivieren ──────────────────────────────
echo ""
echo "[3/4] Webservices & REST-Protokoll aktivieren..."

"$PHP_BIN" -r "
define('CLI_SCRIPT', true);
require('$MOODLE_PATH/config.php');
set_config('enablewebservices', 1);
set_config('webserviceprotocols', 'rest');
echo 'Webservices aktiviert.' . PHP_EOL;
"

# REST-Protokoll aktivieren
"$PHP_BIN" -r "
define('CLI_SCRIPT', true);
require('$MOODLE_PATH/config.php');
\$enabled = get_config('core', 'webserviceprotocols');
if (strpos(\$enabled, 'rest') === false) {
    set_config('webserviceprotocols', trim(\$enabled . ',rest', ','));
    echo 'REST-Protokoll aktiviert.' . PHP_EOL;
} else {
    echo 'REST-Protokoll bereits aktiv.' . PHP_EOL;
}
"

# ── 4. Token generieren ───────────────────────────────────
echo ""
echo "[4/4] Webservice-Token generieren..."

TOKEN=$("$PHP_BIN" -r "
define('CLI_SCRIPT', true);
require('$MOODLE_PATH/config.php');

// Nutzer laden
\$user = \$DB->get_record('user', ['username' => '$ADMIN_USER', 'deleted' => 0]);
if (!\$user) {
    echo 'FEHLER: Nutzer \"$ADMIN_USER\" nicht gefunden.' . PHP_EOL;
    exit(1);
}

// Service laden
\$service = \$DB->get_record('external_services', ['shortname' => 'moodle_mobile_app']);
if (!\$service) {
    // Fallback: nach Name suchen
    \$service = \$DB->get_record_sql(
        \"SELECT * FROM {external_services} WHERE name LIKE ? LIMIT 1\",
        ['%mobile%']
    );
}
if (!\$service) {
    echo 'FEHLER: Moodle Mobile Web Service nicht gefunden.' . PHP_EOL;
    exit(1);
}

// Prüfen ob Token bereits existiert
\$existing = \$DB->get_record('external_tokens', [
    'userid' => \$user->id,
    'externalserviceid' => \$service->id,
    'tokentype' => EXTERNAL_TOKEN_PERMANENT,
]);
if (\$existing) {
    echo \$existing->token;
    exit(0);
}

// Neuen Token erstellen
\$token = external_generate_token(
    EXTERNAL_TOKEN_PERMANENT,
    \$service,
    \$user->id,
    context_system::instance()
);
echo \$token;
" 2>/dev/null)

if [[ -z "$TOKEN" || "$TOKEN" == FEHLER* ]]; then
  echo "FEHLER beim Token-Generieren: $TOKEN"
  exit 1
fi

# ── Ergebnis ──────────────────────────────────────────────
HOSTNAME=$(hostname -f 2>/dev/null || hostname)
SITEURL=$("$PHP_BIN" -r "
define('CLI_SCRIPT', true);
require('$MOODLE_PATH/config.php');
echo \$CFG->wwwroot;
" 2>/dev/null)

echo ""
echo "============================================"
echo "  FERTIG"
echo "============================================"
echo ""
echo "  URL:   $SITEURL"
echo "  Token: $TOKEN"
echo ""
echo "  Eintrag für instances.json:"
echo "  {"
echo "    \"name\": \"$HOSTNAME\","
echo "    \"url\":  \"$SITEURL\","
echo "    \"token\": \"$TOKEN\","
echo "    \"timeout\": 30"
echo "  }"
echo ""
