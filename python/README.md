# flow5 – Python-Bindings

Python-Bindings (nanobind) direkt auf den C++-Kern von flow5. Issue #4, Teil von Epic #1.

**Stand:** Profile (NACA, `.dat`, Umpanelung, Hinterkanten-Klappe), Typ-1-Profilpolaren und XFoil-Analyse; Flugzeuge und Flugzeug-Polaren aus XML (vorhandene Reader), konformes Rumpf-Mesh (Gmsh), Klappenwinkel und `PlaneTask` für Typ-1-Flugzeugpolaren. Einheiten: SI (Kern-Default), Winkel in Grad.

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

Weitere Profil-Funktionen: `Foil.interpolate(a, b, fraction, name)`, `set_le_flap` (nur 2D wirksam), `te_hinge`/`le_hinge`, `to_dat()`. Rümpfe gibt es nur über XML (`Plane.from_xml`); ein Rumpf-Baukasten ist ein Folge-Issue (Entscheidung E7, `docs/python-api.md`).

Klappen: Scharnier am Profil (`Foil.set_te_flap(0.75)`), Winkel an der Polare (`PlanePolar.set_flap_angles(wing, [links, …, rechts])`, + = Hinterkante unten, Konventionen in `docs/flaps.md`). Scharniermomente stehen in `PlaneOpp.flap_moments`.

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
- `flow5.reset()` löscht alle Objekte (`globals::deleteObjects`). Alte Handles werfen danach `RuntimeError`, statt ins Leere zu zeigen. Beim Beenden des Interpreters wird `reset()` automatisch aufgerufen.
- `run_xfoil`, `run_plane` und `mesh_fuse` geben den GIL frei. Während eine Analyse läuft, ist die Datenbank gesperrt; Zugriffe aus anderen Threads werfen `RuntimeError`. Es gibt eine Analyse zur Zeit pro Prozess; parallele Sitzungen laufen über getrennte Prozesse (siehe `docs/headless-core.md`).

## Grenzen

- `.dat` nur im Selig-Format; Lednicer-Dateien liest der Kern-Reader falsch (Zählzeile wird als Koordinate gelesen). Im Uhrzeigersinn notierte Dateien dreht der Kern nicht um (Orientierungsprüfung in `foil::readFoilFile` läuft vor `setBaseNodes`) – Upstream-Bug, hier nicht geändert.
- Höchstens 300 Knoten pro Profil (XFoil `IQX-2`); größere `.dat`-Dateien werden abgelehnt.
- Höchstens 1000 Anstellwinkel pro `run_xfoil`; `step` wird wie im Kern als Betrag verwendet.
- Rümpfe nur aus XML; `PlaneTask` nur für Typ-1-Polaren, höchstens 200 verschiedene α pro Lauf. Das Mesh (dünn/dick) wird bei `Plane.from_xml(thick_surfaces=…)` festgelegt und muss zur Polare passen.
- Die Referenzmaße der Polare kommen unverändert aus dem XML (wie in `PlaneRun4`), sie werden nicht aus dem Flugzeug neu berechnet.
- `PlaneRun4`s Polar-XML enthält Klappenwinkel im Format `<Flaps>`, das der Reader nicht kennt; der Lauf ist daher ohne Klappen (#9).

## Tests

`tests/test_geometry.py` baut den FlyingWingFlaps-Nurflügel in Python (ohne XML) und prüft: gleiche Geometrie wie die XML-Variante, bitgleiche Polare, Klappen-Sweep innerhalb der Rundung der C++-Ausgabe. `tests/test_xfoil_run.py` portiert `API_examples/XFoilRun`, `tests/test_plane_run.py` portiert `API_examples/PlaneRun4` (alle 57 Spalten der Polare) und den Klappen-Sweep aus `API_examples/FlyingWingFlaps` (#3, PR #10): gleiche Geometrie als `tests/data/flying_wing_elevons.xml`, CL, Cm und beide Scharniermomente für δ = −10…+10°. Referenzen sind die Ausgaben der C++-Beispiele; neu erzeugen mit:

```bash
tools/headless/run.sh tools/headless/run_examples.sh XFoilRun
awk '/^alpha,CL,CD/{p=1} p&&NF==0{exit} p' build-headless/logs/XFoilRun.log \
    | sed 's/^ *//; s/, */,/g' > python/tests/reference/xfoilrun_polar.csv
tools/headless/run.sh tools/headless/build.sh PlaneRun4 && tools/headless/run.sh tools/headless/run_examples.sh PlaneRun4
awk '/^ Ctrl +,/{p=1} p&&NF==0{exit} p' build-headless/logs/PlaneRun4.log \
    | sed 's/ *, */,/g; s/^ *//; s/,$//' > python/tests/reference/planerun4_polar.csv
# flying_wing_elevons_t1.csv: Tabelle "Type 1 polars" aus dem Log von FlyingWingFlaps (Branch von #3)
```

Toleranz: Jeder Wert muss innerhalb der Rundung seiner Ausgabe liegen (halbe Einheit der letzten gedruckten Stelle; bei `PlaneRun4` 5 signifikante Stellen, numerische Nullen bis 1e-7). `python_test.sh` prüft außerdem, dass `src/flow5/_core.pyi` zur gebauten Extension passt (nanobind `stubgen`).
