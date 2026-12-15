# ⛳ Swing Lab – Golfschwung-Analyse (MVP, Phase 1)

Web-App zur Golfschwung-Analyse, nutzbar auf **Mac und iPhone** im Browser. Läuft komplett lokal auf deinem Mac:
Video hochladen → Pose-Tracking → Kontrollbilder prüfen → Kennzahlen, Pro-Vergleich und Coaching-Feedback →
**Coach-Video (MP4)**, **Session-Video (MP4)** und **One-Page-Report (PDF)**.

---

## 1. Schnellstart auf dem Mac

Voraussetzung: **Python 3.10 oder neuer** (prüfen mit `python3 --version`).
Fehlt es: `brew install python@3.12` (oder Installer von python.org).

```bash
cd swing-lab
./start.sh
```

Beim ersten Start wird eine virtuelle Umgebung (`.venv`) angelegt und alles installiert (1–3 Min.).
Das Pose-Modell von MediaPipe (~9 MB) lädt beim ersten Start automatisch herunter.
**ffmpeg wird mitgeliefert** (über `imageio-ffmpeg`) – Homebrew ist dafür nicht nötig.

Danach im Browser öffnen: **http://localhost:8000**

Beenden: `Ctrl + C`. Anderer Port: `PORT=8080 ./start.sh`.

## 2. Vom iPhone aus nutzen (gleiches WLAN)

1. `./start.sh` zeigt beim Start die Adresse für das iPhone an, z. B. `iPhone: http://192.168.178.23:8000`.
   (Manuell: `ipconfig getifaddr en0`)
2. Auf dem iPhone in **Safari** diese Adresse öffnen.
3. Beim ersten Mal fragt macOS evtl. „Python eingehende Verbindungen erlauben?“ → **Erlauben**.
   Falls die Seite nicht lädt: Systemeinstellungen → Netzwerk → Firewall → Python erlauben.
4. Tipp: In Safari „Teilen → Zum Home-Bildschirm“ – dann startet die App wie eine native App.

Auf dem iPhone kannst du im Upload-Feld direkt **aus der Mediathek wählen oder neu filmen**. iPhone-Videos
(HEVC/MOV, Hochformat, 60/120/240 fps) werden automatisch normalisiert.

## 3. So benutzt du die App

| Schritt | Was passiert |
|---|---|
| **1 Setup** | Spieler wählen/anlegen, **Körpergröße in cm** (Umrechnung in Zoll/Fuß wird angezeigt), Video, Perspektive (Face-On / Down-the-Line), Einzel-Clip oder Range-Session. Erweitert: jedes n-te Frame (Standard 3), Tracking-Engine. |
| **2 Tracking** | Pose je n-tem Frame (13 Gelenkpunkte: Nase, Schultern, Ellbogen, Handgelenke, Hüften, Knie, Knöchel), Schwungerkennung, dann **jeder Schwung noch einmal mit voller Bildrate** (zeitliches Tracking), Glättung & Plausibilitäts-Checks (siehe unten), Kalibrierung, Schläger & Ball. |
| **3 Sichtprüfung** | Kontroll-Standbilder (Ansprechen / Top / Treffmoment je Schwung) mit eingezeichneten Linien + Tracking-Details. Erst wenn alles passt: „Bewertung starten“ – sonst Einstellungen ändern und neu tracken. |
| **4 Ergebnis** | Session-Score, 2 Stärken, 1 wichtigster Tipp, 2-Zeilen-Stilvergleich, 3 Drills · **Zahlen**: 1 Zeile pro Schwung, bester/schwächster markiert, Ein-Zeilen-Zusammenfassung · **Pro-Vergleich** mit Ampel, Messmethode und Quelle · **Export** der 3 Dateien. |

**Aufnahme-Tipps:** Stativ, ganzer Körper inkl. Füße und Schläger im Bild, gutes Licht, Video beginnt vor dem
Ausholen. Face-On ist am besten für Kopfbewegung und Tempo, Down-the-Line für Rückenwinkel und Knie.
60 fps oder mehr verbessert die Tempo-Messung.

## 4. Was läuft echt – und was ist Platzhalter? (Transparenz)

Auch in der App unter **Einstellungen → Funktionsstatus** sichtbar; MOCK-Ergebnisse sind in UI, Videos und PDF rot markiert.

| Funktion | Status Phase 1 | Ausbau (Phase 2+) |
|---|---|---|
| Pose-Tracking (MediaPipe Pose Landmarker, CPU, lokal) | ✅ **echt** | GPU-Worker, genauere Modelle (z. B. RTMPose) |
| MOCK-Tracking (synthetischer Golfer) | 🟠 **Mock** – nur Fallback/Demo/Tests, wenn MediaPipe fehlt oder explizit gewählt | – |
| Schwungerkennung, Phasen, Feinanalyse, Session-Nummerierung | ✅ echt | ML-Phasenerkennung (z. B. GolfDB-SwingNet) |
| Kalibrierung über Körpergröße | ✅ echt (Beinlänge ÷ 0,491, Anthropometrie nach Winter) | Referenzobjekt / Mehrkamera |
| Spine Angle, Knee Bend, Kopfbewegung, Tempo-Ratio | ✅ echt (2D bzw. MediaPipe-3D je Perspektive, Methode wird angezeigt) | Mehrkamera-Fusion |
| Hüft-/Schulterdrehung | 🟡 **Schätzung** aus 1 Kamera (Winkel aus scheinbarer Linienbreite) | Face-On + DTL synchron fusionieren |
| Schläger-Tracking | 🟡 **Bildanalyse** (Schaftlinien in allen Richtungen, zeitlich optimiert, Kalman-geglättet); verdeckte Phasen interpoliert, sonst Heuristik (Führungsarm + Handgelenkwinkel) | trainiertes Schlägerkopf-/Schaft-Modell |
| Ball-Tracking | 🟡 **Heuristik** (Hough-Kreise in Ansprechposition) | Ballflug, Launch-Daten |
| Pro-Referenzwerte | 🟡 **lokal** (`sports/golf/references.json`, mit Quellenangaben, pro Mandant überschreibbar) | Live-Web-Recherche (`WebResearchReferenceProvider` vorbereitet) |
| Linkshänder | ✅ echt: Messung & Pro-Vergleich in Rechtshänder-Norm (Spiegelung an der Hochachse); Videos/PDF optional gespiegelt exportierbar | – |
| Pro-Vorbild nach Körperbau | 🟡 **lokal** (`sports/golf/pros.json`): Match aus Größe, Statur, Spannweite; Pro-Merkmale nur mit Quelle, **keine erfundenen Gradzahlen** je Pro | Live-Recherche / lizenzierte 3D-Pro-Daten |
| Handweg (Weite des Rückschwungs) | 🟡 **Schätzung** (2D-Bogenlänge, Tiefe fehlt → zu klein; nur für eigene Schwünge untereinander) | Mehrkamera |
| Coaching-Texte & Drills | 🟡 **regelbasiert** (einfache Sprache, keine medizinischen Ratschläge) | optional KI-formuliert (`FeedbackProvider`) |
| Coach-Video, Session-Video (1080×1350, H.264), PDF-Report | ✅ echt | Vorlagen pro Mandant |
| Mandanten, Rollen, Branding | ✅ Datenmodell + Mandantenwechsel + Branding; Login = Dev-Modus | echter Login (OIDC), Einladungen, Rollenverwaltung |
| Mehrere Videos/Perspektiven pro Session, Video-Historie | ✅ Datenmodell + Historie je Spieler | synchronisierte Mehrkamera-Ansicht |
| Coach-Kommentare | 🟣 API vorhanden (`/api/analyses/{id}/comments`) | UI |
| Weitere Sportarten | 🟣 Plugin-Interface vorhanden | Tennis, Baseball … |
| Cloud-Storage, Job-Queue | 🟣 Interfaces (`StorageBackend`, `JobRunner`) | S3/R2, Redis/Cloud-Worker |

### Ruhige Linien: Abtastung, Glättung, Plausibilitäts-Checks

Damit Körperlinien und Schlägerpfad nicht „springen“, arbeitet das Tracking in mehreren Stufen:

1. **Volle Bildrate im Schwung:** Grob wird jedes n-te Frame getrackt (schnell). Jeder gefundene Schwung
   (Ansprechen − 0,3 s … Ende + 0,5 s) wird danach mit **jedem Frame** im Video-Modus von MediaPipe getrackt –
   das Modell nutzt dabei die Vorframes und ist dadurch deutlich stabiler als Einzelbilder.
2. **Plausibilitäts-Checks:** vertauschte linke/rechte Körperseite wird erkannt und korrigiert; Gelenkpunkte mit
   unmöglicher Knochenlänge (z. B. Handgelenk springt 80 px weg) werden verworfen.
3. **Kalman-RTS-Glätter** (vorwärts + rückwärts, Bewegungsmodell mit konstanter Beschleunigung, Sichtbarkeit als
   Messgenauigkeit): Rauschen weg, schnelle Bewegungen bleiben erhalten (Handgelenke dürfen schneller sein als
   Hüfte oder Kopf). Einzelne Ausreißer (> 5 σ) werden übersprungen. Lücken werden nur bis 0,5 s überbrückt.
4. **Schläger:** Schaft-Kandidaten werden in jedem Frame in *allen* Richtungen durch den Griff gesucht
   (Unterarm-Kanten ausgeschlossen, Hell/Dunkel-Kanten wie Horizont oder Fairway-Streifen über das
   Helligkeitsprofil quer zur Linie aussortiert). Eine **dynamische Programmierung** wählt über den ganzen
   Schwung die zeitlich stimmigste Folge (der Schlägerkopf darf nur so schnell springen, wie es die
   Handgeschwindigkeit erlaubt). Geglättet wird der Schlägerkopf als **Vektor** relativ zum Griff, nicht als
   Winkel – zeigt der Schaft auf die Kamera zu (Ende Rückschwung, Top bei Down-the-Line), wird er im Bild nur
   kürzer statt falsch herum zu drehen. Kurze Lücken (≤ 0,1 s) überbrückt der Kalman-Glätter, längere verdeckte
   Abschnitte zwischen zwei sichtbaren Schaftlagen werden geradlinig interpoliert; davor/danach blendet die
   Arm-Heuristik weich ein.
5. **Rückschwung-Start** aus der Bildbewegung am Schlägerkopf (die Hände bewegen sich anfangs kaum).
6. Der Schlägerkopf-Pfad im Coach-Video wird zwischen den Frames als Kreisbogen gezeichnet.

Testclip (Down-the-Line, 60 fps), vorher → nachher: Schlägerkopf-Ruckeln (99. Perzentil) 355 px → ~60 px,
Hand-Ruckeln 22 → 14 px; Tempo 2,9 : 1 (Rückschwung-Start jetzt am Schlägerkopf erkannt).

## 5. Tech-Stack

- **Backend:** Python, FastAPI, SQLModel/SQLite, MediaPipe Pose, OpenCV, NumPy, Pillow, ReportLab, ffmpeg (über `imageio-ffmpeg`)
- **Frontend:** No-Build-SPA (Vanilla-JS-ES-Module, mobile-first CSS) – wird vom Backend ausgeliefert → **ein Startbefehl**
- **Videos:** H.264/yuv420p mit `faststart` → direkt auf iPhone abspielbar & teilbar

## 6. Architektur & Ordnerstruktur

```
swing-lab/
├── start.sh                    # Start (venv, Installation, LAN-Adresse)
├── requirements*.txt
├── frontend/                   # SPA: index.html, css/, js/views/*
├── backend/app/
│   ├── main.py                 # FastAPI-App + Auslieferung des Frontends
│   ├── config.py               # alle Einstellungen per ENV (Phase-2-Schalter)
│   ├── core/
│   │   ├── tenancy.py          # RequestContext: Mandant + User + Rolle (Dev-Modus → später OIDC)
│   │   ├── storage.py          # StorageBackend (Local; S3 in Phase 2), Pfade tenants/<id>/…
│   │   └── jobs.py             # JobRunner (Thread-Pool; Queue/Worker in Phase 2)
│   ├── db/                     # Modelle: Tenant, User, Membership, Player, TrainingSession,
│   │                           #          Video (Perspektive), Analysis, Export, Comment
│   │   └── repo.py             # TenantRepo erzwingt tenant_id-Filter bei jedem Zugriff
│   ├── pipeline/               # sportartneutral
│   │   ├── video_io.py         # Normalisieren (Proxy), Frames lesen, MP4 schreiben
│   │   ├── pose/               # PoseProvider-Interface, MediaPipe, Mock, Registry
│   │   ├── track.py            # PoseTrack (Interpolation, Glättung, Persistenz .npz)
│   │   ├── smoothing.py        # Seitentausch, Knochenlängen-Check, Kalman-RTS-Glätter
│   │   ├── calibration.py      # Größe → px/cm
│   │   ├── objects/club_ball.py
│   │   ├── tracking.py         # Stufe 1 (Tracking + Kontrollbilder)
│   │   └── render/             # Overlays, Standbilder, Seitenpanel, Coach-/Session-Video
│   ├── sports/
│   │   ├── base.py             # SportPlugin-Interface (Segmente, Metriken, Referenzen, Feedback, Drills)
│   │   └── golf/               # phases.py, metrics.py, references.json, drills.json, feedback.py
│   ├── services/               # Workflow (analysis_service), Bewertung (evaluation), Referenz-Provider
│   ├── report/pdf_report.py    # One-Page-Report
│   └── api/routes.py           # REST-API
└── tests/                      # Pipeline-Genauigkeit (Mock-Sollwerte), Mandantentrennung, API-Workflow
```

**Datenfluss:** Upload → `Video` (Original + normalisierter Proxy) → Job *Tracking* → `track.npz` + `tracking.json`
+ Kontrollbilder → Nutzer bestätigt → Job *Bewertung* → `results.json` → Jobs *Export* → MP4/PDF.
Jobs erhalten nur IDs und lesen alles aus DB/Storage → ohne Umbau in separate Worker verschiebbar.

**Mandantentrennung:** Jede Tabelle hat `tenant_id`, alle Zugriffe laufen über `TenantRepo`; Dateien liegen
unter `data/assets/tenants/<tenant_id>/…`. Mandant wird per Header `X-Tenant` gewählt (in der App: Einstellungen →
Organisation). Branding (Brand-Name, Akzentfarbe) wirkt auf UI, Videos und PDF-Footer.

**Neue Sportart:** `sports/<id>/` mit `SportPlugin`-Unterklasse anlegen und in `sports/registry.py` registrieren.

**Linkshänder:** Spieler als „Linkshänder“ anlegen. Für Messung und Pro-Vergleich wird die Pose-Zeitreihe an der
Hochachse gespiegelt (x → 1−x, linke ↔ rechte Gelenke, `PoseTrack.mirrored()`), sodass alle Referenzen für
Rechtshänder direkt gelten. Das Originalvideo bleibt ungespiegelt; im Export-Tab „Gespiegelt exportieren“
erzeugt Coach-/Session-Video und PDF-Standbilder als Rechtshänder-Ansicht (ideal neben Pro-Videos).

**Pro-Vorbilder:** Im Spielerprofil Statur und (optional) Spannweite eintragen. Die App sortiert die Pros in
`sports/golf/pros.json` nach Körperbau-Ähnlichkeit (Größe 50 %, Statur 30 %, Armlänge 15 %, gleiche Schlaghand 5 %)
und zeigt das Vorbild im Pro-Vergleich und im PDF. Eigenes Vorbild im Profil wählbar. Pro-Profile mit
`verified: false` stammen aus allgemeinen Profilangaben – bitte prüfen. Eigene Pros pro Mandant:
`data/assets/tenants/<id>/references/golf_pros.json` (gleiche Struktur).

**Referenzwerte anpassen:** `backend/app/sports/golf/references.json` (global) oder in der App unter
Einstellungen → „Werte für diesen Mandanten überschreiben“.

## 7. Tests

```bash
source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q tests
```

Die Tests prüfen u. a., dass Schwünge des synthetischen Golfers (bekannte Sollwerte für Tempo, Hüft- und
Schulterdrehung) in Face-On und Down-the-Line korrekt gefunden und gemessen werden, dass ein gespiegelter
Linkshänder-Schwung dieselben Werte liefert wie der Rechtshänder-Schwung, dass das Pro-Matching passt, dass Mandanten
getrennt sind und dass der komplette Workflow inkl. aller drei Exporte funktioniert. `test_smoothing.py` prüft
Kalman-Glätter (Rauschen, Ausreißer, Lücken), Knochenlängen-Check, Seitentausch und die Schaft-Auswahl.

## 8. Bekannte Grenzen (MVP)

- Alle Messwerte sind **Schätzungen aus einem 2D-Video**; Drehwinkel aus nur einer Kamera sind am ungenauesten.
- Bei 30 fps entspricht 1 Frame ≈ 5 % des Abschwungs → Tempo-Ratio ±0,2. Höhere Bildrate hilft.
- „Top“ = Ende der kurzen Pause der Hände oben (Übergang). Die Plateau-Mitte hatte bei Spielern mit Pause am Top
  das Tempo zu niedrig gemessen (Testclip: 2,0 statt 2,9).
- Schläger am **Top bei Down-the-Line** meist verdeckt bzw. stark verkürzt: dort wird interpoliert, nicht gemessen.
  Im späten Finish (Schläger hinter dem Rücken) greift wieder die Arm-Heuristik.
- Waggle/Forward-Press direkt vor dem Rückschwung kann den erkannten Startzeitpunkt leicht verschieben
  (in der Sichtprüfung kontrollierbar).
- Jobs laufen im Server-Prozess: Ein Neustart während einer Analyse bricht sie ab (Status „Fehler“, neu starten).
- Kein Login (Dev-Modus) – nur im eigenen WLAN betreiben.
- Keine medizinische Beratung; Drills sind allgemeine Golf-Übungen.
