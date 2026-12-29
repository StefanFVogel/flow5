# flow5-Kern ohne GUI (Headless) – Analyse und Build

Ergebnis von Issue #2 (Teil von Epic #1). Stand: flow5 v7.60, 2026-12-29.

## Ergebnis in Kürze

**Der Rechenkern ist bereits vollständig von der GUI getrennt.** Eine Trennung muss nicht durchgeführt werden.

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

### Laufergebnis

| Beispiel | Exit | Laufzeit [s] | Inhalt |
|---|---|---|---|
| XFoilRun | 0 | 2,3 | NACA-Profil, Typ-1-Polar (XFoil) |
| XFoilBatchRun | 0 | 4,9 | Multithreaded 2D-Polar-Mesh |
| PlaneRun1 | 0 | 12,1 | xfl-Flugzeug ohne Rumpf, **TE-Klappen**, Typ-2-Polar, viskos |
| PlaneRun2 | 0 | 12,2 | NURBS-Rumpf, konformes Mesh, Typ-2-Polar |
| PlaneRun3 | 0 | 3,1 | STL-Flugzeug, Typ-1-Polar |
| PlaneRun4 | 0 | 4,0 | Flugzeug + Polar aus XML (mit `<Flaps>`), Typ-1-Polar |
| PlaneRun5 | 0 | 0,3 | STL-Rumpf importieren (nur Aufbau, keine Analyse – so im Beispiel) |
| PlaneRun6 | 0 | 4,1 | STEP-Rumpf (OCC); Warnung „no SHELL“ wird per Stitching geheilt → gültiges Solid |

(20 Kerne, Docker, Release-Build.)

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

## Funktionen, die nur in `flow5-app` existieren

| Funktion | Ort | Abhängigkeit | Für Python-API nötig? |
|---|---|---|---|
| XML-Skript-/Batch-Ausführung (`XflScriptExec`, `XflScriptReader`, `XflExecutor`) | `flow5-app/modules/script/` | QtCore + QtConcurrent, Vorwärtsreferenz auf `MainFrame` | **Nein** – Python orchestriert direkt über die API. Für CLI-Kompatibilität mit vorhandenen XML-Skripten ggf. später in eine Library verschieben (eigenes Issue). |
| Batch-Dialoge (2D/3D) | `modules/xdirect/analysis/batch*`, `modules/xplane/analysis/batch*` | Widgets | Nein (Logik über API nachbaubar). |
| Partikelschwarm-Optimierer | `flow5-app/interfaces/optim/particle.*` | – | Optional; Optimierung ist in Python (scipy u. a.) ohnehin besser aufgehoben. |
| Darstellung/Graphen/OpenGL, SVG-Export | `interfaces/opengl`, `graphs`, `core/xflsvgwriter` | Widgets/OpenGL | Nein. |

Offen für #3: wie Klappen-Trimmung und Control-Polaren (T6/T7) im Kern abgebildet sind – das betrifft keine GUI-Trennung, sondern die API-Abdeckung.

## Bewertung „verschieben ja/nein“

Für den Weg Python-Bindings → Python-API → CLI/MCP muss **nichts** aus der App in die Libraries verschoben werden. Einziger Kandidat für später: die XML-Skript-Ausführung, falls die CLI bestehende flow5-XML-Skripte 1:1 ausführen soll.
