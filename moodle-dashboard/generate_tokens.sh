#!/bin/bash
# ============================================================
# Moodle Token Generator
# Erzeugt API-Tokens auf mehreren Moodle-Servern per SSH
# und gibt eine fertige instances.json aus.
#
# Nutzung:
#   chmod +x generate_tokens.sh
#   ./generate_tokens.sh
#   ./generate_tokens.sh --output instances.json
# ============================================================

set -euo pipefail

OUTPUT_FILE="${1:-}"
RESULTS=()

# ── Farben ────────────────────────────────────────────────────
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

# ── Instanzen konfigurieren ───────────────────────────────────
# Format: "name|ssh_host|ssh_user|moodle_path|moodle_url"
INSTANCES=(
  "mood53|mood53.moodle-ni.de|root|/var/www/moodle/public|https://mood53.moodle-ni.de"
  "moodle-ni|moodle-ni.de|root|/var/www/moodle/public|https://moodle-ni.de"
  # Weitere Instanzen hier eintragen:
  # "name|ssh-host|ssh-user|moodle-pfad|url"
)

TOKEN_NAME="Plugin Statistik"
SERVICE_NAME="moodle_mobile_app"   # interner Servicename

# ── PHP-Snippet das den Token erzeugt ────────────────────────
read -r -d '' PHP_SCRIPT << 'EOF' || true
<?php
define('CLI_SCRIPT', true);
require_once($argv[1] . '/config.php');
require_once($CFG->libdir . '/externallib.php');

$moodlepath = $argv[1];
$tokenname  = $argv[2];
$servicename = $argv[3];

// Admin-Nutzer holen
$admin = get_admin();
if (!$admin) {
    fwrite(STDERR, "ERROR: Kein Admin-Nutzer gefunden\n");
    exit(1);
}

// Service-ID holen
$service = $DB->get_record('external_services', ['shortname' => $servicename], '*');
if (!$service) {
    // Fallback: nach Name suchen
    $service = $DB->get_record('external_services', ['name' => 'Moodle mobile web service'], '*');
}
if (!$service) {
    fwrite(STDERR, "ERROR: Service '$servicename' nicht gefunden\n");
    exit(1);
}

// Prüfen ob Token bereits existiert
$existing = $DB->get_record('external_tokens', [
    'userid'        => $admin->id,
    'externalserviceid' => $service->id,
    'name'          => $tokenname,
]);

if ($existing) {
    echo $existing->token;
    exit(0);
}

// Neuen Token erzeugen
$token = external_generate_token(
    EXTERNAL_TOKEN_PERMANENT,
    $service->id,
    $admin->id,
    context_system::instance(),
    0,   // kein Ablaufdatum
    ''   // keine IP-Beschränkung
);

// Token benennen
$DB->set_field('external_tokens', 'name', $tokenname, ['token' => $token]);

echo $token;
EOF

# ── Hauptlogik ────────────────────────────────────────────────
echo "Moodle Token Generator"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""

for entry in "${INSTANCES[@]}"; do
    IFS='|' read -r name ssh_host ssh_user moodle_path moodle_url <<< "$entry"

    echo -n "  → $name ($ssh_host) … "

    # PHP-Script auf den Server übertragen und ausführen
    TOKEN=$(ssh -o StrictHostKeyChecking=no -o ConnectTimeout=10 \
        "${ssh_user}@${ssh_host}" \
        "php /dev/stdin '${moodle_path}' '${TOKEN_NAME}' '${SERVICE_NAME}'" \
        <<< "$PHP_SCRIPT" 2>/tmp/moodle_token_err_${name}) || true

    if [ -z "$TOKEN" ] || [ ${#TOKEN} -lt 20 ]; then
        ERR=$(cat /tmp/moodle_token_err_${name} 2>/dev/null || echo "Unbekannter Fehler")
        echo -e "${RED}✗ FEHLER${NC}"
        echo "    $ERR"
        RESULTS+=("{\"name\": \"$name\", \"url\": \"$moodle_url\", \"token\": \"ERROR\", \"timeout\": 30}")
    else
        echo -e "${GREEN}✓ Token: ${TOKEN:0:8}…${NC}"
        RESULTS+=("{\"name\": \"$name\", \"url\": \"$moodle_url\", \"token\": \"$TOKEN\", \"timeout\": 30}")
    fi
done

echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# ── JSON ausgeben ──────────────────────────────────────────────
JSON="[\n"
for i in "${!RESULTS[@]}"; do
    JSON+="  ${RESULTS[$i]}"
    if [ $i -lt $((${#RESULTS[@]} - 1)) ]; then
        JSON+=","
    fi
    JSON+="\n"
done
JSON+="]"

if [ -n "$OUTPUT_FILE" ]; then
    printf "$JSON" > "$OUTPUT_FILE"
    echo -e "${GREEN}instances.json gespeichert: $OUTPUT_FILE${NC}"
else
    echo ""
    echo "instances.json:"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    printf "$JSON"
    echo ""
    echo ""
    echo -e "${YELLOW}Tipp: ./generate_tokens.sh --output instances.json${NC}"
fi
