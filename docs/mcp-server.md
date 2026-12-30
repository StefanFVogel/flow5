# flow5 MCP-Server (#7)

Ein stdio-MCP-Server (Python MCP SDK, `mcp>=2.4,<3`) über der Python-API (`python/README.md`). Er erlaubt einem
Agenten wie Claude Code, Profile, Flugzeuge und Polaren anzulegen, Klappen-Sweeps und Trimmungen zu rechnen und
Ergebnisse kompakt abzurufen. Fälle haben dasselbe Format wie die Fallbeschreibung aus #6 (`flow5.case`).
`.fl5`, Plane-/Polar-XML und `.dat` liest und schreibt der Server nur über die vorhandenen Reader und Writer; das
XML-Format erweitert er nicht. Fälle (JSON/YAML) und Ergebnisse (CSV/JSON) schreibt die Python-API.

## Installation

**Im Headless-Container (Linux, empfohlen).** Einmal bauen. `python_test.sh` installiert das Paket samt `mcp`
(Extra `test`) in `build-headless/venv`:

```bash
tools/headless/run.sh tools/headless/build.sh
tools/headless/run.sh tools/headless/python_test.sh
```

Danach startet `tools/headless/mcp_server.sh` den Server im Container und spricht MCP über stdin/stdout. Ohne Image
oder venv bricht das Skript mit einer Meldung auf stderr und Exit 1 ab. Es startet das in `build-headless/venv`
installierte Paket: Nach Änderungen am Python-Code `python_test.sh` erneut laufen lassen.

**Ohne Container.** Gegen vorab gebaute Kern-Libraries (siehe `python/README.md`, „Bauen"):

```bash
FLOW5_PREFIX=<prefix> pip install "./python[mcp]"          # mit Diagrammen: "./python[mcp,plot]"
flow5-mcp                        # oder: python -m flow5.mcp_server
```

Diagramme (`plot_result`, `flow5://results/<id>.png`) brauchen matplotlib (Extra `plot`, im Container über das
Extra `test` installiert). Ohne matplotlib läuft der Server unverändert, nur ohne diese beiden Zugänge.

## Konfiguration

**Workspace.** Alle Pfade in Tool-Aufrufen (`load_file`, `export`, `dat` in `create_foil`, `xml` in
`build_plane`/`create_polar`) sind relativ zum Workspace. Pfade außerhalb des Workspace lehnt der Server ab, auch
über `..` und Symlinks; das gilt auch für die `.dat`-Dateien, die ein Fall- oder Plane-XML-Export neben die
Datei schreibt. Der Workspace ist `$FLOW5_MCP_WORKSPACE` oder, wenn die Variable fehlt, das aktuelle
Verzeichnis. `mcp_server.sh` setzt `build-headless/mcp-workspace` (gitignored). Einen anderen Ordner im Repository
wählt `FLOW5_MCP_WORKSPACE=<Pfad relativ zum Repo>`.

**Claude Code.** `.mcp.json` im Repository-Root startet den Server über den Container, sobald Claude Code im Root
läuft:

```json
{"mcpServers": {"flow5": {"command": "tools/headless/mcp_server.sh", "args": []}}}
```

Mit lokaler Installation: `claude mcp add flow5 --env FLOW5_MCP_WORKSPACE=<ordner> -- flow5-mcp`.

**Claude Desktop.** In `claude_desktop_config.json` (absolute Pfade, Claude Desktop startet nicht im Repo):

```json
{"mcpServers": {"flow5": {"command": "<repo>/tools/headless/mcp_server.sh"}}}
```

Bei lokaler Installation `"command": "flow5-mcp"` und `"env": {"FLOW5_MCP_WORKSPACE": "<ordner>"}`.

## Tools

| Tool | Zweck |
|---|---|
| `create_foil` | Profil aus NACA-Bezeichnung oder `.dat`, optional neu panelisiert und mit Scharnier (`te_flap_hinge`) |
| `build_plane` | Flugzeug aus Flügeln (Sektionen Wurzel → Spitze) oder Plane-XML; liefert Spannweite, Fläche, MAC, Masse, Schwerpunkt und Klappennamen |
| `create_polar` | Flugzeug-Polare: `polar_type` (`fixed_speed` … `operating_points`, `xml`) und die Felder des Falls in `polar`, optional mit Mischungen |
| `set_flaps` | Kopie einer Polare mit anderen Klappenwinkeln (T7: Verstärkungen) |
| `sweep_flaps` | Klappen-Sweep über eine Basispolare: je Ausschlag eine Polare, CL, CD, Cm und Scharniermomente |
| `trim` | Klappenstellung, bei der das Flugzeug bei Ziel-V, -CL oder -α getrimmt fliegt (T7-Polare, Suche und Lösen) |
| `time_response` | Zeitantwort um einen Trimmpunkt: Zwangs-, Anfangs- oder Modalantwort |
| `run_polar` | Polare über Werte der Laufvariablen bzw. (T8) Betriebspunkte rechnen; vom Kern verworfene Punkte zählt `failed_in_core`, `core_warnings` nennt die Log-Zeilen dazu |
| `get_results` | Zeilen- und Spaltenausschnitt eines gespeicherten Ergebnisses |
| `plot_result` | Ergebnis als PNG-Liniendiagramm (nur mit matplotlib), z. B. Cm über Klappenwinkel je α |
| `load_file` | `.fl5`-Projekt (ersetzt alle Objekte), Plane-XML oder Polar-XML laden |
| `export` | Projekt als `.fl5`, Flugzeug samt Polaren als Fall (JSON/YAML, `flow5.case_export`), Flugzeug/Polare als XML, Ergebnis als CSV/JSON in den Workspace schreiben |
| `list_session` / `reset_session` | Sitzung anzeigen bzw. alle Kern-Objekte löschen |

Die Tool-Beschreibungen und JSON-Schemas liefert der Server selbst (`tools/list`). Einheiten sind SI, Winkel in
Grad. Klappen heißen `"<Flügel>_flap_<n>"`, nummeriert von der linken zur rechten Spitze; ein positiver Ausschlag
bedeutet Hinterkante nach unten.

### Polar-Fälle (#36)

`create_polar` nimmt die Polarart als `polar_type` und die Felder des Falls als Objekt `polar`, z. B.
`create_polar(plane="Flying wing", polar_type="fixed_speed", polar={"name": "T1", "velocity": 15})`. Ein Feld
`type` in `polar` ist erlaubt, muss aber zu `polar_type` passen. Das Tool-Schema beschreibt `polar` nur kurz: je
Art die eigenen Felder (Pflichtfelder mit `*`), danach die gemeinsamen Optionen mit ihren Enum-Werten. Der Text
wird beim Start aus den Fall-Klassen in `flow5.case` erzeugt (`mcp_server/polar_schema.py`). Das vollständige
JSON-Schema einer Art liefert die Ressource `flow5://schemas/polar/<polar_type>`. Geprüft wird mit denselben
Klassen (Pydantic). Fehler nennen das Feld, z. B. `polar.velocity: Field required`, und zwar je Fehler eine Meldung
statt einer je möglicher Polarart.

Vorher stand das Schema aller neun Fall-Klassen im Tool. Gemessen mit `json.dumps` über `tools/list`, 14 Tools:

| | `tools/list` | `create_polar` |
|---|---|---|
| vorher (`main` 05bc9c4) | 33 087 Zeichen | 16 434 Zeichen |
| nachher | 19 421 Zeichen (−41 %) | 2 768 Zeichen (−83 %) |

## Sitzung und IDs

Der Kern hält alle Objekte in prozessweiten Datenbanken. Deshalb gibt es **eine Sitzung pro Server-Prozess**
(`docs/headless-core.md`). Jeder Tool-Aufruf hält die Sitzungssperre, Aufrufe laufen also nacheinander.

- Profile und Flugzeuge haben ihren Namen als ID, Flugzeug-Polaren die ID `"<Flugzeug>/<Polare>"`, Ergebnisse
  `r1`, `r2`, …
- Ergebnisse sind Kopien. Sie bleiben nach `reset_session` und nach `load_file` eines `.fl5` lesbar.
- Eine Polare ist nach ihrem ersten Lauf eingefroren. Geänderte Klappen ergeben deshalb immer eine neue Polare
  (`set_flaps`, `sweep_flaps`, `trim` legen sie mit eindeutigem Namen an).
- `sweep_flaps` und `set_flaps` brauchen eine Polare aus `create_polar`, deren Fall der Server kennt. Aus Dateien
  geladene Polaren haben keinen Fall.

## Kompakte Antworten und Ressourcen

Antworten enthalten eine gerundete Tabelle (`serialize.summarize`, höchstens 20 gleichmäßig ausgedünnte Zeilen,
Wertebereiche je Spalte) und eine Ergebnis-ID. Mehr gibt es über drei Wege:

- `get_results(result_id, columns, first_row, max_rows)`: Ausschnitt mit 6 signifikanten Stellen, höchstens
  200 Zeilen je Aufruf.
- Ressourcen `flow5://results/<id>.csv` und `flow5://results/<id>.json`: das vollständige Ergebnis.
- `export(kind="result_csv" | "result_json", path=…, object_id=<id>)`: das Ergebnis als Datei im Workspace.

## Diagramme (#29)

Mit matplotlib liefert der Server Ergebnisse auch als PNG. Gezeichnet wird mit dem Agg-Backend, ohne pyplot und
ohne Display. Ein Bild gibt es **nur auf Anfrage**, keine Tool-Antwort enthält eines. Die Antworten nennen nur
zusätzlich die URI `flow5://results/<id>.png`.

- `plot_result(result_id, y, x, series)`: ein Panel je y-Spalte (höchstens 6) mit Einheit, eine Linie je Wert von
  `series` und eine Legende. Nicht angegebene Teile nehmen die Vorgaben.
- Ressource `flow5://results/<id>.png`: das Vorgabe-Diagramm.

| Ergebnis | Vorgabe |
|---|---|
| `sweep_flaps` | Cm über `deflection` [deg], eine Linie je α (bzw. V, β), wenn mehrere Werte gerechnet wurden |
| `run_polar` | CL, CD, Cm über die Laufvariable (α, V, β oder Steuerwert) |
| `trim` | V, CL, Cm der Suchpunkte über den Steuerwert |
| `time_response` | alle Zustände über `time` [s] (SI/rad) |

Ein Bild kostet deutlich mehr Tokens als die kompakte Tabelle (640 px breit, je Panel 200 px hoch).

## Lange Läufe: Fortschritt, Zeitlimit, Abbruch

`run_polar`, `sweep_flaps` und `trim` melden Fortschritt (`notifications/progress`, sofern der Client ein
Progress-Token mitschickt). Sie teilen die Arbeit in Schritte: Punktgruppen, Ausschläge bzw. Kern-Läufe der
Trimmsuche. `timeout_s` (Vorgabe 300 s, höchstens 3600 s) und ein Abbruch durch den Client wirken **zwischen den
Schritten**. Ein laufender Kern-Schritt läuft immer zu Ende, denn die Bindings unterbrechen den Kern nicht.
Bis dahin gerechnete Punkte bleiben als Ergebnis erhalten. Die Antwort trägt dann `incomplete: "timeout"` bzw.
`"cancelled"`. Je Aufruf sind höchstens 200 Werte bzw. Ausschläge erlaubt, eine Zeitantwort höchstens 100 000
Schritte.

## Fehler

Ungültige Argumente meldet der Server als Tool-Fehler mit einem Hinweis, wie der Aufruf zu korrigieren ist. Bei
Fällen kommt der Feldpfad aus `flow5.case` dazu, bei unbekannten IDs die bekannten IDs. Ist ein Trimmziel nicht
erreichbar, nennt der Fehler die erreichbaren Werte je Steuerwert.

## Integrationstest mit Claude Code

Referenzfall FlyingWingFlaps (`python/tests/data/flying_wing_elevons.xml`, als `flying_wing.fl5` im Workspace)
mit dem Prompt aus #7:

```bash
claude -p "Im Workspace liegt flying_wing.fl5. Trimme den Nurflügel bei 15 m/s und zeige Cm über Klappenwinkel." \
    --mcp-config .mcp.json --strict-mcp-config --allowedTools "mcp__flow5__*"
```

Gemessen am 2026-12-30 (Claude Code 2.1.347, 10 Turns): `load_file` → `trim` (beide Elevons, Verstärkung 1,
`method: vlm2`) → `get_results` → `create_polar` (T1, 15 m/s) → `sweep_flaps` (δ = −10…+10° bei α_trim). Ergebnis:
Trimmung bei δ = +1,47°, α = 2,46°, CL = 0,135; Cm fällt linear um etwa −0,013 je Grad und kreuzt null beim
Trimmwinkel. Mit der Vorgabe-Methode (`triuniform`) liegt der Trimmpunkt bei δ ≈ 0,467°, α ≈ 2,66°. Die
automatisierten Tests (`python/tests/test_mcp_server.py`, In-Memory-Client) prüfen denselben Ablauf, aufgebaut
nur aus Tool-Aufrufen ohne Eingabedateien, gegen die C++-Referenz.

## Grenzen

- Eine Sitzung pro Prozess. Parallele, unabhängige Sitzungen brauchen getrennte Server-Prozesse.
- Abbruch und Zeitlimit greifen nur zwischen Schritten (siehe oben).
- Diagramme sind einfache Liniendiagramme aus den Ergebnisspalten (keine Konturen, Flächen oder 3D-Ansichten).
- `.fl5`-Roundtrip: Neuberechnungen nach dem Laden weichen leicht von denen vor dem Speichern ab (#31).
