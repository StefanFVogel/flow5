# flow5-Kern ohne GUI (Headless) – Analyse und Build

Ergebnis von Issue #2 (Teil von Epic #1). Stand: flow5 v7.60, 2026-12-29.

## Ergebnis in Kürze

**Die Kern-Libraries sind GUI-frei und headless lauffähig. Die Trennung ist aber nicht vollständig:** einige Rechenfunktionen, die die GUI anbietet, sind nur in `flow5-app` implementiert (siehe [GUI-Funktionen → Kern](#prüfung-gui-funktionen--kern)). Eine große Trennungsarbeit ist nicht nötig, aber gezielte Verlagerungen einzelner Funktionen.

- `XFoil-lib`, `flow5-lib` und `flow5-io-lib` bauen und laufen ohne GUI, ohne Display und ohne `QT_QPA_PLATFORM`.
- Alle 8 `API_examples` bauen und laufen headless mit Exit-Code 0 – inklusive `PlaneRun1` mit Klappen.
- `flow5-lib` linkt **überhaupt kein Qt** (`CONFIG -= qt`). Nur `flow5-io-lib` (XML, Projektdateien) braucht `Qt6Core` – weder QtGui noch QtXml.
- Einzige nötige Quelländerung: `-Wsfinae-incomplete=0` (gibt es erst ab GCC 16) → `-Wno-sfinae-incomplete` in `flow5-io-lib.pro` und `flow5-app.pro` (gleiche Wirkung, wird von älteren GCC ignoriert).

## Reproduzierbarer Build (Docker, Fedora 43)

Fedora, weil die Upstream-`.pro`-Dateien Fedora-Pfade/Libs annehmen (`openblasp`, `/usr/lib64`, `/usr/include/opencascade`).

```bash
tools/headless/run.sh tools/headless/build.sh          # Libs (qmake6) + alle Beispiele (CMake)
tools/headless/run.sh tools/headless/run_examples.sh   # alle Beispiele headless ausführen
```

- Ausgabe: `build-headless/` (ignoriert); Libs + Header in `build-headless/prefix/`, Logs in `build-headless/logs/`.
- `run.sh` baut das Image `flow5-headless` bei Bedarf aus `tools/headless/Dockerfile`.
- Die Upstream-CMakeLists der Beispiele setzen `/usr/local`-Pfade per `set(... CACHE)`; `build.sh` übergibt das Präfix daher über `CXXFLAGS`/`LDFLAGS`, ohne die Beispieldateien zu ändern.

### Installierte Header von `flow5-io-lib`

`make install` kopiert `flow5-io-lib/api/*.h` flach nach `<prefix>/include/flow5/`. 13 dieser Header (z. B. `xmlplanepolarwriter.h`, `xmlfusereader.h`) inkludieren aber `<api/xflxmlwriter.h>` bzw. `<api/xflxmlreader.h>`, und einen Ordner `api/` gibt es im Präfix nicht. Wer gegen das Präfix baut und diese Header nutzt, braucht einen der beiden Wege (Entscheidung #9: dokumentieren statt 13 Upstream-Header ändern):

- **Quellbaum mitgeben:** `-I <repo>/flow5-io-lib`, dort liegt `api/`. So macht es `tools/headless/build.sh` für die Beispiele (`CXXFLAGS`).
- **Kompatibilitäts-Header:** eine Datei `api/xflxmlwriter.h` (bzw. `api/xflxmlreader.h`) mit `#include <xflxmlwriter.h>` in einem eigenen Include-Verzeichnis. So macht es `python/CMakeLists.txt` für die Bindings (`compat/`), damit das Wheel nur das Präfix braucht.

### Laufergebnis

| Beispiel | Exit | Laufzeit [s] | Inhalt |
|---|---|---|---|
| XFoilRun | 0 | 2,3 | NACA-Profil, Typ-1-Polar (XFoil) |
| XFoilBatchRun | 0 | 4,9 | Multithreaded 2D-Polar-Mesh |
| PlaneRun1 | 0 | 12,1 | xfl-Flugzeug ohne Rumpf, **TE-Klappen**, Typ-2-Polar, viskos |
| PlaneRun2 | 0 | 12,2 | NURBS-Rumpf, konformes Mesh, Typ-2-Polar |
| PlaneRun3 | 0 | 3,1 | STL-Flugzeug, Typ-1-Polar |
| PlaneRun4 | 0 | 4,0 | Flugzeug + Polar aus XML (mit `<Flap_settings>`), Typ-1-Polar |
| PlaneRun5 | 0 | 0,3 | STL-Rumpf importieren (nur Aufbau, keine Analyse – so im Beispiel) |
| PlaneRun6 | 0 | 4,1 | STEP-Rumpf (OCC); Warnung „no SHELL“ wird per Stitching geheilt → gültiges Solid |

(20 Kerne, Docker, Release-Build.)

Seit #3 zusätzlich `FlyingWingFlaps` (Nurflügel mit Elevons, Klappen-Sweep und Trimmung, Regressionstest mit Exit-Code) – siehe [flaps.md](flaps.md). Seit #5 `XFoilPolarTypes` (Profilpolaren T1–T4/T6 mit α-, CL-, Re- und Klappenwinkel-Sequenz; Referenz der Python-Tests).

## Abhängigkeiten (gemessen per `readelf -d`)

| Library | Direkte Abhängigkeiten |
|---|---|
| `libXFoil.so` | nur libstdc++/libm/libc |
| `libflow5-lib.so` | libXFoil, **OpenBLAS** (`libopenblasp`), **gmsh** 4.14, **OpenCASCADE** 7.9 (TKernel, TKMath, TKBRep, TKTopAlgo, TKDESTEP, TKShHealing, TKMesh, …) |
| `libflow5-io-lib.so` | libflow5-lib, libXFoil, OpenCASCADE (+TKDESTL, TKDEOBJ), **Qt6Core** |

Für Python-Wheels müssen OpenBLAS, gmsh, OCCT (≈20 TK-Libs) und Qt6Core mitgeliefert werden (auditwheel/delocate) – oder `flow5-io-lib` wird optional.

## Globale Zustände – Konsequenzen für Python/MCP

| Zustand | Ort | Konsequenz |
|---|---|---|
| Objekt-Datenbank (Foils, Polars, OpPoints, Planes, PlanePolars …) | `Objects2d::s_oa*`, `Objects3d` (prozessweite statische Vektoren, Rohzeiger) | Eine „Sitzung“ pro Prozess. Python-Wrapper muss Ownership/Lebensdauer an diese Stores koppeln (Objekte gehören nach `insertThis…` der Datenbank). |
| Einheiten | `Units::set…Unit()` + `globals::updateUnits()` | Prozessweit; die API sollte intern SI verwenden und Einheiten nur an der Oberfläche umrechnen. |
| Solver-Einstellungen | statische Member in `PlaneTask`, `Task3d`, `XFoilTask`, `LLTTask`, `PanelAnalysis` (z. B. viskose Schleife, zentrale Ableitungen) | Prozessweit; nicht pro Analyse setzbar → bei parallelen Läufen nicht mischen. |
| Abbruch | `Task3d::s_bCancel`, `XFoilTask::s_bCancel` (statisch) | Abbruch wirkt auf **alle** laufenden Tasks des Prozesses. |
| Threads | std::thread/async in Analysen, Mesh, Wing/Plane-Aufbau | Lange Läufe aus Python im Hintergrund-Thread mit freigegebenem GIL ausführen. |

**Folgerung für den MCP-Server (#7):** parallele, voneinander unabhängige Sitzungen nur über **getrennte Prozesse** (Worker-Prozess pro Sitzung), nicht über Threads in einem Prozess.

## Prüfung: GUI-Funktionen → Kern

Frage: Rufen alle Funktionen, die die GUI anbietet, nur den Kern auf – oder steckt Rechenlogik in `flow5-app`?

**Methode (heuristisch, kein vollständiger Code-Review):** `flow5-app` hat 299 `.cpp`-Dateien / ~167 000 Zeilen. Geprüft wurden (1) Dateien ohne Widget-Code, (2) Dateien nach Dichte mathematischer Funktionen und Schleifen, (3) Funktionsdefinitionen mit Rechen-Namen (`compute*`, `calc*`, `solve*`, `interpolat*`, `trim*`, `eigen*` …), (4) gezielt die Bereiche Stabilität/Zeitantwort, Strömungsfeld, Profil-Editoren, Trägheit, Flugzeug-Editor, Skript/Batch. Testcode (`flow5-app/test/`) und OpenGL-Demos ausgenommen.

### Befund: delegiert an den Kern (OK)

| Bereich | Beleg |
|---|---|
| Profil-Editoren (Klappe, Wölbung/Dicke, TE-Spalt, LE, Normalisieren, Repaneling, Interpolation, Skalieren, XFoil-Paneling) | rufen `Foil::setTEFlapData/setLEFlapData`, `foil::normalize/deRotate/setTEGap/interpolateFoils/scaleFoil`, `XFoil::pangen` – keine eigene Mathematik (`interfaces/editors/foiledit/`) |
| Flügel-Geometrie | `WingXflDlg::computeGeometry()` → `WingXfl::computeGeometry()/createSurfaces()` |
| Trägheit/Masse/Schwerpunkt | Dialoge zeigen nur `totalMass()`, `CoG_t()` aus dem Kern an |
| Geschwindigkeitsfeld (Vektoren) | `gl3dXPlaneView::compute*VelocityVectors` → `P3/P4Analysis::getVelocityVector`; App macht nur die Thread-Aufteilung |
| Eigenwerte/Eigenvektoren (Stabilität T7) | im Kern (`PlaneOpp`), App stellt dar |
| AVL-Export | `WingXfl::exportToAVL()` im Kern; App nur Dateidialog |

### Befund: Rechenlogik nur in der App (Lücken)

| Funktion | Ort | Relevanz |
|---|---|---|
| ~~**Zeitantwort auf Steuereingaben** („Forced response“: RK4-Integration der Zustandsmatrix mit AVL-Control-Historie, d. h. **Klappenausschlag über Zeit**) sowie Antwort auf Anfangsbedingungen~~ | ~~`modules/xplane/controls/stabtimectrls.cpp`~~ | **erledigt (#8):** jetzt `stability::forcedResponse` / `initialConditionResponse` / `modalResponse` in `flow5-lib`, siehe [time-response.md](time-response.md). Anfangsbedingungen werden analytisch berechnet, nicht per RK4 |
| ~~Modale Zeitantwort (Eigenmode als Zeitverlauf, analytisch aus Eigenwert/-vektor)~~ | ~~`modules/xplane/controls/stab3dctrls.cpp` (`getPosition`)~~ | **erledigt (#8):** jetzt `stability::modePosition` in `flow5-lib` |
| Stromlinien-Integration | `modules/xplane/analysis/streamlinemaker.cpp` (Integration in der App, Geschwindigkeit aus dem Kern) | niedrig – Visualisierung |
| XML-Skript-/Batch-Ausführung | `modules/script/` (`XflScriptExec`, `XflScriptReader`, `XflExecutor`; QtCore/QtConcurrent) | keine – XML wird nicht erweitert, Skript-Ausführung bleibt in der App (Entscheidung in #1) |
| Partikelschwarm-Optimierer | `interfaces/optim/particle.*` | niedrig – Optimierung besser in Python |
| Vorlagen-Geometrien (Zylinder-Rumpf, elliptischer Flügel) | `PlaneXflDlg::onInsertSTLCylinderFuse()`, `onInsertEllipticWing()` | niedrig – Komfortfunktionen |
| Referenzkurven (elliptische/Bell-Auftriebsverteilung) | `modules/xplane/xplane.cpp` Z. 805–855 | niedrig – nur Anzeige |
| Kurvenaufbereitung, SVG-Export, Darstellung | `interfaces/graphs`, `core/xflsvgwriter`, `interfaces/opengl` | keine – Darstellung |

### Grenzen der Prüfung

- Heuristisch: Rechenlogik ohne mathematische Funktionsaufrufe oder mit unauffälligen Namen kann übersehen sein. `xplane.cpp` (6 800 Z.), `xdirect.cpp` (4 500 Z.) und das Modul `xsail` (Segel/Boote, nicht im Fokus) wurden nur stichprobenartig gelesen.
- Belastbar wird die Aussage erst mit der **Abdeckungs-Matrix „GUI-Funktion → Python-API“** aus #5: jede Menü-/Dialogfunktion wird dort einem Kern-Aufruf zugeordnet oder als Lücke markiert.

## Bewertung „verschieben ja/nein“

- **Verschieben (vor/während #5):** Zeitantwort (forced response / Anfangsbedingungen, RK4) – zentral für Klappen-Flugdynamik am Nurflügel. Modale Zeitantwort gleich mit (#8). → **erledigt**, siehe [time-response.md](time-response.md).
- **Nicht verschieben:** XML-Skript-Ausführung, Stromlinien, Optimierer, Vorlagen-Geometrien, Referenzkurven, Darstellung.

**XML-Schnittstelle (Entscheidung 2026-12-29, #1):** Python ist die primäre Schnittstelle. XML bleibt unverändert nutzbar (Import/Export über die vorhandenen Reader/Writer, Skript-Ausführung in der App), wird aber nicht erweitert.
