# Python-API für flow5 – Design (Issue #5)

Teil von Epic #1, baut auf #4 (`flow5._core`, PRs #13/#15), #3 (`docs/flaps.md`, Referenzfall `FlyingWingFlaps`) und #8 (`docs/time-response.md`) auf.

**Status:** Entscheidungen E1–E7 am 2026-12-29 wie vorgeschlagen getroffen (Stefan). Umgesetzt: Teil-PR 1 (Geometrie), Teil-PR 2 (Polaren T1–T8, Ergebnisse), Teil-PR 3 (Trimmung, Zeitantwort), Teil-PR 4 (`.fl5`/XML-I/O, Abdeckungs-Matrix, Notebook), Teil-PR 5 (2D-Polaren T1–T4/T6; Benennung am 2026-12-30 entschieden: Präfix `Foil…`, `create_foil_polar`, `run_foil`, `FoilResults`). Abweichungen von der Skizze: `flow5.build_plane(...)` statt `Plane.build(...)` (`Plane` ist die C++-Handle-Klasse); Polaren sind reine Beschreibungen ohne Flugzeug, `create_polar(plane, spec, name)` legt sie im Kern an, `run(plane, polar, values)` rechnet. Trimmung und Zeitantwort: `trim(plane, t7, target, bracket)` statt `trim(t7, …)`, mehrere Controls als `forced_response(controls={name: verlauf}, …)`; statt eines `StabilityPoint`-Handles kopiert das Ergebnis die Daten des Punkts, die Zeitantwort baut daraus einen Kern-`PlaneOpp` neu auf.

## Ziele und Rahmen

- Mehrfach-Automatisierung (Sweeps, Optimierung, KI-Nutzung über #6/#7) **ohne XML-Zwischendateien**.
- XML nur über die vorhandenen Reader/Writer (Entscheidung #1); neue Fähigkeiten (Scharniere, Trimm-Inverse, Zeitantwort) nur in Python.
- Keine Kern-Änderung. Die Bindings (`python/src/bindings/*.cpp`) rufen nur die vorhandene C++-API auf.
- Einheiten: **SI, Winkel in Grad** an der Python-Oberfläche (wie in #4). Zeitantwort-Zustände bleiben SI/rad wie im Kern, Namen tragen die Einheit, wo sie von Grad abweicht (`q_rad_s`).

## Schichten

| Schicht | Inhalt | Sprache |
|---|---|---|
| `flow5._core` | Handles auf Kern-Objekte (Name + Sitzungsnummer, siehe `python/README.md`), dünne Wrapper um `Foil`, `Polar`, `PlaneXfl`, `PlanePolar`, `PlaneTask`, `stability::*` | C++ (nanobind) |
| `flow5` | pythonische Oberfläche: Beschreibungsobjekte (Dataclasses), Flugzustand, Trimmung, Ergebnisse als NumPy/pandas, Zeitantwort | Python |

Grundsatz: **Alles, was der Kern kann, geht durch `_core`; alles, was der Kern nicht kann (Trimm-Inverse, Überlagerung, Mischungs-Helfer), ist reines Python** über `_core`.

## Was der Kern bietet (geprüft)

| Bereich | Kern-API | heute in `_core` (#4) |
|---|---|---|
| Profile | `Objects2d::makeNacaFoil`, `foil::readFoilFile`, `Foil::interpolate`, `rePanel`, `setTEFlapData`, `setLEFlapData`, `exportFoilToDat` | NACA, `.dat`, `repanel`, TE-Scharnier |
| 2D-Polaren | `Objects2d::createPolar(type T1–T4/T6, spec, Mach, NCrit, xtr)`, `Polar::setTEFlapAngle` | T1 (Stand vor #5) |
| Flügel | `PlaneXfl::addWing(Main/Elevator/Fin/Other)`, `WingSection::set{YPosition,Chord,XOffset,Dihedral,Twist,NX,NY,…,Left/RightFoilName}`, `insertSection` | nur aus XML |
| Rumpf | `PlaneXfl::makeNewFuse`, NURBS-Spanten; XML-Reader `xmlfusereader` | nur aus XML, Gmsh-Mesh |
| Massen | `inertia().setStructuralMass`, `appendPointMass` | nur aus XML |
| 3D-Polaren | `PlanePolar::setType(T1–T8)`, Methode, Referenzmaße, viskos, `flapCtrls`, `addAVLControl`, `m_AngleRange` (T6), Masse/Schwerpunkt | T1 aus XML, Klappenwinkel |
| Lauf | `PlaneTask::setOppList` (T1–T5), `setCtrlOppList` (T6), `setStabOppList` (T7), `cancelTask` | T1 |
| Ergebnisse | `PlaneOpp::aeroForces`, `WOpp(iw).m_FlapMoment`, `m_SD` (Stabilitäts-/Steuerableitungen), `m_ALong/m_ALat/m_BLong/m_BLat`, Eigenwerte/-vektoren; `PlanePolar::variable` (57 Größen) | CL/CD/Cm, Scharniermomente, Polar-Tabelle |
| Zeitantwort | `stability::forcedResponse`, `initialConditionResponse`, `modalResponse`, `modePosition` (#8) | – |
| I/O | `io::importPlaneFromXML`, `importAnalysisFromXML`, XML-Writer (Plane, Polar); `io::saveProject`/`loadProject` (`.fl5`, enthält Scharniere) | Import Plane/Polar |

Bekannte Kern-Grenzen, die die Python-API meldet statt umgeht (Kern unverändert): Viskoser Widerstand mit Klappen ist interpoliert immer und „on the fly“ bei T6/T7 nicht verlässlich, weil `PlaneTask` die gespeicherten Klappenwerte (T7: Verstärkungen, T6: null) statt der Ausschläge übergibt (#9). `create_polar` warnt in diesen Fällen.

## Vorgeschlagene Oberfläche (Skizze)

```python
import flow5 as f5

# --- Profile -----------------------------------------------------------
root  = f5.Foil.naca(10, panels=200, name="NACA 0010"); root.repanel(150, 0.7)
elev  = f5.Foil.naca(10, panels=200, name="NACA 0010 elevon"); elev.repanel(150, 0.7)
elev.set_te_flap(x_hinge=0.75)                     # Scharnier am Profil (keine XML-Erweiterung)
mid   = f5.Foil.interpolate(root, elev, 0.5, name="mix")   # ohne Scharniere

# --- Geometrie (E1: deklarativ) ---------------------------------------
wing = f5.WingSpec(name="Main wing", sections=[
    f5.Section(y=0.00, chord=0.30, offset=0.00, twist= 0.0, foil=root, nx=12, ny=7),
    f5.Section(y=0.40, chord=0.24, offset=0.18, twist=-1.0, foil=elev, nx=12, ny=13),
    f5.Section(y=1.00, chord=0.15, offset=0.45, twist=-4.0, foil=elev),
], structural_mass=0.40)
plane = f5.build_plane("Flying wing", wings=[wing],
                       point_masses=[f5.PointMass(0.45, (0.21, 0, 0), "Payload")])
plane.flaps            # [Flap(wing=0, index=0, name="Main wing_flap_1", side="left"), …]

# --- Klappen & Mischung (E3) -------------------------------------------
elevons = f5.Mix("pitch", {"Main wing_flap_1": +1, "Main wing_flap_2": +1})
aileron = f5.Mix("roll",  {"Main wing_flap_1": +1, "Main wing_flap_2": -1})

# --- Polaren (E2) --------------------------------------------------------
t1 = f5.create_polar(plane, f5.FixedSpeedPolar(velocity=15.0, flaps={"Main wing_flap_1": -3, "Main wing_flap_2": -3}), "T1")
t7 = f5.create_polar(plane, f5.StabilityPolar(flap_gains=elevons, controls=[elevons, aileron]), "T7")
res = f5.run(plane, t7, [-6, -4, -2, 0])           # -> PlaneResults (NumPy, optional pandas)
res.table["alpha"], res.points[0].stability.derivatives["Cma"], res.points[0].stability.eigenvalues

# --- Flugzustand & Trimmung (E4) ----------------------------------------
state = f5.trim(plane, t7, target=f5.Velocity(9.0), bracket=(-6.0, 0.0))
state.control, state.alpha, state.velocity, state.flaps   # Klappenwinkel je Klappe [°]

# --- Zeitantwort (E6) -----------------------------------------------------
resp = state.forced_response({"pitch": [(0, 0), (0.2, 1), (0.8, 1), (1.0, 0)]}, duration=10.0, dt=0.01)
resp.time, resp["u"], resp["w"], resp["q"], resp["theta"]  # SI / rad
```

## Trimm-Inverse (fehlt im Kern, #3)

- Der Kern löst je Steuerwert *c* (T7): α_trim(c) mit Cm = 0, V_trim(c) aus Gewicht = Auftrieb; Klappe = Verstärkung × *c*.
- Python sucht *c* so, dass eine Zielgröße erreicht wird: `g(c) = V_trim(c) − V_ziel` (bzw. CL oder α). Verfahren: **Regula falsi (Illinois) auf T7-Einzelpunkten** im Intervall des Aufrufers (Vorzeichenwechsel nötig; ohne SciPy-Abhängigkeit). Jeder Funktionswert ist ein echter Kern-Lauf, das Ergebnis also „identisch zum Kern“ bis auf die Toleranz der Nullstelle (1e-3 im Steuerwert).
- Punkte ohne Trimmlösung (Kern: „Unsuccessful attempt to trim“, beim Nurflügel für δ > 0) liefern keinen Funktionswert → klare Fehlermeldung mit dem gültigen Bereich.
- Variante „Cm = 0 bei festem α und fester V“ über T1-Läufe (Nullstelle in δ) ist ebenso möglich (E4).

## Zeitantwort (#8)

- Bindings für `stability::forcedResponse/initialConditionResponse/modalResponse/modePosition` am T7-Ergebnispunkt.
- Der Kern rechnet **ein AVL-Control pro Lauf** (Entscheidung zu #8). Mehrere Controls gleichzeitig: Das System dy/dt = A·y + B·u ist linear und RK4 ist eine lineare Abbildung in (y, u) → die **Summe der Einzelantworten ist (bis auf Rundung) gleich der Antwort auf alle Eingaben zugleich**. Umgesetzt (E6): `FlightState.forced_response` rechnet je Control einen Kern-Lauf und summiert; Test gegen RK4 mit allen Eingaben zugleich.
- Die Kern-Funktionen lesen vom Punkt nur Polartyp, V, die Zustandsmatrizen A/B und die Eigenwerte/-vektoren. `StabilityResult` kopiert genau diese Daten, die Bindings bauen daraus für jeden Aufruf einen `PlaneOpp` neu auf – kein zusätzliches Handle, keine Lebensdauer-Kopplung an die Polare.

## Abdeckung: GUI-Funktion → Python-API

Stand Teil-PR 5. ✓ = in Python, ◐ = teilweise, – = nicht gebunden (mit Grund). Geprüft gegen die Module von `flow5-app` (`xdirect`, `xplane`, `xsail`, `script`, `interfaces/editors`, `interfaces/exchange`, `interfaces/optim`).

| GUI-Bereich | Funktion | Python | Anmerkung |
|---|---|---|---|
| Profile (`foiledit`) | NACA, `.dat` laden, Umpanelung, Interpolation | ✓ | `Foil.naca`, `Foil.from_dat`, `repanel`, `Foil.interpolate` |
| | TE-/LE-Scharnier | ✓ | `set_te_flap`, `set_le_flap`, `te_hinge`/`le_hinge` |
| | `.dat`-Export | ✓ | `Foil.to_dat` |
| | Splines, Wölbung/Dicke, LE-Radius, TE-Spalt, Normieren, Skalieren, Koordinaten-Editor | – | Werkzeuge zum Formen; in Python über eigene Koordinaten + `.dat` (`Foil.from_dat`) erreichbar. Kandidat für ein Folge-Issue, falls gebraucht |
| 2D-Analyse (`xdirect`) | T1-Polare, α-Sequenz (XFoil) | ✓ | `Polar.fixed_speed`, `run_xfoil` |
| | T2/T3/T4/T6, CL-Sequenz, 2D-Klappenwinkel | ✓ | `FoilFixedSpeedPolar` … `FoilControlPolar`, `create_foil_polar`, `run_foil(…, cl_sequence=True)`, `flap_angle`; `control` = Klappenwinkel des Punkts |
| | Batch über mehrere Re/Profile | ◐ | Python-Schleife über `Polar.fixed_speed` + `run_xfoil` |
| | Operating Points (Cp, Grenzschicht) | – | `run_xfoil` verwirft die OpPoints (Speicher); Kandidat für ein Folge-Issue |
| | Polar-Export CSV | ✓ | `Polar.export_csv`, `Polar.data` |
| Flugzeug (`planeedit`, `wingedit`) | Flügel, Sektionen, Verteilungen, Höhen-/Seitenleitwerk, Massen | ✓ | `WingSpec`, `Section`, `PointMass`, `build_plane` (E1) |
| | Klappen (aus Profil-Scharnieren) | ✓ | `Plane.flaps` (E3) |
| | Verschieben/Drehen/Skalieren | ◐ | deklarativ: geänderte Beschreibung neu bauen; `WingSpec.position`, `rx`, `ry` |
| Rumpf (`fuseedit`) | NURBS-Rumpf | ✓ | `FuseSpec`, `Frame`, `build_plane(fuse=…)`, im Fall `plane.fuse` samt Rück-Export (#22; CLI/MCP mit Standardnetz), außerdem aus Flugzeug-XML oder `.fl5`; Rumpf-Mesh `Plane.mesh_fuse`. FlatFace-/Sections-Rümpfe nicht gebunden |
| | STL-/OCC-Rumpf, STL-Flugzeug | – | Import über `flow5-io-lib` vorhanden, aber ohne Handle-Modell; `load_project` überspringt STL-Flugzeuge |
| 3D-Analyse (`xplane`) | Polaren T1–T8 | ✓ | eine Klasse je Typ (E2), `create_polar`, `run`, `run_points` |
| | Methoden VLM1/VLM2/Quads/Tri-linear/Tri-uniform, viskos, Bodeneffekt, Referenzmaße, Trägheit | ✓ | `PlanePolarSpec` |
| | LLT | – | nicht gebunden: LLT ist im Kern ein eigener Task (`LLTTask`) neben `PlaneTask`; bei Bedarf Folge-Issue |
| | Batch | ◐ | Python-Schleife |
| | Ergebnisse: Beiwerte, Scharniermomente, Spannweitenverteilung, Polar-Tabelle | ✓ | `PlaneOpp`, `PlaneResults` (NumPy, pandas optional, E5) |
| | Cp-/Panel-Daten, Stromlinien, 3D-Ansicht | – | Darstellung; Panel-Daten wären über `exportAllPOpps` erreichbar, bewusst nicht gebunden |
| Stabilität (`xplane`) | Derivate, Zustandsmatrizen, Eigenwerte/-vektoren | ✓ | `StabilityResult` |
| | Zeitantwort, Modenanimation | ✓ | `FlightState.forced_response/initial_response/modal_response/mode_position`; mehrere Controls per Überlagerung (E6) |
| | Trimm-Inverse (Ziel-V/CL/α) | ✓ | neu, nicht in der GUI: `trim`, `TrimSolver` (E4) |
| Boote/Segel (`xsail`) | Segel, Rümpfe, Boot-Polaren | – | nicht Teil des Auftrags von #5 (Profile, Flugzeuge, Klappen, Trimmung) |
| Optimierung (`interfaces/optim`) | Partikelschwarm | – | in Python mit SciPy & Co. über `build_plane`/`run` einfacher; nicht gebunden |
| Dateien | `.fl5` laden/speichern | ✓ | `save_project`, `load_project` (E7) |
| | Flugzeug-/Polar-XML Import | ✓ | `Plane.from_xml`, `PlanePolar.from_xml` |
| | Flugzeug-/Polar-XML Export | ✓ | `Plane.to_xml` (Profile per Name + `<Profil>.dat` daneben, ohne Scharniere), `PlanePolar.to_xml`; vorhandene Writer. Die `.dat`-Dateien schreibt die Bindung selbst: Verweise per Name lassen beim Wiedereinlesen die Profile (mit Scharnieren) in der Datenbank unverändert, Verweise auf Dateien würden sie ersetzen |
| | STL-/CAD-Export | – | Darstellung/Fertigung, außerhalb von #5 |
| Skripte (`script`) | XML-Skripte (`xflexecutor`) | – | bleibt in `flow5-app` (Entscheidung #1); Python ersetzt die Skripte |

## Entscheidungen (getroffen 2026-12-29)

| | Frage | Optionen | Vorschlag |
|---|---|---|---|
| E1 | Geometrie-Modell | (a) **deklarativ**: Python-Dataclasses (`WingSpec`, `Section`, …), `Plane.build()` erzeugt das Kern-Objekt einmalig; Änderung = neues Flugzeug. (b) **veränderliche Handles** wie im Kern (`plane.wings[0].sections[1].chord = …`), Mesh/Polaren müssen danach neu gebaut werden | (a): passt zu Sweeps/Optimierung und KI-Nutzung, keine inkonsistenten Zustände (Polaren zu veraltetem Mesh) |
| E2 | Polar-Definition | (a) eine Klasse je Typ (`FixedSpeedPolar`, `FixedLiftPolar`, `GlidePolar`, `FixedAlphaPolar`, `BetaPolar`, `ControlPolar` (T6), `StabilityPolar` (T7), T8) mit typgerechten Pflichtparametern. (b) eine generische `PlanePolar(type=…, **kw)` | (a): Fehler bei falschen Parametern früh und verständlich |
| E3 | Klappen adressieren | (a) über Kern-Namen (`"Main wing_flap_1"`, 1-basiert, links→rechts) + `plane.flaps`-Liste mit `side`; (b) nur Indizes (Flügel, Klappe) wie in #4; (c) eigene Benennung (`"elevon_left"`) per Zuordnung im `WingSpec` | (a), Indizes weiter erlaubt; Mischung als `Mix(name, {flap: gain})` → T7-AVL-Control bzw. feste Winkel |
| E4 | Trimm-Ziel(e) | Ziel-V, Ziel-CL, Ziel-α (über T7) und/oder Cm = 0 bei festem α/V (über T1) | alle drei T7-Ziele über eine Funktion `trim(polar, target=Velocity/Lift/Alpha)`; T1-Variante zunächst nicht |
| E5 | Ergebnisformat | NumPy-Dict (wie #4) als Basis; pandas **optional** (`res.to_dataframe()`, Import nur bei Bedarf) oder pandas als Pflicht-Abhängigkeit | NumPy-Basis + optionales pandas |
| E6 | Mehrere Controls in der Zeitantwort | (a) in Python per Überlagerung (exakt, s. o.); (b) weiter nur ein Control pro Lauf | (a) |
| E7 | Rumpf und Projektdatei | Rumpf in #5 nur über vorhandenen XML-Reader (Flugzeug-XML) und `.fl5`; Python-Baukasten für NURBS-Rümpfe als eigenes Folge-Issue. `.fl5`: `io::saveProject/loadProject` binden (vorhandener Writer, enthält Scharniere) | so; Folge-Issue für Rumpf-Baukasten |

## Umsetzung in Teil-PRs (je ≤ ~1000 Zeilen)

1. **Design** (dieses Dokument) + Entscheidungen.
2. **Geometrie**: Profil-Erweiterungen (Interpolation, LE-Scharnier, Export), Flügel/Flugzeug-Baukasten, Massen; Test: FlyingWingFlaps-Geometrie aus Python = XML-Variante aus #4 (Spannweite, Fläche, MAC, Schwerpunkt, Klappen).
3. **Polaren T1–T8 + Ergebnisse**: Polar-Klassen, `run`, Stabilitätsderivate/Eigenwerte, 2D-Polaren T2–T4/T6; Test: T1-Sweep und T7-Tabelle = C++-Ausgabe von FlyingWingFlaps.
4. **Flugzustand, Trimmung, Zeitantwort**: `trim`, `StabilityPoint`, Zeitantwort (+ ggf. Überlagerung); Test: Trimmpunkt δ = −3° (α = 7,86°, V = 7,90 m/s) und Zeitantwort = C++.
5. **Doku**: Abdeckungs-Matrix „GUI-Funktion → Python-API“, Notebook FlyingWingFlaps, I/O (`.fl5`, XML-Export).
6. **2D-Polaren T2–T4/T6** (aus Punkt 3 abgetrennt): Präfix `Foil…`; Test: alle Typen = C++-Ausgabe von `API_examples/XFoilPolarTypes`.
