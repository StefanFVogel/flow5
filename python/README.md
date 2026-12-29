# flow5 – Python-Bindings

Python-Bindings (nanobind) direkt auf den C++-Kern von flow5. Issue #4, Teil von Epic #1.

**Stand (PR 1):** Profile (NACA, `.dat`), Typ-1-Polaren, XFoil-Analyse. Flugzeuge/`PlaneTask` folgen in PR 2.

```python
import flow5

foil = flow5.Foil.naca(2410, panels=200, name="NACA 2410")
polar = flow5.Polar.fixed_speed(foil, "T1 Re=100k", reynolds=1.0e5, ncrit=9.0)
log = flow5.run_xfoil(polar, [(0.0, 11.0, 1.0), (0.0, -7.0, 1.0)])
data = polar.data()          # dict: alpha, cl, cd, cdp, cm, xtr_top, ... als numpy-Arrays
```

## Bauen (Linux, Build-Variante A)

Die Extension wird gegen die **vorab gebauten** Kern-Libraries gelinkt (qmake, unveränderte Upstream-Projektdateien). `FLOW5_PREFIX` zeigt auf deren Install-Präfix.

```bash
tools/headless/run.sh tools/headless/build.sh XFoilRun     # Kern-Libs + C++-Referenzbeispiel
tools/headless/run.sh tools/headless/python_test.sh        # pip install ./python + pytest, ohne Display
```

Ohne Container: `FLOW5_PREFIX=<prefix> pip install ./python`. Die Extension findet die Kern-Libraries per RPATH im Präfix; Wheels mit gebündelten Libraries (auditwheel) sind noch offen.

## Ownership- und Sitzungsmodell

- Alle Objekte gehören der prozessweiten Objekt-Datenbank des Kerns (`Objects2d`). Python-Objekte sind **Handles**: Sie speichern Namen und Sitzungsnummer und lösen den Zeiger bei jedem Zugriff neu auf.
- Namen sind eindeutig: Ein zweites Profil gleichen Namens wird abgelehnt (`ValueError`), statt – wie im Kern – das alte samt Polaren still zu löschen.
- `flow5.reset()` löscht alle Objekte (`globals::deleteObjects`). Alte Handles werfen danach `RuntimeError`, statt ins Leere zu zeigen. Beim Beenden des Interpreters wird `reset()` automatisch aufgerufen.
- `run_xfoil` gibt den GIL frei. Während eine Analyse läuft, ist die Datenbank gesperrt; Zugriffe aus anderen Threads werfen `RuntimeError`. Es gibt eine Analyse zur Zeit pro Prozess; parallele Sitzungen laufen über getrennte Prozesse (siehe `docs/headless-core.md`).

## Grenzen (PR 1)

- `.dat` nur im Selig-Format; Lednicer-Dateien liest der Kern-Reader falsch (Zählzeile wird als Koordinate gelesen). Im Uhrzeigersinn notierte Dateien dreht der Kern nicht um (Orientierungsprüfung in `foil::readFoilFile` läuft vor `setBaseNodes`) – Upstream-Bug, hier nicht geändert.
- Höchstens 300 Knoten pro Profil (XFoil `IQX-2`); größere `.dat`-Dateien werden abgelehnt.
- Höchstens 1000 Anstellwinkel pro `run_xfoil`; `step` wird wie im Kern als Betrag verwendet.

## Tests

`tests/test_xfoil_run.py` portiert `API_examples/XFoilRun`. Referenz ist die CSV-Ausgabe des C++-Beispiels; neu erzeugen mit:

```bash
tools/headless/run.sh tools/headless/run_examples.sh XFoilRun
awk '/^alpha,CL,CD/{p=1} p&&NF==0{exit} p' build-headless/logs/XFoilRun.log \
    | sed 's/^ *//; s/, */,/g' > python/tests/reference/xfoilrun_polar.csv
```

Toleranz: Jeder Wert muss innerhalb der Rundung seiner CSV-Ausgabe liegen (halbe Einheit der letzten gedruckten Stelle). `python_test.sh` prüft außerdem, dass `src/flow5/_core.pyi` zur gebauten Extension passt (nanobind `stubgen`).
