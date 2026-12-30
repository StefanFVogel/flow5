# flow5 – Python-Bindings

Python-Bindings (nanobind) direkt auf den C++-Kern von flow5. Issue #4, Teil von Epic #1.

**Stand:** Profile (NACA, `.dat`, Umpanelung, Hinterkanten-Klappe), Profilpolaren T1–T4/T6 mit α-, CL-, Re- und Klappenwinkel-Sequenz (XFoil); Flugzeuge und Flugzeug-Polaren aus XML (vorhandene Reader), konformes Rumpf-Mesh (Gmsh), Klappenwinkel und `PlaneTask` für Typ-1-Flugzeugpolaren. Einheiten: SI (Kern-Default), Winkel in Grad.

```python
import flow5

foil = flow5.Foil.naca(2410, panels=200, name="NACA 2410")
polar = flow5.Polar.fixed_speed(foil, "T1 Re=100k", reynolds=1.0e5, ncrit=9.0)
log = flow5.run_xfoil(polar, [(0.0, 11.0, 1.0), (0.0, -7.0, 1.0)])
data = polar.data()          # dict: alpha, cl, cd, cdp, cm, xtr_top, ... als numpy-Arrays

# Flugzeug (Port von API_examples/PlaneRun4): Profile zuerst, das XML referenziert sie per Name
for name, digits in {"NACA 2413": 2413, "NACA 0009": 9}.items():
    flow5.Foil.naca(digits, panels=200, name=name).repanel(149, 0.7)
plane = flow5.Plane.from_xml("API_examples/PlaneRun4/xml/plane.xml")
plane.mesh_fuse([0, 2], n_curvature=30, min_size=0.03, max_size=0.1)
wpolar = flow5.PlanePolar.from_xml("API_examples/PlaneRun4/xml/T1-20.0 m_s-TriUniform-ThinSurf.xml", plane)
wpolar.viscous = False
opps = flow5.run_plane(plane, wpolar, [float(a) for a in range(-3, 14)], max_threads=16)
wpolar.data()["CL"]          # alle Variablen des Kerns, Schlüssel = flow5-Variablennamen
```

Geometrie ohne XML (#5, deklarativ: Beschreibung → einmal gebautes Kern-Flugzeug; Änderung = neues Flugzeug):

```python
root = flow5.Foil.naca(10, panels=200, name="NACA 0010"); root.repanel(150, 0.7)
elevon = flow5.Foil.naca(10, panels=200, name="NACA 0010 elevon"); elevon.repanel(150, 0.7)
elevon.set_te_flap(0.75)                                    # Scharnier am Profil
wing = flow5.WingSpec("Main wing", structural_mass=0.40, sections=[
    flow5.Section(y=0.00, chord=0.30, foil=root, ny=7),
    flow5.Section(y=0.40, chord=0.24, offset=0.18, twist=-1.0, foil=elevon, ny=13),
    flow5.Section(y=1.00, chord=0.15, offset=0.45, twist=-4.0, foil=elevon, ny=13),
])
plane = flow5.build_plane("Flying wing", [wing], [flow5.PointMass(0.45, (0.21, 0, 0), "Payload")])
plane.flaps        # [<flow5.Flap 'Main wing_flap_1' (left)>, <flow5.Flap 'Main wing_flap_2' (right)>]
```

Weitere Profil-Funktionen: `Foil.interpolate(a, b, fraction, name)`, `set_le_flap` (nur 2D wirksam), `te_hinge`/`le_hinge`, `to_dat()`.

NURBS-Rumpf ohne XML (#22): Spanten von der Nase zum Heck, je Spant die Kontrollpunkte (y, z) der rechten Hälfte von oben zum Kiel (alle Spanten gleich viele Punkte). Felder wie im Flugzeug-XML (`x_panels`, `hoop_panels`, `u_degree`/`v_degree` < Spant-/Punktzahl, Bunching, Masse); Beispiel: der PlaneRun4-Rumpf in `tests/test_fuse_build.py`.

```python
fuse = flow5.FuseSpec("Body", structural_mass=0.5, frames=[
    flow5.Frame(x=0.00, points=[(0.0, -0.06)] * 4),
    flow5.Frame(x=0.35, points=[(0.0, 0.12), (0.09, 0.05), (0.09, -0.10), (0.0, -0.16)]),
    flow5.Frame(x=0.84, points=[(0.0, 0.05), (0.03, 0.03), (0.03, -0.01), (0.0, -0.01)]),
    flow5.Frame(x=1.64, points=[(0.0, 0.035), (0.0, 0.03), (0.0, 0.02), (0.0, 0.015)]),
])
plane = flow5.build_plane("With fuselage", [wing], fuse=fuse)
plane.mesh_fuse([0], 30, 0.03, 0.1)  # vor dem ersten Lauf: Gmsh-Netz konform zu den Flügeln
```

Profilpolaren aller 2D-Typen (#5, Präfix `Foil…` neben den Flugzeugpolaren, eine Klasse je Typ). `create_foil_polar(foil, spec, name)` legt die Polare an, `run_foil(polar, ranges)` rechnet mit XFoil:

```python
foil = flow5.Foil.naca(2410, panels=200, name="NACA 2410 flap")
foil.set_te_flap(0.75)                                       # Scharnier: Voraussetzung für Klappenwinkel und T6
t1 = flow5.create_foil_polar(foil, flow5.FoilFixedSpeedPolar(reynolds=2e5, flap_angle=5.0), "T1 flap 5")
flow5.run_foil(t1, [(0.3, 0.9, 0.2)], cl_sequence=True)      # CL-Sequenz statt α (T1–T3)
t6 = flow5.create_foil_polar(foil, flow5.FoilControlPolar(reynolds=2e5, alpha=2.0), "T6")
results = flow5.run_foil(t6, [(-4.0, 4.0, 2.0)])             # läuft über den Klappenwinkel
results.table["control"], results.table["cl"]                # alle Punkte der Polare; results.log
```

| Klasse | Typ | Fest | Laufvariable |
|---|---|---|---|
| `FoilFixedSpeedPolar(reynolds)` | T1 | Re, Mach | α oder CL |
| `FoilFixedLiftPolar(reynolds)` | T2 | Re·√CL, Mach·√CL (Werte bei CL = 1) | α oder CL |
| `FoilRubberChordPolar(reynolds)` | T3 | Re·CL (Wert bei CL = 1), Mach | α oder CL |
| `FoilFixedAlphaPolar(alpha)` | T4 | α, Mach | Re |
| `FoilControlPolar(reynolds, alpha)` | T6 | Re, α | Klappenwinkel |

Gemeinsam: `mach`, `ncrit`, `xtr_top`, `xtr_bot`; T1–T4 zusätzlich `flap_angle` (Hinterkanten-Klappe, Grad, + = Hinterkante nach unten). `Polar.fixed_speed` und `run_xfoil` bleiben als Kern-Funktionen erhalten.

Polaren aller Typen ohne XML (#5, eine Klasse je Typ). Klappen werden über ihren Kern-Namen (`plane.flaps`) oder als `(flügel, index)` angegeben:

```python
pitch = flow5.Mix("pitch", {"Main wing_flap_1": 1.0, "Main wing_flap_2": 1.0})
roll = flow5.Mix("roll", {"Main wing_flap_1": 1.0, "Main wing_flap_2": -1.0})
t1 = flow5.create_polar(plane, flow5.FixedSpeedPolar(velocity=15.0, flaps={"Main wing_flap_1": -3, "Main wing_flap_2": -3}), "T1")
res = flow5.run(plane, t1, [0.0, 2.0, 4.0])
res.table["cl"], res.points[0].span[0]["cl"], res.to_dataframe()   # pandas optional: pip install flow5[dataframe]
t7 = flow5.create_polar(plane, flow5.StabilityPolar(flap_gains=pitch, controls=[pitch, roll]), "T7")
trim = flow5.run(plane, t7, [-6, -4, -2, 0])     # Steuerwert = Elevon-Winkel; Punkte ohne Trimmlösung fehlen
trim.log, trim.log_issues                        # Kern-Log des Laufs; Warn-/Fehlerzeilen ("Unsuccessful attempt to trim ...")
trim.points[0].stability.control_derivatives[0]["Mde"], trim.points[0].stability.eigenvalues
```

| Klasse | Typ | Laufvariable von `run` |
|---|---|---|
| `FixedSpeedPolar(velocity, beta, flaps)` | T1 | α [°] |
| `FixedLiftPolar(beta, flaps)` | T2 | α, V aus Auftrieb = Gewicht |
| `GlidePolar(beta, flaps)` | T3 | α, V aus Gleitflug-Gleichgewicht |
| `FixedAlphaPolar(alpha, beta, flaps)` | T4 | V [m/s] |
| `SideslipPolar(alpha, velocity, flaps)` | T5 | β [°] |
| `ControlPolar(velocity, alpha, beta, phi, mass, cog_x, cog_z, tilt, flaps)` – (min, max)-Bereiche | T6 | t ∈ [0, 1] |
| `StabilityPolar(flap_gains, controls)` | T7 | Steuerwert c, Klappe = Verstärkung · c |
| `OperatingPointsPolar(flaps)` | T8 | `run_points`: (α, β, V) |

Gemeinsame Optionen (`PlanePolarSpec`): `method` (`vlm1`, `vlm2`, `quads`, `trilinear`, `triuniform`), `viscous_drag` (`none` = Vorgabe, `interpolated`, `on_the_fly`), `ncrit`, `xtr_top/bot`, `density`, `kinematic_viscosity`, `ground_height` (Bodeneffekt), `reference` (`projected`/`planform` aus dem Flugzeug, `custom` mit `reference_dimensions`), `inertia` (Vorgabe: Massen des Flugzeugs). `thin_surfaces` folgt dem Mesh des Flugzeugs. Ergebnisse je Punkt (`PlaneOpp`): α, β, φ, Steuerwert, V, Masse, CL, CD (induziert/viskos), CY, Croll, Cm, Cn, Scharniermomente, Spannweitenverteilungen je Flügel; bei T7 zusätzlich `stability` mit Stabilitäts- und Steuerableitungen, Zustandsmatrizen, Eigenwerten und -vektoren.

Klappen: Scharnier am Profil (`Foil.set_te_flap(0.75)`), Winkel an der Polare (`PlanePolar.set_flap_angles(wing, [links, …, rechts])`, + = Hinterkante unten, Konventionen in `docs/flaps.md`). Scharniermomente stehen in `PlaneOpp.flap_moments`.

Trimmung und Zeitantwort (#5, über T7-Polaren). `trim` sucht den Steuerwert, bei dem der Kern-Trimmpunkt ein Ziel erreicht (Geschwindigkeit, CL oder α); jeder Funktionswert ist ein echter T7-Lauf:

```python
state = flow5.trim(plane, t7, flow5.Velocity(8.0), bracket=(-6.0, -1.0))   # Vorzeichenwechsel im Intervall nötig
state.control, state.alpha, state.velocity, state.flaps                     # Klappenwinkel = Verstärkung · Steuerwert
state = flow5.trimmed_state(plane, t7, -3.0)                                # Trimmpunkt zu festem Steuerwert
pulse = [(0, 0), (0.5, 1), (1.5, 1), (2, 0)]                                # (t [s], Steuerwert-Abweichung), ab dem letzten Punkt 0
resp = state.forced_response({"pitch": pulse}, duration=5.0, dt=0.01)       # längs: u w q theta (SI/rad)
resp.time, resp["q"]
lat = state.forced_response({"roll": pulse, "pitch": [(0, 0), (1, 0.5), (5, 0.5)]}, 5.0, 0.01, longitudinal=False)
lat["p"]                                                                     # seitlich: v p r phi; zwei Controls überlagert
state.initial_response((1.0, 0.0, 0.0, 0.0), duration=5.0, dt=0.01)
state.modal_response(mode=0, duration=5.0, dt=0.01), state.mode_position(mode=0, t=0.5)
```

`flow5.TrimSolver(plane, t7)` hält dieselbe Suche für mehrere Ziele bereit (`solve`, `state_at`). Ohne Trimmlösung (Nurflügel: Elevon > 0) oder ohne Vorzeichenwechsel im Intervall wirft `trim` `ValueError`. Mehrere Controls: Der Kern rechnet eins pro Lauf; das System ist linear, die Summe der Einzelläufe ist die Antwort auf alle Eingaben zugleich (`docs/time-response.md`). Längs (`longitudinal=True`, Vorgabe) und seitlich werden getrennt gerechnet, weniger als 10⁶ Schritte (`stability::MAXTIMESTEPS`). Alle Antworten liefern Werte für t = 0, dt, …, Dauer und brechen ab, sobald ein Zustand 1e10 übersteigt. Jeder Trimm-Schritt ist ein Lauf und hängt seinen Punkt an die Polare an.

Projektdateien und XML (#5, E7) gehen nur über die vorhandenen Reader und Writer des Kerns:

```python
flow5.save_project("flying_wing.fl5")             # alles: Profile mit Scharnieren, Polaren, Flugzeuge, Klappen, Ergebnisse
contents = flow5.load_project("flying_wing.fl5")  # ersetzt die Datenbank wie reset(); alte Handles werden ungültig
contents.foils, contents.polars, contents.planes, contents.plane_polars
plane.to_xml("plane.xml")                         # Profile per Name + "<Profil>.dat" daneben
t1.to_xml("t1.xml")                               # Polar-Definition wie der XML-Export der GUI
```

Das `.fl5`-Format ist das der GUI. Nach dem Laden werden alle Flugzeuge mit derselben Mesh-Art vernetzt (`thick_surfaces` wie bei `Plane.from_xml`); laufen können nur die Polaren dieser Art. Flugzeuge aus STL-Dateien und externe Polaren bekommen kein Handle. Scheitert das Laden, ist die Datenbank leer; abgeschnittene Dateien erkennt der Kern-Reader nicht immer. `Plane.to_xml` schreibt zusätzlich jedes Profil als `<Profilname>.dat` neben das XML (überschreibt vorhandene Dateien; Profilnamen mit Pfadtrennern werden abgelehnt, jede Datei wird nach dem Schreiben geprüft); Scharniere stehen in keiner der beiden Dateien, nur im `.fl5`. Gespeicherte Ergebnisse bleiben beim Roundtrip unverändert, Neuberechnungen nach dem Laden sind aber nur dann bitgleich, wenn kein Profil mit `repanel` umgepanelt wurde (#31). Ursache ist keine Rundung beim Serialisieren (alle Werte als `double`; Geometrie, Profilknoten und ein zweiter Roundtrip sind bitgleich): `Foil.repanel` lässt den Cubic Spline des Kerns, aus dem Skelettlinie, Dicke, Nase und Normalen abgeleitet werden, auf der ursprünglichen Kontur. Das `.fl5` speichert nur die umgepanelten Knoten, beim Laden entsteht der Spline aus diesen neu. Im Referenzfall FlyingWingFlaps (T1, 15 m/s, α −4…12°, beide Elevons δ −10…10°) beträgt die Abweichung in CL absolut bis 1,7e-5, relativ meist 1e-5…5e-5 (nahe CL = 0 bis 4e-4). Cm weicht bis 1,3e-5 ab, CD relativ bis 1e-4, Scharniermomente relativ bis 2e-4 und der getrimmte Anstellwinkel (T7, Steuerwert −3…1) relativ bis 1,1e-4. Ein Notebook, das FlyingWingFlaps vollständig in Python nachbaut, liegt unter `examples/flying_wing_flaps.ipynb`.

Fallbeschreibung (#6, gemeinsame Basis von CLI und MCP-Server #7). Ein Fall ist reine JSON/YAML-Datenstruktur, die Schlüssel sind die Feldnamen der Python-API (`Section`, `WingSpec`, `FixedSpeedPolar`, …); Profile mit Scharnier (`te_flap_hinge`), Flugzeug aus Flügeln (optional mit NURBS-Rumpf `fuse`: `name`, `frames` mit `x` und `points` als [y, z], übrige Felder wie `FuseSpec`) oder vorhandenem Plane-XML, Mischungen und Polaren (`type`: `fixed_speed`, `fixed_lift`, `glide`, `fixed_alpha`, `sideslip`, `control`, `stability`, `operating_points` oder `xml`). Beispiel: `tests/data/flying_wing_case.yaml`. Ein Rumpf aus dem Fall bekommt das Standardnetz des Kerns; ein zu den Flügeln konformes Gmsh-Netz (`Plane.mesh_fuse`) gehört nicht zum Fall, CLI und MCP-Server rechnen daher mit dem Standardnetz.

```python
from flow5 import case
c = case.load_case("flying_wing_case.yaml")         # YAML braucht pip install flow5[yaml]; JSON ohne Zusatz
objects = case.build_case(c)                        # Profile -> Flugzeug -> Polaren; Fehler als CaseError mit Feldpfad
flow5.run(objects.plane, objects.polars["T1"], [0.0, 2.0, 4.0])
spec = case.polar_spec(case.find_polar(c, "T7"), c.mixes)   # Beschreibung der Python-API, z. B. StabilityPolar
case.save_case(c, "kopie.json")                     # Vorgabewerte werden weggelassen
```

Die Case-Klassen sind eingefrorene stdlib-Dataclasses; `pydantic.TypeAdapter(case.Case)` erzeugt daraus ein JSON-Schema (unbekannte Felder verboten, `type` Pflicht) und validiert gültige Fälle wie `case.case_from_dict`. `case_from_dict` ist strenger (keine Zahlen als Strings) und meldet jeden Fehler mit Feldpfad, z. B. `plane.wings[0].sections[2].foil: unknown foil 'X', known: …`. `load_case` macht relative `dat`/`xml`-Pfade absolut (bezogen auf den Ordner der Fall-Datei), gespeicherte Fälle bleiben so von jedem Ort aus ladbar. YAML 1.1: NACA-Bezeichnungen mit führender Null als String schreiben (`naca: "0012"`, sonst oktal), Exponenten mit Punkt und Vorzeichen (`1.5e-5`, nicht `1e-5`).

Rückweg „vorhandenes Modell → editierbare Fallbeschreibung“ (`flow5.case_export`): `case_from_plane(plane, polars, foil_dir, known_foils)` beschreibt ein Flugzeug mit oder ohne NURBS-Rumpf (gebaut, aus XML oder `.fl5`) mit Polaren und Profilen; `case_from_project("modell.fl5", foil_dir, plane_name)` lädt dazu das Projekt (ersetzt die Datenbank). Profile aus `known_foils` bleiben wie beschrieben, alle anderen werden als `<Profilname>.dat` mit ihren Scharnieren nach `foil_dir` geschrieben (eine vorhandene Datei mit anderem Inhalt nur mit `overwrite=True`); `relative_paths(case, ordner)` macht die Pfade für eine dort gespeicherte Fall-Datei relativ. T7-Controls werden zu Mischungen, Polaren aus XML mit abweichenden Referenzmaßen zu `reference: custom`. Fall → Flugzeug → Fall ist identisch; die Ergebnisse stimmen bis auf ~1e-11 relativ überein (so weit weicht schon ein zweiter Aufbau desselben Falls nach `reset()` ab). Über `.dat` exportierte Profile verlieren die ursprüngliche Spline-Basis (die Skelettlinie entsteht neu aus den umpanelten Knoten); im Referenzfall ändern sich CL und Cm dadurch um weniger als 0,2 %. Ein NURBS-Rumpf wird zu `plane.fuse` (andere Rumpftypen werden abgelehnt). Flügel schreibt der Export in der Form, die `build_plane` annimmt, mit denselben Streifen: eine Sektion, auf die eine Sektion bei gleichem y folgt, entfällt (den leeren Streifen dazwischen überspringt der Kern, die zweite Sektion bestimmt den Streifen danach), und die Panelzahlen der Spitzensektion, die keinen Streifen beginnt, werden auf mindestens 1 gesetzt (#22). PlaneRun4 aus XML → Fall → Flugzeug ergibt dieselbe Geometrie und Polare (`tests/test_fuse_case.py`).

Klappen-Sweep und Ergebnis-Export (#6, ebenfalls Basis für #7):

```python
from flow5 import serialize
spec = case.sweep_spec(case.find_polar(c, "T1"), c.mixes)   # Typ 1–5 mit festen Klappen
sweep = flow5.sweep_flaps(objects.plane, spec, [-10, -5, 0, 5, 10], [4.0], {"Main wing_flap_1": 1, "Main wing_flap_2": 1},
                          on_step=lambda done, total: True)   # False bricht ab; gerechnete Winkel bleiben erhalten
names = [f.name for f in objects.plane.flaps]
serialize.sweep_to_dict(sweep, names)               # JSON-fähig (NaN -> None), Scharniermomente je Klappe
serialize.table_to_csv(serialize.sweep_table(sweep, names))
serialize.summarize(serialize.sweep_table(sweep, names), ["deflection", "cl", "cm"], max_rows=10)
```

Der Sweep rechnet je Ausschlag eine eigene Polare (Name `"<Präfix> <Winkel>"`); jede Klappe steht auf ihrem Polar-Wert + Verstärkung × Winkel. Fehler eines späteren Ausschlags landen in `FlapSweep.failed`, ein Fehler beim ersten Ausschlag (z. B. unbekannte Klappe, Polarname vergeben) wird geworfen; für einen zweiten Sweep auf demselben Flugzeug ein anderes `name_prefix` wählen. `serialize` arbeitet auf Kopien (Tabellen und Dicts): `results_to_dict`/`results_to_csv` für `flow5.run`, `flight_state_to_dict` (Eigenwerte als `[re, im]`), `time_response_to_dict`, `summarize` für eine kompakte Tabelle (gleichmäßig ausgedünnte Zeilen, gerundet, Wertebereiche).

Kommandozeile `flow5` (#6; `pip install flow5[yaml]` für YAML-Fälle, auch als `python -m flow5.cli`). Eingabe ist eine Fall-Datei (`.json`/`.yaml`/`.yml`, ein Plane-XML über `plane.xml` im Fall) oder ein `.fl5`-Projekt:

```sh
flow5 plane sweep-flaps flying_wing_case.yaml --mix pitch --deflections=-10:10:5 --alpha 4 -o sweep.csv
flow5 plane analyze flying_wing_case.yaml --polar T1 --alpha=-2:8:2 -o t1.json
flow5 plane trim flying_wing_case.yaml --velocity 9 --bracket=-6:0 -f json     # oder --control -3 / --cl / --alpha
flow5 foil polar flying_wing_case.yaml --foil "NACA 0010" --re 2e5 --alpha=-4:10:0.5
flow5 convert modell.fl5 modell.yaml        # unbekannte Profile als .dat daneben; auch Fall -> .fl5 und Fall -> expliziter Fall
```

Werte sind `start:ende:schritt` (Ende eingeschlossen, höchstens 10 000 Werte), Kommalisten oder eine Zahl (`foil polar`: nur Bereiche, XFoil läuft sie der Reihe nach ab); negative Startwerte mit `=` schreiben (`--alpha=-2:8:2`). `--polar` darf fehlen, wenn genau eine Polare passt (Sweep: T1–T5, analyze: T1–T7, trim: T7); `--mix` nimmt eine Mischung des Falls (bei `.fl5` die T7-Controls), `--gain NAME=WERT` (wiederholbar) gibt Verstärkungen direkt an. Ausgabe: `-o datei.json|.csv|.txt` (Format nach Endung oder `-f table|json|csv`); ohne `-o` geht das Ergebnis nach stdout (Vorgabe: gerundete Text-Tabelle, `--columns`, `--rows`), mit `-o` steht die Tabelle zusätzlich auf stdout (`-q` unterdrückt sie). Fehler und Warnungen gehen nach stderr; `plane analyze -f json` enthält zusätzlich `warnings` mit den Warn- und Fehlerzeilen des Kern-Logs (`PlaneResults.log_issues`). Exit-Codes: 0 ok, 1 Kernfehler oder Ergebnis nicht schreibbar, 2 Aufruf- oder Fallfehler, 3 Eingabedatei fehlt/nicht lesbar, 4 Punkte fehlen (Ergebnis trotzdem geschrieben), 5 kein Trimmzustand. Bei `.fl5` werden alle Flugzeuge wie bei `load_project` vernetzt (`--thick-surfaces`); Polaren der anderen Netzart sind nicht verfügbar. `-o` darf die Eingabedatei nicht ersetzen, `convert` überschreibt vorhandene Dateien (auch geänderte `.dat`) nur mit `--overwrite`. `convert` Fall → Fall macht aus einem Plane-XML explizite Flügel und behält die Mischungen des Falls.

MCP-Server (#7) über dieser API für Agenten wie Claude Code: `pip install "./python[mcp]"` (Diagramme: `"./python[mcp,plot]"`), Start mit `flow5-mcp` bzw. im Container mit `tools/headless/mcp_server.sh` (`.mcp.json`); Installation, Konfiguration und Tools in `docs/mcp-server.md`. `create_polar` nimmt dort die Polarart getrennt als `polar_type`, die Felder des Falls stehen ohne `type` in `polar` (#36); das Schema einer Art gibt es als Ressource `flow5://schemas/polar/<polar_type>`.

## Bauen (Linux, Build-Variante A)

Die Extension wird gegen die **vorab gebauten** Kern-Libraries gelinkt (qmake, unveränderte Upstream-Projektdateien). `FLOW5_PREFIX` zeigt auf deren Install-Präfix.

```bash
tools/headless/run.sh tools/headless/build.sh XFoilRun     # Kern-Libs + C++-Referenzbeispiel
tools/headless/run.sh tools/headless/python_test.sh        # pip install ./python + pytest, ohne Display
```

Ohne Container: `FLOW5_PREFIX=<prefix> pip install ./python`. Die Extension findet die Kern-Libraries per RPATH im Präfix; Wheels mit gebündelten Libraries (auditwheel) sind noch offen.

## Ownership- und Sitzungsmodell

- Alle Objekte gehören den prozessweiten Objekt-Datenbanken des Kerns (`Objects2d`, `Objects3d`). Python-Objekte sind **Handles**: Sie speichern Namen und Sitzungsnummer und lösen den Zeiger bei jedem Zugriff neu auf.
- Namen sind eindeutig: Ein zweites Profil, Flugzeug oder eine zweite Polare gleichen Namens wird abgelehnt (`ValueError`), statt – wie im Kern – das alte samt Polaren still zu löschen bzw. Duplikate anzulegen.
- Eine Flugzeug-Polare ist nach dem ersten Lauf eingefroren (Klappen, `viscous`): Ergebnisse bleiben so konsistent mit ihrer Definition.
- Auch die Geometrie eines Flugzeugs mit Ergebnissen ist gesperrt (#25): `Plane.mesh_fuse` wirft dann `RuntimeError`. Mit `discard_results=True` werden wie in der GUI (`XPlane::setModPlane`) die Betriebspunkte und Polar-Daten aller Polaren des Flugzeugs gelöscht; die Polar-Definitionen bleiben und sind wieder änderbar. Bereits nach Python kopierte Ergebnisse (`PlaneResults`, `PlaneOpp`) bleiben erhalten, gehören dann aber zur alten Geometrie.
- `flow5.reset()` löscht alle Objekte (`globals::deleteObjects`). Alte Handles werfen danach `RuntimeError`, statt ins Leere zu zeigen. Beim Beenden des Interpreters wird `reset()` automatisch aufgerufen.
- `run_xfoil`, `run_plane` und `mesh_fuse` geben den GIL frei. Während eine Analyse läuft, ist die Datenbank gesperrt; Zugriffe aus anderen Threads werfen `RuntimeError`. Es gibt eine Analyse zur Zeit pro Prozess; parallele Sitzungen laufen über getrennte Prozesse (siehe `docs/headless-core.md`).

## Grenzen

- `.dat` im Selig- oder Lednicer-Format (Zählzeile mit zwei ganzen Zahlen > 1); im Uhrzeigersinn notierte Dateien werden umgedreht. Passen die Lednicer-Zähler nicht zur Punktzahl, wird die Datei abgelehnt.
- Höchstens 300 Knoten pro Profil (XFoil `IQX-2`); größere `.dat`-Dateien werden abgelehnt.
- Höchstens 1000 Punkte pro `run_xfoil`/`run_foil`, bei T6 höchstens 100 Klappenwinkel pro Bereich (der Kern bricht sonst still ab); `step` wird wie im Kern als Betrag verwendet. Bei T4 ist die Re-Schrittweite mindestens 1. Nicht konvergierte Punkte fehlen in der Polare; der Kern bricht einen Lauf außerdem still ab, wenn XFoil die Einstellungen ablehnt (z. B. lokale Machzahl > 1 bei T2). `run_foil` warnt in beiden Fällen mit `MissingPointsWarning` (Details in `FoilResults.log`). `FoilResults.table` enthält alle Punkte der Polare, auch aus früheren Läufen.
- Rümpfe nur aus XML. Höchstens 200 Punkte pro Lauf, Werte der Laufvariablen mindestens 1e-3 auseinander.
- T6 dreht das Mesh um α, der Nachlauf bleibt in x-Richtung (`PlaneTask::T6Loop`). Bei α ≠ 0 weicht T6 daher etwas von T1 ab (Referenzfall: 0,3 % in CL bei α = 6°); bei α = 0 sind beide gleich.
- Interpolierter viskoser Widerstand ignoriert Klappenausschläge (#9); `create_polar` warnt dann. Bei T6 und T7 übergibt der Kern auch dem „on the fly“ berechneten viskosen Widerstand die gespeicherten Klappenwerte (bei T7 die Verstärkungen, bei T6 null) statt der tatsächlichen Ausschläge (`PlaneTask`, #9); `create_polar` warnt auch dann. Das Mesh (dünn/dick) wird bei `Plane.from_xml(thick_surfaces=…)` festgelegt und muss zur Polare passen.
- Die Referenzmaße der Polare kommen unverändert aus dem XML (wie in `PlaneRun4`), sie werden nicht aus dem Flugzeug neu berechnet.
- `PlaneRun4`s Polar-XML enthält Klappenwinkel im Format `<Flaps>`, das der Reader nicht kennt; der Lauf ist daher ohne Klappen (#9).

## Tests

`tests/test_analysis.py` erzeugt alle Polartypen ohne XML. Für FlyingWingFlaps gilt: T1-Sweep und T7-Trimmtabelle (α_trim, V_trim, CL, Mde/Lde für „pitch“ und „roll“) liegen innerhalb der Rundung der C++-Ausgabe (`reference/flying_wing_t7.csv`). T2–T6 und T8 werden gegeneinander geprüft: Gleichgewicht, gleiche Beiwerte bei gleichem α, Antisymmetrie in β, T6-Bereichsenden = T1. `tests/test_flight_state.py` prüft den Trimmpunkt bei δ = −3° gegen die C++-Ausgabe (α, V, alle 8 Eigenwerte) und die Trimm-Inverse für alle drei Ziele. Die Zeitantworten werden gegen unabhängige NumPy-Rechnungen geprüft: Zwangsantwort und Überlagerung gegen RK4 mit allen Eingaben zugleich, Anfangs- und Modalantwort gegen die Eigenlösung, Modenposition per Differenzenquotient gegen den Modalzustand. `tests/test_geometry.py` baut den FlyingWingFlaps-Nurflügel in Python (ohne XML) und prüft: gleiche Geometrie wie die XML-Variante, bitgleiche Polare, Klappen-Sweep innerhalb der Rundung der C++-Ausgabe. `tests/test_xfoil_run.py` portiert `API_examples/XFoilRun`, `tests/test_foil_polars.py` prüft alle Profilpolaren-Typen (T1 mit Klappe, T1 mit CL-Sequenz, T2, T3, T4, T6) gegen `API_examples/XFoilPolarTypes` (α, Re, Steuerwert, CL, CD, Cm, Scharniermoment; 9 signifikante Stellen), `tests/test_plane_run.py` portiert `API_examples/PlaneRun4` (alle 57 Spalten der Polare) und den Klappen-Sweep aus `API_examples/FlyingWingFlaps` (#3, PR #10): gleiche Geometrie als `tests/data/flying_wing_elevons.xml`, CL, Cm und beide Scharniermomente für δ = −10…+10°. Referenzen sind die Ausgaben der C++-Beispiele; neu erzeugen mit:

```bash
tools/headless/run.sh tools/headless/run_examples.sh XFoilRun
awk '/^alpha,CL,CD/{p=1} p&&NF==0{exit} p' build-headless/logs/XFoilRun.log \
    | sed 's/^ *//; s/, */,/g' > python/tests/reference/xfoilrun_polar.csv
tools/headless/run.sh tools/headless/build.sh PlaneRun4 && tools/headless/run.sh tools/headless/run_examples.sh PlaneRun4
awk '/^ Ctrl +,/{p=1} p&&NF==0{exit} p' build-headless/logs/PlaneRun4.log \
    | sed 's/ *, */,/g; s/^ *//; s/,$//' > python/tests/reference/planerun4_polar.csv
tools/headless/run.sh tools/headless/build.sh XFoilPolarTypes && tools/headless/run.sh tools/headless/run_examples.sh XFoilPolarTypes
awk '/^polar,alpha,Re/{p=1} p&&NF==0{exit} p' build-headless/logs/XFoilPolarTypes.log > python/tests/reference/xfoil_polar_types.csv
# flying_wing_elevons_t1.csv: Tabelle "Type 1 polars" aus dem Log von FlyingWingFlaps (Branch von #3)
```

Toleranz: Jeder Wert muss innerhalb der Rundung seiner Ausgabe liegen (halbe Einheit der letzten gedruckten Stelle; bei `PlaneRun4` 5 signifikante Stellen, numerische Nullen bis 1e-7). `python_test.sh` prüft außerdem, dass `src/flow5/_core.pyi` zur gebauten Extension passt (nanobind `stubgen`).
