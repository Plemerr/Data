#!/usr/bin/env python3
"""
Testskript zur Prüfung des physischen Tasters (Arcade-Button ARC BUTTON MC GN).
Praktikum Mikroelektronik (E2613) – SoSe 2026 – HTW Saar – Gruppe 1

Anschluss (Projektbericht Abschnitt 5.2):
    Schließer (NO) zwischen GPIO17 und GND.
    Interner Pull-up des Pi, kein externer Widerstand.

Gibt bei jedem Tastendruck eine Meldung im Terminal aus, damit die
Verdrahtung geprüft werden kann, bevor der Taster ins Hauptprogramm
eingebunden wird. Software-Entprellung über bounce_time = 0,08 s.

Aufruf auf dem Raspberry Pi:
    python3 taster_test.py
Beenden mit Strg+C.
"""

from gpiozero import Button
from signal import pause

b = Button(17, pull_up=True, bounce_time=0.08)
b.when_pressed  = lambda: print("gedrueckt")
b.when_released = lambda: print("losgelassen")

print("Taster druecken ... (Strg+C beendet)")
pause()
