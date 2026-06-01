#!/usr/bin/env python3
"""
KIAssistenz – Benutzer-Modus
Praktikum Mikroelektronik (E2613) – SoSe 2026 – HTW Saar – Gruppe 1

Separater Bedien-Modus, der aus dem Hauptprogramm (KIAssistenz.py) heraus
geöffnet wird, wenn unten links der Button "Benutzer-Modus" gedrückt/berührt
wird. Das Hauptprogramm übergibt dabei die bereits gestartete Kamera sowie
die Erkennungs-Objekte, damit es keinen Kamerakonflikt gibt.

Funktionen:
  1. Person ergänzen  – weitere Fotos (z.B. Seitenansichten) zu einer bereits
     bekannten Person hinzufügen, damit die Gesichtserkennung zuverlässiger wird.
  2. Objekt benennen  – Kamerabild aufnehmen, erkanntes Objekt (z.B. Handy,
     Maus) auswählen und mit einem eigenen Namen versehen. Wird nichts erkannt,
     kann das Foto erneut aufgenommen werden.
  3. Foto / Video     – normale Fotos oder Videos aufnehmen; gespeichert unter
     /home/projekt/Pictures.

Das Menü selbst zeigt KEINE Kamera-Vorschau – die Vorschau erscheint nur in den
jeweiligen Aufnahme-Bildschirmen.

Zum Testen auch eigenständig startbar:  python3 user_mode.py
"""

import os
import json
import datetime
import threading
import time

import tkinter as tk
from PIL import Image, ImageTk, ImageDraw, ImageFont

# ── Pfade ───────────────────────────────────────────────────
PICTURES_DIR    = "/home/projekt/Pictures"   # Ziel für Fotos/Videos
BEKANNTE_OBJEKTE = "bekannte_objekte"        # wie im Hauptprogramm (relativ)
OBJEKT_LABELS_DATEI = os.path.join(BEKANNTE_OBJEKTE, "labels.json")  # YOLO-Klasse -> Label

# ── Farben (an das Hauptprogramm angelehnt) ─────────────────
BG_COLOR     = "#1a1a2e"
TEXT_COLOR   = "#ffffff"
ACCENT       = "#00ccff"
PERSON_COLOR = "#22aa55"
OBJEKT_COLOR = "#aa5522"
MEDIA_COLOR  = "#3366cc"
GREY         = "#666666"
OK_GREEN     = "#88ff99"
ERR_RED      = "#ff6666"

PREVIEW_SIZE = (640, 480)


def _farbe_fuer(name, idx=0):
    """Einfache, stabile Farbauswahl für Rahmen (ohne Abhängigkeit vom
    Hauptprogramm)."""
    palette = ["#00ff00", "#0088ff", "#ff00ff", "#ffaa00",
               "#00ffff", "#ff3333", "#ff0088", "#a000ff"]
    return palette[idx % len(palette)]


class UserMode:
    def __init__(self, master, kamera, erkennung, objekt_erkennung, on_close=None):
        self.kamera = kamera
        self.erkennung = erkennung
        self.objekt_erkennung = objekt_erkennung
        self.on_close = on_close

        # Ordner für bekannte Personen vom Hauptprogramm übernehmen (gleiche Daten)
        self.personen_ordner = getattr(erkennung, "bekannte_ordner", "bekannte_personen")

        if master is not None:
            self.win = tk.Toplevel(master)
        else:
            self.win = tk.Tk()
        self.win.title("KIAssistenz – Benutzer-Modus")
        self.win.configure(bg=BG_COLOR)
        self.win.attributes("-fullscreen", True)
        self.win.protocol("WM_DELETE_WINDOW", self.schliessen)
        self.win.bind("<Escape>", lambda e: self.schliessen())

        # Vorschau / Aufnahme-Zustand
        self._preview_job = None
        self._preview_active = False
        self._last_frame = None
        self._overlay_font = None

        # Video
        self._video_recording = False
        self._video_writer = None
        self._video_thread = None
        self._video_path = None
        self._video_size = (1280, 720)

        # Zähler
        self._person_count = 0

        # Bildschirm-Anker
        self.preview_label = None

        self.content = tk.Frame(self.win, bg=BG_COLOR)
        self.content.pack(fill="both", expand=True)

        try:
            self.win.grab_set()   # Eingaben auf dieses Fenster lenken
        except Exception:
            pass

        self._screen_menu()

    # ════════════════════════════════════════════════════════
    #  HILFSFUNKTIONEN
    # ════════════════════════════════════════════════════════
    def _clear_content(self):
        self._stop_preview()
        if self._video_recording:
            self._video_stop(zeige_status=False)
        for w in self.content.winfo_children():
            w.destroy()
        self.preview_label = None

    def _header(self, titel, zurueck_cmd):
        bar = tk.Frame(self.content, bg=BG_COLOR)
        bar.pack(fill="x", pady=(8, 4))
        tk.Button(bar, text="← Zurück", command=zurueck_cmd, bg=GREY, fg="white",
                  font=("Helvetica", 12, "bold"), relief="flat", padx=12, pady=4
                  ).pack(side="left", padx=10)
        tk.Label(bar, text=titel, font=("Helvetica", 18, "bold"),
                 bg=BG_COLOR, fg=TEXT_COLOR).pack(side="left", expand=True)
        tk.Label(bar, text="        ", bg=BG_COLOR).pack(side="right", padx=10)

    def _make_preview_label(self):
        self.preview_label = tk.Label(self.content, bg="#000000")
        self.preview_label.pack(pady=8)

    def _start_preview(self):
        self._stop_preview()
        self._preview_active = True
        self._preview_loop()

    def _preview_loop(self):
        if not self._preview_active or self.preview_label is None:
            return
        try:
            if self._video_recording and self._last_frame is not None:
                frame = self._last_frame          # Recorder-Thread liefert die Frames
            else:
                frame = self.kamera.capture_frame()
                self._last_frame = frame
            disp = frame.resize(PREVIEW_SIZE, Image.LANCZOS)
            photo = ImageTk.PhotoImage(disp)
            self.preview_label.configure(image=photo)
            self.preview_label.image = photo
        except Exception:
            pass
        self._preview_job = self.win.after(33, self._preview_loop)

    def _stop_preview(self):
        self._preview_active = False
        if self._preview_job is not None:
            try:
                self.win.after_cancel(self._preview_job)
            except Exception:
                pass
            self._preview_job = None

    def _font(self):
        if self._overlay_font is None:
            try:
                self._overlay_font = ImageFont.truetype("DejaVuSans-Bold.ttf", 18)
            except IOError:
                self._overlay_font = ImageFont.load_default()
        return self._overlay_font

    def _zeichne_objekte(self, frame, detektionen):
        """Skaliert das Bild auf Vorschaugröße und malt die Objektrahmen ein."""
        breite, hoehe = PREVIEW_SIZE
        anzeige = frame.resize((breite, hoehe), Image.LANCZOS)
        sx, sy = breite / frame.width, hoehe / frame.height
        draw = ImageDraw.Draw(anzeige)
        for i, (name, bbox, farbe) in enumerate(detektionen):
            xmin, ymin, xmax, ymax = bbox
            x1, y1, x2, y2 = int(xmin * sx), int(ymin * sy), int(xmax * sx), int(ymax * sy)
            draw.rectangle([x1, y1, x2, y2], outline=farbe, width=4)
            draw.text((x1 + 4, y1 + 4), name, fill=farbe, font=self._font())
        return anzeige

    def _show_static(self, pil_image):
        photo = ImageTk.PhotoImage(pil_image)
        lbl = tk.Label(self.content, image=photo, bg="#000000")
        lbl.image = photo
        lbl.pack(pady=8)
        return lbl

    @staticmethod
    def _sicherer_name(text):
        return "".join(c for c in text if c.isalnum() or c in (" ", "_", "-")).strip()

    @staticmethod
    def _timestamp():
        return datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

    # ════════════════════════════════════════════════════════
    #  HAUPTMENÜ  (ohne Kamera-Vorschau)
    # ════════════════════════════════════════════════════════
    def _screen_menu(self, hinweis=None):
        self._clear_content()

        kopf = tk.Frame(self.content, bg=BG_COLOR)
        kopf.pack(fill="x", pady=(14, 4))
        tk.Label(kopf, text="Benutzer-Modus", font=("Helvetica", 24, "bold"),
                 bg=BG_COLOR, fg=TEXT_COLOR).pack(expand=True)

        if hinweis:
            tk.Label(self.content, text=hinweis, font=("Helvetica", 14, "bold"),
                     bg=BG_COLOR, fg=OK_GREEN).pack(pady=6)

        box = tk.Frame(self.content, bg=BG_COLOR)
        box.pack(expand=True)

        def grosser_button(text, color, cmd):
            tk.Button(box, text=text, command=cmd, bg=color, fg="white",
                      font=("Helvetica", 18, "bold"), relief="flat",
                      width=32, pady=18).pack(pady=10)

        grosser_button("👤  Person ergänzen (mehr Fotos)", PERSON_COLOR, self._screen_person_select)
        grosser_button("🏷️  Objekt benennen", OBJEKT_COLOR, self._screen_object_capture)
        grosser_button("📷  Foto / 🎥 Video aufnehmen", MEDIA_COLOR, self._screen_media)

        tk.Button(self.content, text="✕ Benutzer-Modus schließen", command=self.schliessen,
                  bg="#333333", fg="white", font=("Helvetica", 12), relief="flat",
                  padx=14, pady=6).pack(side="bottom", pady=16)

    # ════════════════════════════════════════════════════════
    #  1) PERSON ERGÄNZEN
    # ════════════════════════════════════════════════════════
    def _bekannte_personen(self):
        if not os.path.isdir(self.personen_ordner):
            return []
        return sorted(
            d for d in os.listdir(self.personen_ordner)
            if os.path.isdir(os.path.join(self.personen_ordner, d))
        )

    def _screen_person_select(self):
        self._clear_content()
        self._header("Person auswählen", self._screen_menu)

        personen = self._bekannte_personen()
        if not personen:
            tk.Label(self.content,
                     text="Keine bekannten Personen vorhanden.\n"
                          "Bitte zuerst im Hauptprogramm eine Person anlegen.",
                     font=("Helvetica", 15), bg=BG_COLOR, fg=TEXT_COLOR,
                     justify="center").pack(pady=40)
            return

        tk.Label(self.content, text="Zu welcher Person sollen Fotos hinzugefügt werden?",
                 font=("Helvetica", 14), bg=BG_COLOR, fg=TEXT_COLOR).pack(pady=10)

        box = tk.Frame(self.content, bg=BG_COLOR)
        box.pack(expand=True)
        for name in personen:
            tk.Button(box, text=f"👤  {name}", command=lambda n=name: self._screen_person_capture(n),
                      bg=PERSON_COLOR, fg="white", font=("Helvetica", 16, "bold"),
                      relief="flat", width=28, pady=12).pack(pady=6)

    def _screen_person_capture(self, name):
        self._clear_content()
        self._person_count = 0
        self._header(f"Fotos für: {name}", self._screen_person_select)
        self._make_preview_label()

        self.person_status = tk.Label(self.content,
            text="Person ins Bild halten und 'Foto aufnehmen' druecken.\n"
                 "Tipp: auch leichte Seitenansichten aufnehmen.",
            font=("Helvetica", 13), bg=BG_COLOR, fg=ACCENT, justify="center")
        self.person_status.pack(pady=6)

        btns = tk.Frame(self.content, bg=BG_COLOR)
        btns.pack(pady=10)
        tk.Button(btns, text="📸 Foto aufnehmen", command=lambda: self._person_aufnehmen(name),
                  bg=PERSON_COLOR, fg="white", font=("Helvetica", 16, "bold"),
                  relief="flat", padx=16, pady=10).pack(side="left", padx=10)
        tk.Button(btns, text="✓ Fertig", command=self._person_fertig,
                  bg="#444466", fg="white", font=("Helvetica", 16, "bold"),
                  relief="flat", padx=16, pady=10).pack(side="left", padx=10)

        self._start_preview()

    def _person_aufnehmen(self, name):
        frame = self.kamera.capture_frame()
        gesichter = self.erkennung.erkenne(frame)
        if not gesichter:
            self.person_status.config(
                text="Kein Gesicht erkannt – bitte näher herangehen und erneut versuchen.",
                fg=ERR_RED)
            return

        # größtes Gesicht wählen
        def flaeche(g):
            top, right, bottom, left = g[1]
            return (bottom - top) * (right - left)
        _, (top, right, bottom, left), _ = max(gesichter, key=flaeche)

        h, w = frame.height, frame.width
        pad = int((bottom - top) * 0.2)
        y1, y2 = max(0, top - pad), min(h, bottom + pad)
        x1, x2 = max(0, left - pad), min(w, right + pad)
        crop = frame.crop((x1, y1, x2, y2))

        ordner = os.path.join(self.personen_ordner, name)
        os.makedirs(ordner, exist_ok=True)
        crop.save(os.path.join(ordner, f"face_{self._timestamp()}.jpg"))
        self._person_count += 1
        self.person_status.config(
            text=f"✓ Foto {self._person_count} für '{name}' gespeichert.", fg=OK_GREEN)

    def _person_fertig(self):
        # Gesichts-Encodings neu einlesen, damit die neuen Fotos sofort wirken
        try:
            self.erkennung._lade_bekannte_personen()
        except Exception:
            pass
        anzahl = self._person_count
        hinweis = (f"{anzahl} Foto(s) hinzugefügt." if anzahl else None)
        self._screen_menu(hinweis=hinweis)

    # ════════════════════════════════════════════════════════
    #  2) OBJEKT BENENNEN
    # ════════════════════════════════════════════════════════
    def _screen_object_capture(self):
        self._clear_content()
        self._header("Objekt benennen", self._screen_menu)
        self._make_preview_label()

        self.objekt_status = tk.Label(self.content,
            text="Objekt ins Bild halten und 'Foto aufnehmen' druecken.",
            font=("Helvetica", 13), bg=BG_COLOR, fg=ACCENT)
        self.objekt_status.pack(pady=6)

        tk.Button(self.content, text="📸 Foto aufnehmen", command=self._objekt_aufnehmen,
                  bg=OBJEKT_COLOR, fg="white", font=("Helvetica", 16, "bold"),
                  relief="flat", padx=16, pady=10).pack(pady=10)

        self._start_preview()

    def _objekt_aufnehmen(self):
        frame = self.kamera.capture_frame()
        # roh=True -> ursprüngliche YOLO-Klassennamen (z.B. "cell phone"),
        # die als Schlüssel für das benutzerdefinierte Label dienen.
        roh = self.objekt_erkennung.erkenne(frame, roh=True)
        if not roh:
            self.objekt_status.config(
                text="Nichts erkannt – bitte Objekt näher/zentraler halten und erneut aufnehmen.",
                fg=ERR_RED)
            return
        # eigene, stabile Farben vergeben
        detektionen = [(name, bbox, _farbe_fuer(name, i)) for i, (name, bbox, _f) in enumerate(roh)]
        self._screen_object_label(frame, detektionen)

    def _schreibe_objekt_label(self, yolo_klasse, label):
        """Speichert die Zuordnung YOLO-Klasse -> Label in labels.json, damit
        das Hauptprogramm das Objekt künftig mit diesem Namen anzeigt."""
        os.makedirs(BEKANNTE_OBJEKTE, exist_ok=True)
        daten = {}
        try:
            if os.path.isfile(OBJEKT_LABELS_DATEI):
                with open(OBJEKT_LABELS_DATEI, "r", encoding="utf-8") as f:
                    geladen = json.load(f)
                if isinstance(geladen, dict):
                    daten = geladen
        except Exception:
            daten = {}
        daten[str(yolo_klasse)] = str(label)
        with open(OBJEKT_LABELS_DATEI, "w", encoding="utf-8") as f:
            json.dump(daten, f, ensure_ascii=False, indent=2)

    def _screen_object_label(self, frame, detektionen):
        self._clear_content()
        self._header("Objekt benennen", self._screen_menu)

        annotiert = self._zeichne_objekte(frame, detektionen)
        self._show_static(annotiert)

        tk.Label(self.content, text="Erkanntes Objekt auswählen und benennen:",
                 font=("Helvetica", 14), bg=BG_COLOR, fg=TEXT_COLOR).pack(pady=(6, 2))

        liste = tk.Listbox(self.content, font=("Helvetica", 14),
                           height=min(4, len(detektionen)), width=30,
                           activestyle="dotbox", exportselection=False)
        for i, (name, _b, _f) in enumerate(detektionen):
            liste.insert("end", f"{i + 1}.  {name}")
        liste.selection_set(0)
        liste.pack(pady=4)

        entry = tk.Entry(self.content, font=("Helvetica", 16), justify="center", width=24)
        entry.pack(pady=8)
        entry.focus_set()

        status = tk.Label(self.content, text="", font=("Helvetica", 12), bg=BG_COLOR, fg=ERR_RED)
        status.pack()

        def speichern():
            sel = liste.curselection()
            if not sel:
                status.config(text="Bitte ein Objekt auswählen.")
                return
            label = self._sicherer_name(entry.get())
            if not label:
                status.config(text="Bitte einen gültigen Namen eingeben.")
                return
            name, bbox, _f = detektionen[sel[0]]
            x1, y1, x2, y2 = [int(v) for v in bbox]
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(frame.width, x2), min(frame.height, y2)
            crop = frame.crop((x1, y1, x2, y2))

            ziel = os.path.join(BEKANNTE_OBJEKTE, label)
            os.makedirs(ziel, exist_ok=True)
            ts = self._timestamp()
            crop.save(os.path.join(ziel, f"obj_{ts}.jpg"))
            annotiert.save(os.path.join(ziel, f"foto_{ts}.jpg"))
            # Zuordnung speichern, damit das Objekt künftig erkannt/benannt wird
            self._schreibe_objekt_label(name, label)
            self._screen_menu(hinweis=f"Objekt als '{label}' gespeichert.")

        btns = tk.Frame(self.content, bg=BG_COLOR)
        btns.pack(pady=10)
        tk.Button(btns, text="💾 Speichern", command=speichern, bg=PERSON_COLOR, fg="white",
                  font=("Helvetica", 15, "bold"), relief="flat", padx=14, pady=8).pack(side="left", padx=8)
        tk.Button(btns, text="🔄 Erneut aufnehmen", command=self._screen_object_capture, bg=GREY,
                  fg="white", font=("Helvetica", 15, "bold"), relief="flat", padx=14, pady=8).pack(side="left", padx=8)

    # ════════════════════════════════════════════════════════
    #  3) FOTO / VIDEO
    # ════════════════════════════════════════════════════════
    def _screen_media(self):
        self._clear_content()
        self._header("Foto / Video aufnehmen", self._screen_menu)
        self._make_preview_label()

        self.media_status = tk.Label(self.content,
            text=f"Speicherort: {PICTURES_DIR}",
            font=("Helvetica", 12), bg=BG_COLOR, fg=ACCENT)
        self.media_status.pack(pady=6)

        btns = tk.Frame(self.content, bg=BG_COLOR)
        btns.pack(pady=10)
        tk.Button(btns, text="📷 Foto", command=self._foto_aufnehmen,
                  bg=MEDIA_COLOR, fg="white", font=("Helvetica", 16, "bold"),
                  relief="flat", padx=18, pady=10).pack(side="left", padx=10)
        self.btn_video = tk.Button(btns, text="🎥 Video starten", command=self._video_toggle,
                                   bg=MEDIA_COLOR, fg="white", font=("Helvetica", 16, "bold"),
                                   relief="flat", padx=18, pady=10)
        self.btn_video.pack(side="left", padx=10)

        self._start_preview()

    def _foto_aufnehmen(self):
        try:
            os.makedirs(PICTURES_DIR, exist_ok=True)
            frame = self._last_frame if self._last_frame is not None else self.kamera.capture_frame()
            pfad = os.path.join(PICTURES_DIR, f"foto_{self._timestamp()}.jpg")
            frame.save(pfad)
            self.media_status.config(text=f"✓ Foto gespeichert: {os.path.basename(pfad)}", fg=OK_GREEN)
        except Exception as e:
            self.media_status.config(text=f"Fehler beim Speichern: {e}", fg=ERR_RED)

    def _video_toggle(self):
        if self._video_recording:
            self._video_stop()
        else:
            self._video_start()

    def _video_start(self):
        try:
            import cv2
            import numpy as np
        except Exception:
            self.media_status.config(
                text="Video benötigt OpenCV (cv2) – auf diesem System nicht verfügbar.",
                fg=ERR_RED)
            return
        try:
            os.makedirs(PICTURES_DIR, exist_ok=True)
            self._video_path = os.path.join(PICTURES_DIR, f"video_{self._timestamp()}.mp4")
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            self._video_writer = cv2.VideoWriter(self._video_path, fourcc, 15.0, self._video_size)
            if not self._video_writer.isOpened():
                raise RuntimeError("VideoWriter konnte nicht geöffnet werden")
        except Exception as e:
            self.media_status.config(text=f"Video-Start fehlgeschlagen: {e}", fg=ERR_RED)
            self._video_writer = None
            return

        self._video_recording = True
        self._video_thread = threading.Thread(target=self._video_loop, args=(cv2, np), daemon=True)
        self._video_thread.start()
        self.btn_video.config(text="⏹ Video stoppen", bg="#cc3333")
        self.media_status.config(text="🔴 Aufnahme läuft …", fg="#ff5555")

    def _video_loop(self, cv2, np):
        ziel_b, ziel_h = self._video_size
        intervall = 1.0 / 15.0
        while self._video_recording:
            t0 = time.monotonic()
            try:
                frame = self.kamera.capture_frame()
                self._last_frame = frame
                arr = np.array(frame.resize((ziel_b, ziel_h), Image.LANCZOS))  # RGB
                bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
                self._video_writer.write(bgr)
            except Exception:
                pass
            schlaf = intervall - (time.monotonic() - t0)
            if schlaf > 0:
                time.sleep(schlaf)

    def _video_stop(self, zeige_status=True):
        self._video_recording = False
        if self._video_thread is not None:
            self._video_thread.join(timeout=2.0)
            self._video_thread = None
        if self._video_writer is not None:
            try:
                self._video_writer.release()
            except Exception:
                pass
            self._video_writer = None
        if hasattr(self, "btn_video") and self.btn_video.winfo_exists():
            self.btn_video.config(text="🎥 Video starten", bg=MEDIA_COLOR)
        if zeige_status and self._video_path and hasattr(self, "media_status"):
            try:
                self.media_status.config(
                    text=f"✓ Video gespeichert: {os.path.basename(self._video_path)}", fg=OK_GREEN)
            except Exception:
                pass

    # ════════════════════════════════════════════════════════
    #  SCHLIESSEN
    # ════════════════════════════════════════════════════════
    def schliessen(self):
        self._stop_preview()
        if self._video_recording:
            self._video_stop(zeige_status=False)
        try:
            self.win.grab_release()
        except Exception:
            pass
        try:
            self.win.destroy()
        except Exception:
            pass
        if self.on_close:
            self.on_close()


# ════════════════════════════════════════════════════════════
#  EIGENSTÄNDIGER START (zum Testen)
# ════════════════════════════════════════════════════════════
def _standalone():
    from KIAssistenz import KameraManager, Erkennung, Objekterkennung
    kamera = KameraManager()
    kamera.start()
    erkennung = Erkennung()
    objekt_erkennung = Objekterkennung()

    root = tk.Tk()
    root.withdraw()

    def beenden():
        try:
            kamera.stop()
        except Exception:
            pass
        root.destroy()

    UserMode(root, kamera, erkennung, objekt_erkennung, on_close=beenden)
    root.mainloop()


if __name__ == "__main__":
    _standalone()
