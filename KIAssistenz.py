#!/usr/bin/env python3
"""
KIAssistenz für Demenzerkrankte
Praktikum Mikroelektronik (E2613) – SoSe 2026
HTW Saar – Gruppe 1
"""

import tkinter as tk
from tkinter import font as tkfont
from tkinter import simpledialog, messagebox
from PIL import Image, ImageTk, ImageDraw, ImageFont
import threading
import os
import json
import datetime
import random
import time

# Für Option B: Falls ein I2C-Akku-Board genutzt wird (z.B. SMBus)
try:
    import smbus
    I2C_AVAILABLE = True
except ImportError:
    I2C_AVAILABLE = False

# ── Physischer Taster (Arcade-Button ARC BUTTON MC GN an GPIO17) ──
# Schließer (NO) zwischen GPIO17 und GND, interner Pull-up, kein externer
# Widerstand. Siehe Projektbericht Abschnitt 5. Läuft das Programm nicht
# auf einem Raspberry Pi (z.B. Entwicklungsrechner), bleibt der Taster
# einfach inaktiv und die Bildschirm-Bedienung funktioniert weiter.
GPIO_AVAILABLE = False
try:
    from gpiozero import Button as GPIOButton
    GPIO_AVAILABLE = True
except Exception:
    pass

# ── Kamera-Backend ──────────────────────────────────────────
CAMERA_BACKEND = None
try:
    from picamera2 import Picamera2
    CAMERA_BACKEND = "picamera2"
except ImportError:
    pass
if CAMERA_BACKEND is None:
    try:
        import cv2
        CAMERA_BACKEND = "opencv"
    except ImportError:
        pass

# ── Gesichtserkennung ───────────────────────────────────────
RECOGNITION_AVAILABLE = False
try:
    import face_recognition
    import numpy as np
    RECOGNITION_AVAILABLE = True
except ImportError:
    pass

# ── Objekterkennung (YOLO) ──────────────────────────────────
YOLO_AVAILABLE = False
try:
    from ultralytics import YOLO
    YOLO_AVAILABLE = True
except ImportError:
    pass


class State:
    SLEEP = "SLEEP"
    READY = "READY"
    CAPTURING = "CAPTURING"
    RESULT = "RESULT"
    SAVE_CHOOSE = "SAVE_CHOOSE"
    LIVE = "LIVE"            # Kontinuierliche Live-Erkennung im Videobild

LIVE_INTERVAL_MS = 50       # Anzeige-Takt der Live-Erkennung (~20 fps)

SLEEP_TIMEOUT_MS = 30_000

# Physischer Taster
TASTER_PIN = 17           # GPIO17 (BCM-Nummerierung)
TASTER_BOUNCE_S = 0.08    # Software-Entprellung, vgl. Testskript
DOUBLE_PRESS_MS = 450     # Zeitfenster für Doppeldruck (= Doppeltipp am Display)
# Wartezeit bis ein Einzeldruck als Einzeltipp gilt. MUSS >= DOUBLE_PRESS_MS
# sein, sonst löst der erste Druck die Aufnahme aus, bevor der zweite Druck
# (für die Live-Erkennung) überhaupt erkannt werden kann.
SINGLE_CLICK_MS = 450
TASTER_HOLD_S = 4         # Taster so lange halten → Programm beenden


# ════════════════════════════════════════════════════════════
#  FARB-MANAGER
# ════════════════════════════════════════════════════════════
class ColorManager:
    def __init__(self):
        self.class_colors = {}
        self.base_colors = [
            "#00ff00", "#0088ff", "#ff00ff", "#ffaa00", 
            "#00ffff", "#ff3333", "#ff0088", "#a000ff"
        ]

    def get_color(self, name):
        if name not in self.class_colors:
            if len(self.class_colors) < len(self.base_colors):
                self.class_colors[name] = self.base_colors[len(self.class_colors)]
            else:
                self.class_colors[name] = "#%06x" % random.randint(0, 0xFFFFFF)
        return self.class_colors[name]

color_manager = ColorManager()


# ════════════════════════════════════════════════════════════
#  KAMERA
# ════════════════════════════════════════════════════════════
class KameraManager:
    def __init__(self):
        self.camera = None

    def start(self):
        if CAMERA_BACKEND == "picamera2":
            self.camera = Picamera2()
            config = self.camera.create_preview_configuration(
                main={"size": (1920, 1080), "format": "RGB888"}
            )
            self.camera.configure(config)
            self.camera.start()
            self._autofokus_aktivieren()
        elif CAMERA_BACKEND == "opencv":
            self.camera = cv2.VideoCapture(0)
            self.camera.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
            self.camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
            # OpenCV-UVC-Kameras fokussieren i.d.R. selbst automatisch;
            # Autofokus explizit einschalten, falls unterstützt.
            try:
                self.camera.set(cv2.CAP_PROP_AUTOFOCUS, 1)
            except Exception:
                pass

    def _autofokus_aktivieren(self):
        """Aktiviert kontinuierlichen Autofokus – sofern die Kamera einen
        motorischen Fokus besitzt.

        WICHTIG: Die Raspberry Pi AI Camera (IMX500, Bestell-Nr. SC1174) hat
        KEINEN Autofokus. Sie hat einen manuell verstellbaren Fokus (20 cm bis
        unendlich) und muss EINMALIG von Hand am Objektiv scharfgestellt werden.
        Nur Kameras mit Fokusmotor (z. B. Camera Module 3 / IMX708) unterstützen
        Software-Autofokus über AfMode."""
        try:
            from libcamera import controls
        except Exception as e:
            print(f"[Kamera] libcamera nicht verfügbar – kein Autofokus: {e}")
            return

        verfuegbare = getattr(self.camera, "camera_controls", {}) or {}
        if "AfMode" not in verfuegbare:
            print("[Kamera] Diese Kamera hat KEINEN Autofokus "
                  "(z. B. Pi AI Camera / IMX500). Bitte das Objektiv von Hand "
                  "scharfstellen – Software-Autofokus ist nicht möglich.")
            return

        try:
            self.camera.set_controls({"AfMode": controls.AfModeEnum.Continuous})
            # Einmalig einen Fokuslauf anstoßen
            try:
                self.camera.set_controls({"AfTrigger": controls.AfTriggerEnum.Start})
            except Exception:
                pass
            print("[Kamera] Kontinuierlicher Autofokus aktiviert.")
        except Exception as e:
            print(f"[Kamera] Autofokus konnte nicht aktiviert werden: {e}")

    def capture_frame(self):
        if CAMERA_BACKEND == "picamera2" and self.camera:
            array = self.camera.capture_array()
            array = array[:, :, ::-1].copy()
            return Image.fromarray(array)
        elif CAMERA_BACKEND == "opencv" and self.camera:
            ret, frame = self.camera.read()
            if ret:
                return Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        return Image.new("RGB", (1920, 1080), (60, 60, 60))

    def stop(self):
        if CAMERA_BACKEND == "picamera2" and self.camera:
            self.camera.stop()
        elif CAMERA_BACKEND == "opencv" and self.camera:
            self.camera.release()


# ════════════════════════════════════════════════════════════
#  GESICHTSERKENNUNG
# ════════════════════════════════════════════════════════════
class Erkennung:
    def __init__(self, bekannte_ordner="bekannte_personen"):
        self.bekannte_namen = []
        self.bekannte_encodings = []
        self.bekannte_ordner = bekannte_ordner
        if RECOGNITION_AVAILABLE:
            self._lade_bekannte_personen()

    def _lade_bekannte_personen(self):
        self.bekannte_namen = []
        self.bekannte_encodings = []
        if not os.path.isdir(self.bekannte_ordner):
            os.makedirs(self.bekannte_ordner, exist_ok=True)
            return

        bild_endungen = (".jpg", ".jpeg", ".png", ".bmp")
        personen_encodings = {}

        for eintrag in sorted(os.listdir(self.bekannte_ordner)):
            pfad = os.path.join(self.bekannte_ordner, eintrag)
            if os.path.isdir(pfad):
                name = eintrag
                bilder = [os.path.join(pfad, f) for f in os.listdir(pfad) if f.lower().endswith(bild_endungen)]
                for bild_pfad in bilder:
                    self._encoding_laden(bild_pfad, name, personen_encodings)

        for name, enc_liste in personen_encodings.items():
            self.bekannte_encodings.append(np.mean(enc_liste, axis=0))
            self.bekannte_namen.append(name)

    def _encoding_laden(self, bild_pfad, name, personen_dict):
        try:
            bild = face_recognition.load_image_file(bild_pfad)
            encodings = face_recognition.face_encodings(bild)
            if encodings:
                personen_dict.setdefault(name, []).append(encodings[0])
        except Exception:
            pass

    def erkenne(self, pil_image):
        if not RECOGNITION_AVAILABLE:
            return []
        frame = np.array(pil_image)
        locations = face_recognition.face_locations(frame)
        encodings = face_recognition.face_encodings(frame, locations)
        ergebnisse = []
        for encoding, location in zip(encodings, locations):
            if self.bekannte_encodings:
                distances = face_recognition.face_distance(self.bekannte_encodings, encoding)
                min_idx = np.argmin(distances)
                name = self.bekannte_namen[min_idx] if distances[min_idx] < 0.5 else "Unbekannt"
            else:
                name = "Unbekannt"
            farbe = color_manager.get_color(name)
            ergebnisse.append((name, location, farbe))
        return ergebnisse


# ════════════════════════════════════════════════════════════
#  OBJEKTERKENNUNG
# ════════════════════════════════════════════════════════════
# Gemeinsame Datei mit benutzerdefinierten Objekt-Labels
OBJEKT_LABELS_DATEI = os.path.join("bekannte_objekte", "labels.json")


class Objekterkennung:
    def __init__(self, model_path="yolo11n.pt", konfidenz=0.5):
        self.model = None
        self.konfidenz = konfidenz
        # Zuordnung YOLO-Klasse -> benutzerdefiniertes Label (aus dem Benutzer-Modus)
        self.labels = {}
        self._lade_labels()
        if YOLO_AVAILABLE:
            try:
                self.model = YOLO(model_path)
            except Exception:
                pass

    def _lade_labels(self):
        """Liest die im Benutzer-Modus vergebenen Objekt-Labels ein."""
        self.labels = {}
        try:
            if os.path.isfile(OBJEKT_LABELS_DATEI):
                with open(OBJEKT_LABELS_DATEI, "r", encoding="utf-8") as f:
                    daten = json.load(f)
                if isinstance(daten, dict):
                    self.labels = {str(k): str(v) for k, v in daten.items()}
        except Exception:
            self.labels = {}

    def erkenne(self, pil_image, roh=False):
        """Erkennt Objekte. Standardmäßig wird – falls vorhanden – das im
        Benutzer-Modus vergebene Label angezeigt. Mit roh=True werden die
        ursprünglichen YOLO-Klassennamen zurückgegeben (z.B. zum Benennen)."""
        if self.model is None:
            return []
        results = self.model(pil_image, verbose=False)
        gefunden = []
        for r in results:
            for box in r.boxes:
                if float(box.conf[0]) < self.konfidenz:
                    continue
                cls_id = int(box.cls[0])
                name_en = self.model.names[cls_id]
                if name_en == "person":
                    continue
                # Falls für diese Objektklasse ein eigenes Label vergeben wurde,
                # dieses anzeigen (z.B. "cell phone" -> "Papas Handy").
                anzeige_name = name_en if roh else self.labels.get(name_en, name_en)
                farbe = color_manager.get_color(anzeige_name)
                gefunden.append((anzeige_name, box.xyxy[0].tolist(), farbe))
        return gefunden


# ════════════════════════════════════════════════════════════
#  HAUPT-APP
# ════════════════════════════════════════════════════════════
class KIAssistenzApp:

    BG_COLOR = "#1a1a2e"
    BTN_COLOR = "#0066ff"
    BTN_PRESSED = "#0044cc"
    SLEEP_COLOR = "#000000"
    NAME_COLOR = "#00ccff"
    TEXT_COLOR = "#ffffff"
    RESULT_BG = "#16213e"
    PERSON_BTN_COLOR = "#22aa55"
    OBJEKT_BTN_COLOR = "#aa5522"

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("KIAssistenz")
        self.root.configure(bg=self.BG_COLOR)
        self.root.attributes("-fullscreen", True)
        self.root.bind("<Escape>", lambda e: self.beenden())

        # Komponenten
        self.kamera = KameraManager()
        self.erkennung = Erkennung()
        self.objekt_erkennung = Objekterkennung()

        # Zustand & Daten
        self.state = State.SLEEP
        self._sleep_timer_id = None
        self._preview_job = None
        self._click_pending = None
        
        self._raw_uncut_image = None
        self._last_capture = None
        self._detected_faces = []
        self._last_unrecognized = False

        # Physischer Taster
        self._phys_button = None
        self._phys_last_press = None   # Zeitpunkt des letzten Drucks (für Doppeldruck)

        # Benutzer-Modus (separates Fenster aus user_mode.py)
        self._user_mode = None

        # Live-Erkennung
        self._live_job = None
        self._live_running = False
        self._live_busy = False          # läuft gerade eine Erkennung im Thread?
        self._live_detektionen = None    # (gesichter, objekte, orig_breite, orig_hoehe)
        self._overlay_font = None

        self.result_font = tkfont.Font(family="Helvetica", size=28, weight="bold")

        self._ui_erstellen()
        self.kamera.start()

        # Physischen Taster (GPIO17) an die Bedienung anbinden
        self._taster_einrichten()

        # Starte die permanente Überwachung der Stromversorgung
        self._pruefe_stromversorgung()

        self._enter_sleep()

    def _ui_erstellen(self):
        # Top Bar für Titel und Batterie-Anzeige nebeneinander
        self.top_bar = tk.Frame(self.root, bg=self.BG_COLOR)
        self.top_bar.pack(fill="x", padx=20, pady=(10, 5))

        # Platzhalter links für Symmetrie
        tk.Label(self.top_bar, text="          ", bg=self.BG_COLOR).pack(side="left")

        # Haupttitel zentriert
        tk.Label(
            self.top_bar, text="KIAssistenz",
            font=tkfont.Font(family="Helvetica", size=22, weight="bold"),
            bg=self.BG_COLOR, fg=self.TEXT_COLOR
        ).pack(side="left", expand=True)

        # 🔌 Strom-Anzeige oben rechts im Eck
        self.battery_label = tk.Label(
            self.top_bar, text="🔌 Strom: OK",
            font=tkfont.Font(family="Helvetica", size=14, weight="bold"),
            bg="#224422", fg="#00ff00", padx=10, pady=5
        )
        self.battery_label.pack(side="right")

        # Kamera-Anzeige
        self.video_frame = tk.Label(self.root, bg="#000000")
        self.video_frame.pack(pady=5)

        self.result_text_frame = tk.Frame(self.root, bg=self.RESULT_BG, padx=20, pady=15)
        self.result_text_frame.pack(pady=5, fill="x", padx=20)
        
        self.status_label = tk.Label(
            self.result_text_frame, text="",
            font=self.result_font, bg=self.RESULT_BG, fg=self.NAME_COLOR,
            wraplength=700, justify="center"
        )
        self.status_label.pack()

        self.hint_label = tk.Label(
            self.root, text="", font=tkfont.Font(family="Helvetica", size=14),
            bg=self.BG_COLOR, fg=self.TEXT_COLOR
        )
        self.hint_label.pack(pady=2)

        self.main_btn_frame = tk.Frame(self.root, bg=self.BG_COLOR)
        self.main_btn_frame.pack(pady=10, expand=True) 

        btn_size = 220 
        self.btn_canvas = tk.Canvas(
            self.main_btn_frame, width=btn_size + 20, height=btn_size + 20,
            bg=self.BG_COLOR, highlightthickness=0
        )
        self.btn_canvas.pack(anchor="center") 

        cx, cy = (btn_size + 20) // 2, (btn_size + 20) // 2
        r = btn_size // 2
        
        self.btn_canvas.create_oval(cx - r + 4, cy - r + 4, cx + r + 4, cy + r + 4, fill="#000033", outline="")
        self.btn_circle = self.btn_canvas.create_oval(cx - r, cy - r, cx + r, cy + r, fill=self.BTN_COLOR, outline="#3388ff", width=4)
        self.btn_canvas.create_oval(cx - 35, cy - 35, cx + 35, cy + 35, fill="", outline="white", width=4)
        self.btn_canvas.create_oval(cx - 14, cy - 14, cx + 14, cy + 14, fill="white", outline="")

        self.btn_canvas.bind("<Button-1>", self._on_button_pressed)
        self.btn_canvas.bind("<ButtonRelease-1>", self._on_button_released)
        self.btn_canvas.bind("<Double-Button-1>", self._on_double_click)

        self.save_btn_frame = tk.Frame(self.root, bg=self.BG_COLOR)
        button_font = tkfont.Font(family="Helvetica", size=18, weight="bold")
        
        self.btn_person = tk.Button(self.save_btn_frame, text="👤 Als Person", font=button_font, bg=self.PERSON_BTN_COLOR, fg="white", relief="flat", command=self._save_as_person)
        self.btn_person.pack(side="left", padx=10)

        self.btn_objekt = tk.Button(self.save_btn_frame, text="📦 Als Objekt", font=button_font, bg=self.OBJEKT_BTN_COLOR, fg="white", relief="flat", command=self._save_as_object)
        self.btn_objekt.pack(side="left", padx=10)

        self.btn_cancel = tk.Button(self.save_btn_frame, text="✕", font=button_font, bg="#666666", fg="white", relief="flat", command=self._wake_up)
        self.btn_cancel.pack(side="left", padx=10)

        # Untere Leiste: links Benutzer-Modus, rechts Beenden (+ Taster-Hinweis)
        bottom_bar = tk.Frame(self.root, bg=self.BG_COLOR)
        bottom_bar.pack(side="bottom", fill="x")

        # Benutzer-Modus unten links
        tk.Button(
            bottom_bar, text="👤 Benutzer-Modus", command=self._open_user_mode,
            bg="#2a2a4e", fg="white", font=("Helvetica", 11, "bold"),
            relief="flat", padx=12, pady=5
        ).pack(side="left", anchor="sw", padx=10, pady=5)

        # Beenden + Hinweis unten rechts
        right_box = tk.Frame(bottom_bar, bg=self.BG_COLOR)
        right_box.pack(side="right", anchor="se")
        tk.Button(
            right_box, text="✕ Beenden", command=self.beenden,
            bg="#333333", fg="white", font=("Helvetica", 10), relief="flat", padx=10, pady=3
        ).pack(anchor="e", padx=10, pady=(5, 0))

        # Hinweis zum Beenden über den physischen Taster (Text wird in
        # _taster_einrichten gesetzt, sobald der Taster erkannt wurde)
        self.beenden_hint_label = tk.Label(
            right_box, text="", font=("Helvetica", 10),
            bg=self.BG_COLOR, fg="#888888"
        )
        self.beenden_hint_label.pack(anchor="e", padx=12, pady=(0, 4))

    # ── STROMVERSORGUNG ÜBERWACHEN ───────────────────────────
    def _pruefe_stromversorgung(self):
        """Überprüft das System auf Unterspannung oder liest I2C-Daten."""
        spannung_kritisch = False
        prozent_text = ""

        if I2C_AVAILABLE:
            try:
                bus = smbus.SMBus(1)
                raw_data = bus.read_word_data(0x41, 0x02)
                prozent = (raw_data & 0xFF) 
                if 0 <= prozent <= 100:
                    prozent_text = f" ({prozent}%)"
                    if prozent < 20: spannung_kritisch = True
            except Exception:
                pass

        if prozent_text == "":
            try:
                with os.popen("vcgencmd get_throttled") as f:
                    output = f.read().strip()
                if "0x0" not in output and output != "":
                    spannung_kritisch = True
            except Exception:
                pass

        if spannung_kritisch:
            self.battery_label.config(text=f"⚠️ Akku schwach!{prozent_text}", bg="#ff3333", fg="white")
            aktuelles_bg = self.battery_label.cget("bg")
            neues_bg = "#1a1a2e" if aktuelles_bg == "#ff3333" else "#ff3333"
            self.battery_label.config(bg=neues_bg)
        else:
            self.battery_label.config(text=f"🔌 Strom: OK{prozent_text}", bg="#224422", fg="#00ff00")

        self.root.after(5000, self._pruefe_stromversorgung)

    # ── PHYSISCHER TASTER (GPIO17) ───────────────────────────
    def _taster_einrichten(self):
        """Bindet den Arcade-Taster an GPIO17 an. Ein Tastendruck löst
        dieselbe Aktion aus wie das Tippen auf den Bildschirm-Button."""
        if not GPIO_AVAILABLE:
            print("[Taster] gpiozero nicht verfügbar – nur Bildschirm-Bedienung aktiv.")
            return
        try:
            self._phys_button = GPIOButton(
                TASTER_PIN, pull_up=True, bounce_time=TASTER_BOUNCE_S,
                hold_time=TASTER_HOLD_S
            )
            self._phys_button.when_pressed = self._taster_gedrueckt
            self._phys_button.when_released = self._taster_losgelassen
            # Taster 4 s gedrückt halten → Programm beenden
            self._phys_button.when_held = self._taster_gehalten
            print(f"[Taster] Aktiv an GPIO{TASTER_PIN} "
                  f"(Halten {TASTER_HOLD_S}s = Beenden).")
            self.beenden_hint_label.config(
                text=f"zum Beenden Taster für {TASTER_HOLD_S} s halten"
            )
        except Exception as e:
            self._phys_button = None
            print(f"[Taster] GPIO-Initialisierung fehlgeschlagen: {e}")

    # gpiozero ruft diese Callbacks aus einem eigenen Thread auf.
    # Tkinter ist nicht thread-sicher → alle UI-Aktionen müssen über
    # root.after(0, ...) in den Tk-Hauptthread geholt werden.
    def _taster_gedrueckt(self):
        self.root.after(0, self._taster_druck_verarbeiten)

    def _taster_losgelassen(self):
        self.root.after(0, self._on_button_released)

    def _taster_gehalten(self):
        """Wird nach TASTER_HOLD_S Dauerdruck ausgelöst → Programm beenden."""
        self._phys_last_press = None
        self.root.after(0, self.beenden)

    def _taster_druck_verarbeiten(self):
        """Bildet Einzel- und Doppeldruck des physischen Tasters exakt auf
        Einzel- und Doppeltipp des Bildschirm-Buttons ab."""
        jetzt = time.monotonic()
        if (self._phys_last_press is not None and
                (jetzt - self._phys_last_press) * 1000 < DOUBLE_PRESS_MS):
            # Zweiter Druck innerhalb des Zeitfensters → wie Doppeltipp
            self._phys_last_press = None
            self.btn_canvas.itemconfig(self.btn_circle, fill=self.BTN_PRESSED)
            self._on_double_click()
        else:
            # Erster Druck → wie einfacher Tipp (geplanter Einzelklick,
            # der bei einem zweiten Druck noch zum Doppelklick werden kann)
            self._phys_last_press = jetzt
            self._on_button_pressed()

    # ── Eingabe-Handling ────────────────────────────────────
    def _on_button_pressed(self, event=None):
        self.btn_canvas.itemconfig(self.btn_circle, fill=self.BTN_PRESSED)
        if self._click_pending is not None:
            self.root.after_cancel(self._click_pending)
        # Einzelaktion erst nach Ablauf des Doppeldruck-Fensters auslösen,
        # damit ein Doppeltipp/-druck (Live-Erkennung) Vorrang hat.
        self._click_pending = self.root.after(SINGLE_CLICK_MS, self._handle_single_click)

    def _on_button_released(self, event=None):
        if self.state == State.SLEEP:
            self.btn_canvas.itemconfig(self.btn_circle, fill=self.SLEEP_COLOR)
        else:
            self.btn_canvas.itemconfig(self.btn_circle, fill=self.BTN_COLOR)

    def _on_double_click(self, event=None):
        if self._click_pending is not None:
            self.root.after_cancel(self._click_pending)
            self._click_pending = None
        if self.state == State.RESULT and self._last_unrecognized:
            self._enter_save_choose()
        elif self.state == State.READY:
            # Doppeltipp im Bereitschaftszustand → Live-Erkennung starten
            self._start_live()

    def _handle_single_click(self):
        self._click_pending = None
        if self.state == State.SLEEP:
            self._wake_up()
        elif self.state == State.READY:
            self._capture_and_recognize()
        elif self.state == State.RESULT:
            self._wake_up()
        elif self.state == State.LIVE:
            # Einzeltipp in der Live-Erkennung → beenden, zurück zu Bereit
            self._stop_live()

    # ── Zustände ────────────────────────────────────────────
    def _enter_sleep(self):
        self.state = State.SLEEP
        self._stop_preview()
        self._cancel_live()
        self._cancel_sleep_timer()
        schwarz = ImageTk.PhotoImage(Image.new("RGB", (640, 480), (0, 0, 0)))
        self.video_frame.configure(image=schwarz)
        self.video_frame.image = schwarz
        for widget in self.result_text_frame.winfo_children():
            if widget != self.status_label: widget.destroy()
        self.status_label.config(text="💤 Tippe den Button zum Aufwecken", fg="#666666")
        self.hint_label.config(text="")
        self.btn_canvas.itemconfig(self.btn_circle, fill=self.SLEEP_COLOR)

    def _wake_up(self):
        self.state = State.READY
        self._last_unrecognized = False
        self.save_btn_frame.pack_forget()
        if not self.main_btn_frame.winfo_ismapped():
            self.main_btn_frame.pack(pady=10, expand=True)
        for widget in self.result_text_frame.winfo_children():
            if widget != self.status_label: widget.destroy()
        self.status_label.config(text="System bereit", fg=self.NAME_COLOR)
        self.hint_label.config(text="1× tippen: Aufnehmen   ·   2× tippen: Live-Erkennung")
        self.btn_canvas.itemconfig(self.btn_circle, fill=self.BTN_COLOR)
        self._start_preview()
        self._restart_sleep_timer()

    def _capture_and_recognize(self):
        self.state = State.CAPTURING
        self._cancel_sleep_timer()
        self._stop_preview()
        for widget in self.result_text_frame.winfo_children():
            if widget != self.status_label: widget.destroy()
        self.status_label.config(text="📸 Analysiere ...", fg=self.TEXT_COLOR)
        bild = self.kamera.capture_frame()
        self._raw_uncut_image = bild.copy()
        threading.Thread(target=self._erkennung_ausfuehren, args=(bild,), daemon=True).start()

    def _erkennung_ausfuehren(self, bild):
        gesichter_daten = self.erkennung.erkenne(bild)
        objekt_daten = self.objekt_erkennung.erkenne(bild)
        self._detected_faces = gesichter_daten

        breite, hoehe = 640, 480
        skaliertes_bild = bild.resize((breite, hoehe), Image.LANCZOS)
        scale_x, scale_y = breite / bild.width, hoehe / bild.height
        draw = ImageDraw.Draw(skaliertes_bild)
        
        try:
            schrift = ImageFont.truetype("DejaVuSans-Bold.ttf", 18)
        except IOError:
            schrift = ImageFont.load_default()

        ergebnis_items = []
        has_unknown = False
        for name, (top, right, bottom, left), farbe in gesichter_daten:
            if name == "Unbekannt": has_unknown = True
            ergebnis_items.append((name, farbe))
            t, r, b, l = int(top * scale_y), int(right * scale_x), int(bottom * scale_y), int(left * scale_x)
            draw.rectangle([l, t, r, b], outline=farbe, width=4)
            draw.text((l + 4, t + 4), name, fill=farbe, font=schrift)

        for name, (xmin, ymin, xmax, ymax), farbe in objekt_daten:
            ergebnis_items.append((name, farbe))
            x1, y1, x2, y2 = int(xmin * scale_x), int(ymin * scale_y), int(xmax * scale_x), int(ymax * scale_y)
            draw.rectangle([x1, y1, x2, y2], outline=farbe, width=4)
            draw.text((x1 + 4, y1 + 4), name, fill=farbe, font=schrift)

        self._last_capture = skaliertes_bild
        unrecognized = has_unknown or (len(ergebnis_items) == 0)
        self.root.after(0, self._enter_result, ergebnis_items, unrecognized, skaliertes_bild)

    def _enter_result(self, ergebnis_items, unrecognized, bemaltest_bild):
        self.state = State.RESULT
        self._last_unrecognized = unrecognized
        photo = ImageTk.PhotoImage(bemaltest_bild)
        self.video_frame.configure(image=photo)
        self.video_frame.image = photo
        self.status_label.config(text="")
        
        for widget in self.result_text_frame.winfo_children():
            if widget != self.status_label: widget.destroy()

        if not ergebnis_items:
            tk.Label(self.result_text_frame, text="Nichts erkannt", font=self.result_font, bg=self.RESULT_BG, fg="white").pack()
        else:
            container_frame = tk.Frame(self.result_text_frame, bg=self.RESULT_BG)
            container_frame.pack()
            from collections import Counter
            counts = Counter([item[0] for item in ergebnis_items])
            first = True
            for name, count in counts.items():
                if not first:
                    tk.Label(container_frame, text=", ", font=self.result_font, bg=self.RESULT_BG, fg="white").pack(side="left")
                display_name = f"{count}x {name}" if count > 1 else name
                tk.Label(container_frame, text=display_name, font=self.result_font, bg=self.RESULT_BG, fg=color_manager.get_color(name)).pack(side="left")
                first = False

        self.hint_label.config(text="2× tippen zum Speichern · 1× tippen für neue Aufnahme" if unrecognized else "1× tippen für neue Aufnahme")
        self._restart_sleep_timer()

    def _enter_save_choose(self):
        self.state = State.SAVE_CHOOSE
        self._cancel_sleep_timer()
        for widget in self.result_text_frame.winfo_children():
            if widget != self.status_label: widget.destroy()
        self.status_label.config(text="Wo speichern?", fg=self.TEXT_COLOR)
        self.main_btn_frame.pack_forget()
        self.save_btn_frame.pack(pady=10)

    def _save_as_person(self):
        unbekannte_gesichter = [f for f in self._detected_faces if f[0] == "Unbekannt"]
        if not unbekannte_gesichter:
            self._wake_up()
            return

        gespeicherte_anzahl = 0
        for i, (name, location, farbe) in enumerate(unbekannte_gesichter):
            top, right, bottom, left = location
            h, w = self._raw_uncut_image.height, self._raw_uncut_image.width
            padding = int((bottom - top) * 0.2)
            y1, y2 = max(0, top - padding), min(h, bottom + padding)
            x1, x2 = max(0, left - padding), min(w, right + padding)

            face_crop = self._raw_uncut_image.crop((x1, y1, x2, y2))
            eingabe_name = self._zeige_crop_dialog(face_crop, idx=i+1, gesamt=len(unbekannte_gesichter))
            
            if eingabe_name:
                sicherer_name = "".join(c for c in eingabe_name if c.isalnum() or c in (" ", "_", "-")).strip()
                if sicherer_name:
                    ziel_pfad = os.path.join("bekannte_personen", sicherer_name)
                    os.makedirs(ziel_pfad, exist_ok=True)
                    face_crop.save(os.path.join(ziel_pfad, f"face_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"))
                    gespeicherte_anzahl += 1

        if gespeicherte_anzahl > 0:
            self.erkennung._lade_bekannte_personen()
            self.status_label.config(text=f"✓ {gespeicherte_anzahl} Person(en) gespeichert", fg="#88ff99")
        self.save_btn_frame.pack_forget()
        self.main_btn_frame.pack(pady=10, expand=True) 
        self.root.after(2500, self._wake_up)

    def _zeige_crop_dialog(self, face_image, idx, gesamt):
        dialog = tk.Toplevel(self.root)
        dialog.title(f"Gesicht {idx} von {gesamt}")
        dialog.geometry("350x450")
        dialog.configure(bg=self.BG_COLOR)
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()

        preview_img = face_image.resize((180, 180), Image.LANCZOS)
        img_tk = ImageTk.PhotoImage(preview_img)
        
        tk.Label(dialog, text=f"Wer ist diese Person?\n(Gesicht {idx} von {gesamt})", font=("Helvetica", 14, "bold"), bg=self.BG_COLOR, fg="white").pack(pady=15)
        img_label = tk.Label(dialog, image=img_tk, bg=self.BG_COLOR)
        img_label.image = img_tk
        img_label.pack(pady=10)

        entry = tk.Entry(dialog, font=("Helvetica", 16), justify="center", width=20)
        entry.pack(pady=15)
        entry.focus_set()

        ergebnis = {"name": None}
        def speichern():
            if entry.get().strip():
                ergebnis["name"] = entry.get().strip()
                dialog.destroy()

        btn_frame = tk.Frame(dialog, bg=self.BG_COLOR)
        btn_frame.pack(pady=10, fill="x")
        tk.Button(btn_frame, text="Überspringen", bg="#666666", fg="white", command=dialog.destroy).pack(side="left", expand=True, padx=10)
        tk.Button(btn_frame, text="Speichern", bg=self.PERSON_BTN_COLOR, fg="white", command=speichern).pack(side="right", expand=True, padx=10)

        dialog.bind("<Return>", lambda e: speichern())
        self.root.wait_window(dialog)
        return ergebnis["name"]

    def _save_as_object(self):
        self._save_unrecognized("bekannte_objekte", "Objekt", ordner_name=f"Neu_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}")

    def _save_unrecognized(self, ordner, label, ordner_name):
        if self._last_capture is None:
            self._wake_up()
            return
        ziel_pfad = os.path.join(ordner, ordner_name)
        os.makedirs(ziel_pfad, exist_ok=True)
        self._last_capture.save(os.path.join(ziel_pfad, "foto_umrandet.jpg"))
        self.save_btn_frame.pack_forget()
        self.main_btn_frame.pack(pady=10, expand=True) 
        self.status_label.config(text=f"✓ Als {label} gespeichert", fg="#88ff99")
        self.root.after(2500, self._wake_up)

    def _start_preview(self):
        self._stop_preview()
        self._preview_loop()

    def _preview_loop(self):
        if self.state != State.READY: return
        frame = self.kamera.capture_frame().resize((640, 480), Image.LANCZOS)
        photo = ImageTk.PhotoImage(frame)
        self.video_frame.configure(image=photo)
        self.video_frame.image = photo
        self._preview_job = self.root.after(33, self._preview_loop)

    def _stop_preview(self):
        if self._preview_job is not None:
            self.root.after_cancel(self._preview_job)
            self._preview_job = None

    # ── LIVE-ERKENNUNG ──────────────────────────────────────
    def _start_live(self):
        """Startet die kontinuierliche Erkennung im Live-Videobild.
        (Doppeltipp / Doppeldruck aus dem Bereitschaftszustand.)"""
        self.state = State.LIVE
        self._stop_preview()
        self._cancel_sleep_timer()
        self._live_running = True
        self._live_busy = False
        self._live_detektionen = None
        for widget in self.result_text_frame.winfo_children():
            if widget != self.status_label: widget.destroy()
        self.status_label.config(text="🔴 Live-Erkennung aktiv", fg="#ff5555")
        self.hint_label.config(text="1× tippen zum Beenden")
        # Im Live-Modus KEIN Sleep-Timer – das Gerät bleibt aktiv, solange
        # die Live-Erkennung läuft. Der Sleep-Timer wird erst beim Verlassen
        # (zurück in den Bereitschaftszustand) wieder gestartet.
        self._cancel_sleep_timer()
        self._live_loop()

    def _live_loop(self):
        if self.state != State.LIVE or not self._live_running:
            return
        bild = self.kamera.capture_frame()
        # Erkennung läuft im Hintergrund-Thread, damit das Video flüssig bleibt;
        # immer nur eine Erkennung gleichzeitig.
        if not self._live_busy:
            self._live_busy = True
            threading.Thread(
                target=self._live_erkennung, args=(bild.copy(),), daemon=True
            ).start()
        anzeige = self._zeichne_overlay(bild)
        photo = ImageTk.PhotoImage(anzeige)
        self.video_frame.configure(image=photo)
        self.video_frame.image = photo
        self._live_job = self.root.after(LIVE_INTERVAL_MS, self._live_loop)

    def _live_erkennung(self, bild):
        try:
            gesichter = self.erkennung.erkenne(bild)
            objekte = self.objekt_erkennung.erkenne(bild)
            self._live_detektionen = (gesichter, objekte, bild.width, bild.height)
        except Exception:
            pass
        finally:
            self._live_busy = False

    def _zeichne_overlay(self, bild):
        """Skaliert das Kamerabild auf 640×480 und zeichnet die zuletzt
        gefundenen Gesichter/Objekte als farbige Rahmen darüber."""
        breite, hoehe = 640, 480
        anzeige = bild.resize((breite, hoehe), Image.LANCZOS)
        det = self._live_detektionen
        if not det:
            return anzeige

        gesichter, objekte, orig_b, orig_h = det
        scale_x, scale_y = breite / orig_b, hoehe / orig_h
        draw = ImageDraw.Draw(anzeige)

        if self._overlay_font is None:
            try:
                self._overlay_font = ImageFont.truetype("DejaVuSans-Bold.ttf", 18)
            except IOError:
                self._overlay_font = ImageFont.load_default()
        schrift = self._overlay_font

        for name, (top, right, bottom, left), farbe in gesichter:
            t, r, b, l = int(top * scale_y), int(right * scale_x), int(bottom * scale_y), int(left * scale_x)
            draw.rectangle([l, t, r, b], outline=farbe, width=4)
            draw.text((l + 4, t + 4), name, fill=farbe, font=schrift)

        for name, (xmin, ymin, xmax, ymax), farbe in objekte:
            x1, y1, x2, y2 = int(xmin * scale_x), int(ymin * scale_y), int(xmax * scale_x), int(ymax * scale_y)
            draw.rectangle([x1, y1, x2, y2], outline=farbe, width=4)
            draw.text((x1 + 4, y1 + 4), name, fill=farbe, font=schrift)

        return anzeige

    def _cancel_live(self):
        self._live_running = False
        if self._live_job is not None:
            self.root.after_cancel(self._live_job)
            self._live_job = None

    def _stop_live(self):
        """Beendet die Live-Erkennung und kehrt in den Bereitschaftszustand zurück."""
        self._cancel_live()
        self._wake_up()

    def _restart_sleep_timer(self):
        self._cancel_sleep_timer()
        self._sleep_timer_id = self.root.after(SLEEP_TIMEOUT_MS, self._enter_sleep)

    def _cancel_sleep_timer(self):
        if self._sleep_timer_id is not None:
            self.root.after_cancel(self._sleep_timer_id)
            self._sleep_timer_id = None

    # ── BENUTZER-MODUS ──────────────────────────────────────
    def _open_user_mode(self):
        """Öffnet den Benutzer-Modus (Button unten links). Das Hauptprogramm
        pausiert dabei seine eigenen Kamera-Schleifen und übergibt Kamera und
        Erkennung an das Benutzer-Modus-Fenster, damit es keinen Kamerakonflikt
        gibt."""
        if self._user_mode is not None:
            return
        # Laufende Schleifen des Hauptprogramms anhalten
        self._cancel_live()
        self._stop_preview()
        self._cancel_sleep_timer()
        self.state = State.SLEEP

        try:
            import user_mode
        except Exception as e:
            print(f"[Benutzer-Modus] konnte nicht geladen werden: {e}")
            self._enter_sleep()
            return

        try:
            self._user_mode = user_mode.UserMode(
                self.root, self.kamera, self.erkennung, self.objekt_erkennung,
                on_close=self._user_mode_geschlossen
            )
        except Exception as e:
            print(f"[Benutzer-Modus] Start fehlgeschlagen: {e}")
            self._user_mode = None
            self._enter_sleep()

    def _user_mode_geschlossen(self):
        """Wird aufgerufen, wenn das Benutzer-Modus-Fenster geschlossen wird."""
        self._user_mode = None
        # Eventuell neu hinzugefügte Personen-Fotos sofort übernehmen
        try:
            self.erkennung._lade_bekannte_personen()
        except Exception:
            pass
        # Neu vergebene Objekt-Labels sofort übernehmen
        try:
            self.objekt_erkennung._lade_labels()
        except Exception:
            pass
        self._enter_sleep()

    def beenden(self):
        self._cancel_sleep_timer()
        self._stop_preview()
        self._cancel_live()
        if self._phys_button is not None:
            try:
                self._phys_button.close()
            except Exception:
                pass
        self.kamera.stop()
        self.root.destroy()

    def starten(self):
        self.root.mainloop()


if __name__ == "__main__":
    app = KIAssistenzApp()
    app.starten()