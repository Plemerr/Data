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
echo "[1/4] Pruefe Dateien ..."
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
echo "[2/4] Mache Dateien ausfuehrbar ..."
chmod +x "$YOLO_DIR/KIAssistenz.py"
chmod 755 "$DESKTOP/KIAssistenz.desktop"
echo "  chmod +x  $YOLO_DIR/KIAssistenz.py"
echo "  chmod 755 $DESKTOP/KIAssistenz.desktop"

# ── Schritt 3: Launcher trusten ─────────────────────────────
echo ""
echo "[3/4] Trust Launcher ..."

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

# ── Schritt 4: Autostart nach dem Hochfahren einrichten ──────
echo ""
echo "[4/4] Richte Autostart ein ..."

AUTOSTART_DIR="$HOME/.config/autostart"
mkdir -p "$AUTOSTART_DIR"

# Bevorzugt die mitgelieferte Autostart-Datei verwenden, sonst erzeugen
if [ -f "$YOLO_DIR/KIAssistenz-autostart.desktop" ]; then
    cp "$YOLO_DIR/KIAssistenz-autostart.desktop" "$AUTOSTART_DIR/KIAssistenz.desktop"
    echo "  Autostart-Datei kopiert nach: $AUTOSTART_DIR/KIAssistenz.desktop"
else
    cat > "$AUTOSTART_DIR/KIAssistenz.desktop" << EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=KIAssistenz
Comment=KI-Assistenz fuer Demenzerkrankte – Autostart
Exec=/usr/bin/python3 $YOLO_DIR/KIAssistenz.py
Path=$YOLO_DIR
Icon=$YOLO_DIR/kiassistenz_logo.png
Terminal=false
Categories=Utility;
StartupNotify=false
Hidden=false
X-GNOME-Autostart-enabled=true
EOF
    echo "  Autostart-Datei erzeugt: $AUTOSTART_DIR/KIAssistenz.desktop"
fi
chmod 644 "$AUTOSTART_DIR/KIAssistenz.desktop"

echo ""
echo "════════════════════════════════════════════════════════════"
echo "  Setup fertig!"
echo ""
echo "  Die App startet ab jetzt automatisch nach dem Hochfahren."
echo "  Voraussetzung: Automatische Anmeldung (Autologin) ist aktiv,"
echo "  sonst bleibt der Pi beim Passwort-/Login-Bildschirm stehen."
echo "  Autologin aktivieren:  sudo raspi-config nonint do_boot_behaviour B4"
echo ""
echo "  WICHTIG: Einmal neu starten:"
echo "      sudo reboot"
echo "════════════════════════════════════════════════════════════"
