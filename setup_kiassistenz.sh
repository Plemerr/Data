#!/bin/bash
# ════════════════════════════════════════════════════════════
#  KIAssistenz – Setup-Skript
#  Praktikum Mikroelektronik (E2613) SoSe 2026 – HTW Saar
# ════════════════════════════════════════════════════════════

set -e
YOLO_DIR="/home/projekt/yolo"
DESKTOP="$HOME/Desktop"

echo "=== KIAssistenz Setup ==="
echo "Username:    $USER"
echo "Yolo-Ordner: $YOLO_DIR"
echo "Desktop:     $DESKTOP"
echo ""

# ── Schritt 1: Dateien prüfen ───────────────────────────────
echo "[1/3] Pruefe Dateien ..."
MISSING=0

for FILE in "KIAssistenz.py" "kiassistenz_logo.png"; do
    if [ ! -f "$YOLO_DIR/$FILE" ]; then
        echo "  FEHLT: $YOLO_DIR/$FILE"
        MISSING=1
    else
        echo "  ok: $YOLO_DIR/$FILE"
    fi
done

if [ ! -f "$DESKTOP/KIAssistenz.desktop" ]; then
    echo "  FEHLT: $DESKTOP/KIAssistenz.desktop"
    MISSING=1
else
    echo "  ok: $DESKTOP/KIAssistenz.desktop"
fi

if [ $MISSING -eq 1 ]; then
    echo ""
    echo "Abbruch: Bitte zuerst alle Dateien an den richtigen Ort kopieren."
    exit 1
fi

# ── Schritt 2: Dateien ausfuehrbar machen ───────────────────
echo ""
echo "[2/3] Mache Dateien ausfuehrbar ..."
chmod +x "$YOLO_DIR/KIAssistenz.py"
chmod 755 "$DESKTOP/KIAssistenz.desktop"
echo "  chmod +x  $YOLO_DIR/KIAssistenz.py"
echo "  chmod 755 $DESKTOP/KIAssistenz.desktop"

# ── Schritt 3: Launcher trusten ─────────────────────────────
echo ""
echo "[3/3] Trust Launcher ..."

# Methode A: gio (GNOME)
if command -v gio > /dev/null 2>&1; then
    gio set "$DESKTOP/KIAssistenz.desktop" metadata::trusted true 2>/dev/null || true
    echo "  via gio getrustet"
fi

# Methode B: PCManFM quick_exec aktivieren (alle moeglichen Pfade)
PCMANFM_FOUND=0
for CONF in \
    "$HOME/.config/pcmanfm/LXDE-pi/pcmanfm.conf" \
    "$HOME/.config/pcmanfm/LXDE/pcmanfm.conf" \
    "$HOME/.config/pcmanfm/default/pcmanfm.conf"
do
    if [ -f "$CONF" ]; then
        if grep -q "quick_exec" "$CONF"; then
            sed -i 's/quick_exec=0/quick_exec=1/' "$CONF"
        else
            sed -i '/\[config\]/a quick_exec=1' "$CONF"
        fi
        echo "  PCManFM quick_exec aktiviert in: $CONF"
        PCMANFM_FOUND=1
    fi
done

# Falls keine Config existiert: anlegen
if [ $PCMANFM_FOUND -eq 0 ]; then
    NEW_CONF_DIR="$HOME/.config/pcmanfm/LXDE-pi"
    mkdir -p "$NEW_CONF_DIR"
    cat > "$NEW_CONF_DIR/pcmanfm.conf" << 'EOF'
[config]
quick_exec=1
EOF
    echo "  PCManFM config neu angelegt: $NEW_CONF_DIR/pcmanfm.conf"
fi

echo ""
echo "════════════════════════════════════════════════════════════"
echo "  Setup fertig!"
echo ""
echo "  WICHTIG: Einmal neu starten oder ab- und anmelden,"
echo "  damit PCManFM die neue Einstellung uebernimmt:"
echo "      sudo reboot"
echo ""
echo "  Danach: Doppelklick auf das KIAssistenz-Icon."
echo "════════════════════════════════════════════════════════════"
