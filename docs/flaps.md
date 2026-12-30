# Klappen (Steuerflächen) im flow5-Kern – Abdeckung und Nurflügel-Referenzfall

Ergebnis von Issue #3 (Teil von Epic #1). Stand: flow5 v7.60, 2026-12-29. Alle Aussagen sind im Quellcode geprüft (Zeilenangaben), die mit ▶ markierten zusätzlich im Lauf des Referenzfalls `API_examples/FlyingWingFlaps` bzw. von `PlaneRun4`.

## Ergebnis in Kürze

- **Klappen sind über die C++-API vollständig automatisierbar**: Scharnier am Profil, Ausschlag pro Klappe in der Polare, Klappen-Sweep, Trimmung (α bei Cm = 0) pro Klappenstellung, Steuerableitungen für Mischungen (Elevon = Höhe/Quer). Für die Python-API (#4/#5) ist **keine Kern-Änderung nötig**.
- **Klappen wirken in 3D als Rotation der Panels um die Scharnierachse** (VLM und Panel-Methode gleich), nicht als Profil-Deformation. Profil-Deformation gibt es nur in 2D (XFoil) und für den viskosen Widerstand „on the fly“.
- **Nur Hinterkanten-Klappen wirken in 3D.** Vorderkanten-Klappen gibt es nur für 2D-Profilanalysen.
- **Trimmung über Klappe**: Der Kern löst „gegebene Klappe → Trimm-α und Trimm-Geschwindigkeit“ (Typ 7). Die Umkehrung „gegebener Flugzustand → Klappenwinkel“ gibt es weder im Kern noch in der GUI → in der Python-API als Nullstellensuche über diese Kern-Funktion umsetzen.
- **XML** deckt Klappenwinkel und Mischungen der Polare ab, aber nicht die Scharniere (Lücke bewusst nicht geschlossen, #1). Drei Fehler im Umfeld gefunden → #9.

## Datenmodell und Konventionen

| Thema | Befund | Beleg |
|---|---|---|
| Scharnier | gehört zum **Profil**: `Foil::setTEFlapData(bFlap, xhinge, yhinge, angle)`, `setLEFlapData(...)`; x/y als Bruchteil der Sehne bzw. Dicke | `flow5-lib/objects2d/foilobjects/foil.cpp:1123`, `:1132` |
| Klappenwinkel | gehört seit v7.50 zur **Polare**, nicht zum Profil; der Profilwinkel soll 0 bleiben | `Objects2d::cancelTEFlapAngles()` „TE flap angles which have been moved to the polar“, `objects2d.cpp:1546` |
| Klappe in 3D | eine Klappe pro **Surface** (Flügelfeld zwischen zwei Sektionen, je Seite). Ein Feld hat nur dann eine Klappe, wenn die Profile **an beiden Enden** eine TE-Klappe haben; sehr kurze Felder zählen nicht | `Surface::setFlap()` `surface.cpp:650`, `WingXfl::computeGeometry()` `wingxfl.cpp:169–189` |
| Scharnierachse 3D | Gerade durch die Scharnierpunkte **auf der Skelettlinie** an beiden Feldenden; `yhinge` wirkt nur in 2D | `surface.cpp:654–661` |
| Klappen pro Sektion | unterschiedliche Scharnierlagen links/rechts eines Felds möglich (`m_posATE`, `m_posBTE`); Panelzahl auf der Klappe wird gemittelt | `surface.cpp:636–648`, `:912–924` |
| Nummerierung | pro Flügel **von der linken zur rechten Flügelspitze**, 0-basiert in der API, Name `<Flügel>_flap_<n>` 1-basiert ▶ | `wingxfl.cpp:650` („ordered from left tip to right tip“), `PlaneXfl::flapName()` `planexfl.cpp:1583` |
| Vorzeichen | **+ = Hinterkante nach unten** (für beide Seiten; Achse zeigt links und rechts in +y) ▶ CL steigt, Cm fällt mit +δ | Kommentar in `PlaneRun1.cpp`, Rotation `planexfl.cpp:1958–1972` |
| Elevon-Mischung | keine eigene Klappenart. (a) Feste Winkel je Klappe frei setzbar (`flapCtrls(iWing).setValue(iFlap, δ)`) → jede Mischung manuell. (b) **AVL-Controls** = Verstärkungsvektor über **alle Klappen des Flugzeugs** (flugzeugweiter Index links→rechts, Flügel nacheinander), z. B. Höhe `{+1,+1}`, Quer `{+1,−1}` ▶ | `PlanePolar::AVLGain()` `planepolar.cpp:911`, `PlaneXfl::nAVLGains()` `planexfl.cpp:1567`, `PlaneTask::setControlPositions()` `planetask.cpp:2506` |
| Scharniermomente | pro Klappe in `WingOpp::m_FlapMoment` [N·m], um die Scharnierachse (+y), > 0 = Moment Hinterkante nach unten ▶ | `wingxfl.cpp:1923`, `:2043`; Übernahme `planetask.cpp:1917–1920` |

## Wie wird eine Klappe wirksam?

| Verfahren | Mechanismus | Beleg |
|---|---|---|
| 3D, alle Methoden (VLM1/2, Quad-Panel, Tri-Uniform/Linear; dünn und dick) | Basis-Mesh wird vor jeder Rechnung wiederhergestellt (`restoreMesh`), dann werden die **Panels/Knoten der Klappe um die Scharnierachse rotiert**. Die Rotation erfolgt **vor** dem Verbinden der Panels, damit an den Klappenkanten keine Verbindungen entstehen. Die 3D-Geometrie verwendet immer das **unverformte** Basisprofil | `PlaneXfl::setFlaps()` `planexfl.cpp:1900`, Aufruf `planetask.cpp:305–307` |
| 3D viskos, „on the fly“ (XFoil) | XFoil rechnet das **deformierte Profil** (`setTEFlapAngle(θ)` + `setFlaps()`) je Feld; optional Transition am Scharnier (`setTransAtHinge`) | `PlaneTask::computeSurfaceDragOTF()` `planetask.cpp:2770` |
| 3D viskos, interpoliert | Interpolation in **allen** Typ-1-Profilpolaren des Profils nach Re und Cl – **ohne** Klappenwinkel. Der Profilwiderstand bei ausgeschlagener Klappe wird damit nicht erfasst → für Klappen-Sweeps „on the fly“ verwenden | `Objects2d::getPlrPointFromCl()` `objects2d.cpp:549` |
| 2D (XFoil) | Profil-Deformation `Foil::setFlaps()`: TE-Winkel aus der Profilpolare (`Theta`), LE-Winkel vom Profil; Profil-Polartyp 6 = Klappenwinkel-Sweep bei festem α. Scharniermoment im `OpPoint` | `xfoiltask.cpp:414–415`, `:644–649`; `foil.cpp:1604` |
| Vorderkanten-Klappe in 3D | nur im Umriss (Darstellung), keine Analyse | `surface.h:70` „only supports trailing edge flaps“, `wingxfl.cpp:2735` |

## Polartypen

| Typ | Klappen | Beleg |
|---|---|---|
| T1 (feste V), T2 (fester Auftrieb), T3 (Gleitflug), T4 (festes α), T5 (Schiebewinkel), T8 | feste Winkel je Klappe aus `flapCtrls` (der Header-Kommentar „T123578“ ist unvollständig: T4 ist im Code enthalten, `isType123458()`) | `planetask.cpp:296–307`, Assert `planexfl.cpp:1903` |
| T6 (Control-Polar) | **eigener Mechanismus**: pro Flügel eine Liste `CtrlRange` (Index 0 = Neigung des ganzen Flügels, 1… = Klappen), linear über den Steuerparameter t∈[0,1] interpoliert, ebenso V, α, β, Masse, Schwerpunkt. Kein Trimmen. `flapCtrls` werden nicht verwendet | `T6Loop()` `planetask.cpp:664`, `setRangePositions3/4` `planexfl.cpp:1752`/`:1674`, `resetAngleRanges()` `planepolar.cpp:964` |
| T7 (Stabilität) | `flapCtrls` sind **Verstärkungen [°/Steuereinheit]**; Klappe = Verstärkung × Steuerwert der Liste. Pro Steuerwert: **Trimm-α (Cm = 0)** und Trimm-V aus Gewicht = Auftrieb, dann Stabilitäts- und – für aktive AVL-Controls – **Steuerableitungen** (Vorwärtsdifferenz, Δ = 0,001 Steuereinheit), Zustandsmatrizen und Eigenwerte ▶ | `T7Loop()` `planetask.cpp:1963`, `setFlaps(…, ctrl)` `planexfl.cpp:1945–1948`, `computeTrimmedConditions()` `p3analysis.cpp:1195`, `computeControlDerivatives()` `planetask.cpp:2400` |

**AVL-Controls** wirken nur in T7 (Steuerableitungen und B-Matrizen der Zustandsraumdarstellung); sie verändern den Rechenpunkt selbst nicht. Die Zeitantwort auf Steuereingaben, die diese B-Matrizen nutzt, liegt seit #8 im Kern (`stability::forcedResponse`, [time-response.md](time-response.md)).

## Trimmung über Klappen

- **Im Kern (T7)**: für jeden vorgegebenen Klappenwinkel wird α so bestimmt, dass Cm = 0 (`getZeroMomentAngle`), dann V = √(m·g/Fz). Kein Ergebnis, wenn bei Cm = 0 kein positiver Auftrieb entsteht („Unsuccessful attempt to trim“) ▶.
- **Nicht vorhanden – weder Kern noch GUI**: Klappenwinkel für einen Ziel-Flugzustand (Ziel-CL/-V oder Cm = 0 bei festem α). Keine Fundstelle in `flow5-app` (Suche nach „trim“, `flapCtrl`, `setFlapAngleValue`; der Partikelschwarm-Optimierer kennt keine Klappen).
- **Empfehlung für #5**: in Python über die vorhandene Kern-Funktion lösen (T7-Lauf je Kandidat + Nullstellensuche bzw. Interpolation über einen T7-Sweep). Keine Kern-Änderung.

## Abdeckungs-Matrix „Klappen: API / XML / nur GUI“

| Fähigkeit | C++-API (`flow5-lib`) | XML (`flow5-io-lib`) | nur GUI |
|---|---|---|---|
| TE-Scharnier am Profil (x, y) | ✅ `Foil::setTEFlapData` | ❌ kein Foil-XML; `.dat` nur Koordinaten. Datei-Weg nur über Projektdatei `.fl5` (`serialization.cpp:1031`) | – |
| LE-Scharnier am Profil | ✅ `Foil::setLEFlapData` (nur 2D wirksam) | ❌ | – |
| Klappenwinkel 2D (Profilpolare) | ✅ `Polar::setTEFlapAngle`, T6-Profilpolare | ✅ `<Theta>` (`xml/foil/xmlpolarreader.cpp:116`) | – |
| Klappen am Flügel (Anzahl, Namen, Achse) | ✅ `WingXfl::nFlaps`, `PlaneXfl::flapName` (aus Profilen abgeleitet) | indirekt: Plane-XML referenziert Profile nur per Name | – |
| Feste Klappenwinkel T1–T5, T8 | ✅ `PlanePolar::resizeFlapCtrls`, `flapCtrls(iw).setValue` | ✅ `<Flap_settings><Wing_N><flap_k>` (Lesen `xmlplanepolarreader.cpp:267`, Schreiben `xmlplanepolarwriter.cpp:187`) ▶ | – |
| Klappen-Verstärkung T7 | ✅ wie oben, Wert = °/Steuereinheit | ✅ `<Flap_settings>` ▶ | – |
| Mischungen / AVL-Controls (T7) | ✅ `addAVLControl(AngleControl(name, gains))` | ✅ `<AVL_controls><Control><Name>/<gains>`; geschrieben nur für T7 ▶ | – |
| Klappen-Bereiche T6 | ✅ `m_AngleRange` (öffentliches Member), `resetAngleRanges` | ✅ `<Angle_range>`; `Operating_range`/`Inertia_range` seit #9 mit `%g` geschrieben (vorher ganzzahlig gerundet) | – |
| Klappen-Sweep 3D | ✅ T1-Polaren je Winkel ▶, T6, T7 ▶ | ✅ über mehrere Polar-Dateien | – |
| Trimmung α(δ) | ✅ T7 ▶ | ✅ (T7-Polare) | – |
| Klappenwinkel für Ziel-Flugzustand | ❌ (Python, s. o.) | ❌ | ❌ |
| Ergebnisse: CL, Cm, Scharniermomente | ✅ `PlaneOpp::aeroForces()`, `WOpp(iw).m_FlapMoment` ▶ | – (Text-Export der Polare) | – |
| Steuerableitungen, B-Matrizen | ✅ `PlaneOpp::m_SD.Xde…Nde`, `m_BLong/m_BLat` ▶ | – | – |
| Zeitantwort auf Klappeneingabe | ✅ `stability::forcedResponse` (#8) ▶ | ❌ | ✅ (ruft den Kern) |
| Profil-Klappe einstellen, Panels drehen (Editor/Ansicht) | ✅ (GUI ruft `setTEFlapData`, `setFlaps`, `setRangePositions*` des Kerns) | – | Darstellung |

## Referenzfall `API_examples/FlyingWingFlaps`

Gepfeilter Nurflügel mit zwei Elevons, rein per C++-API aufgebaut (kein XML-Input; XML wird nur mit dem vorhandenen Writer geschrieben und zurückgelesen).

| Größe | Wert |
|---|---|
| Spannweite / Fläche / MAC | 2,0 m / 0,450 m² / 0,233 m |
| Sektionen | Wurzel y=0 (c=0,30 m) · Knick y=0,40 m (c=0,24, Versatz 0,18, −1°) · Spitze y=1,0 m (c=0,15, Versatz 0,45 ≈ 24° VK-Pfeilung, −4° Schränkung) |
| Profil | NACA 0010; Außenfelder mit TE-Klappe bei 75 % Sehne (Elevon), Innenfeld ohne Klappe |
| Masse / Schwerpunkt | 0,85 kg / x = 0,242 m → Neutralpunkt x = 0,266 m, **Stabilitätsmaß 10 % MAC** |
| Methode | Tri-Uniform, dünne Flächen, reibungsfrei (CL, Cm, Scharniermomente sind reibungsfreie Größen) |

```bash
tools/headless/run.sh tools/headless/build.sh FlyingWingFlaps
tools/headless/run.sh tools/headless/run_examples.sh FlyingWingFlaps   # Exit 0 = alle Prüfungen bestanden, ~6 s
```

Das Beispiel ist zugleich **Regressionstest**: 19 Prüfungen (13 aus #3, 6 zur Zeitantwort aus #8, siehe [time-response.md](time-response.md)), Exit-Code ≠ 0 bei einer Abweichung; es ist in die Standardliste von `build.sh`/`run_examples.sh` aufgenommen.

### Ergebnisse (Lauf 2026-12-29)

T1, V = 15 m/s, beide Elevons gleich, α = 4°:

| δ [°] | CL | Cm | Scharniermoment je Elevon [N·m] |
|---|---|---|---|
| −10 | 0,0108 | +0,1189 | +0,0172 |
| −5 | 0,1229 | +0,0572 | +0,0067 |
| 0 | 0,2345 | −0,0054 | −0,0039 |
| +5 | 0,3400 | −0,0659 | −0,0133 |
| +10 | 0,4382 | −0,1229 | −0,0213 |

dCL/dδ = 0,0214/°, dCm/dδ = −0,0121/°, dCL/dα = 0,0824/°, dCm/dα = −0,0083/°.

T7, Elevon-Verstärkung 1 °/Einheit, AVL-Controls „pitch“ {+1,+1} und „roll“ {+1,−1}:

| δ [°] | α_trim [°] | V_trim [m/s] | CL | Mde pitch | Lde roll |
|---|---|---|---|---|---|
| −6 | 12,62 | 6,15 | 0,794 | −0,0296 | 0,1185 |
| −4 | 9,41 | 7,17 | 0,586 | −0,0406 | 0,1635 |
| −2 | 6,34 | 8,89 | 0,383 | −0,0628 | 0,2534 |
| 0 | 3,36 | 12,91 | 0,181 | −0,1328 | 0,5369 |

(Mde/Lde dimensionsbehaftet [N·m/°], wachsen daher mit V².)

### Plausibilisierung

- **Vorzeichen**: +δ erhöht CL und macht Cm negativer (kopflastig) – wie für eine Hinterkanten-Klappe erwartet; bestätigt „+ = Hinterkante unten“.
- **Klappenwirksamkeit**: τ = (dCL/dδ)/(dCL/dα · Flächenanteil 0,52) ≈ 0,50. Dünnes-Profil-Theorie für 25 % Klappentiefe: τ₂D = 1 − (θ_f − sin θ_f)/π mit cos θ_f = 2·0,25 − 1 → τ₂D ≈ 0,61. Der etwas kleinere 3D-Wert passt zu Pfeilung, Teilspann-Klappe und der groben Flächen-Abschätzung.
- **Scharniermoment**: bei +δ und bei steigendem α wird es negativer (Luftkraft drückt die Hinterkante hoch); links = rechts bei symmetrischem Ausschlag.
- **Trimmung**: Nurflügel trimmt nur mit Reflex (δ ≤ 0). Für δ > 0 findet der Kern bei Cm = 0 keinen positiven Auftrieb und verwirft den Punkt (beobachtet für δ = +2…+10°). α_trim fällt, V_trim steigt mit δ; Kontrolle Gewicht = Auftrieb: δ = 0 → CL = 2mg/(ρV²S) = 2·0,85·9,81/(1,225·12,91²·0,45) = 0,181 ✓.
- **Mischung**: „pitch“ erzeugt kein Rollmoment, „roll“ kein Nickmoment (Symmetrie, < 0,1 %).
- **XML**: T7-Polare mit `Flap_settings` und `AVL_controls` übersteht Schreiben (vorhandener Writer) und Lesen (`io::importAnalysisFromXML`) unverändert.

## Befunde außerhalb des Referenzfalls

Gesammelt in **#9** (keine Änderung in #3 – Upstream-Code bzw. XML, das nicht erweitert wird); Stand nach #9 je Punkt:

1. ▶ **Behoben in #9:** Polar-XML auf `<Flap_settings>` umgestellt, Profile im Beispiel mit Scharnier (75 % Tiefe); das Log zeigt jetzt „rotating flap“ (Querruder ±5°, Höhenruder 3°). Vorher: **`PlaneRun4` rechnete ohne Klappen**, obwohl seine Polar-XML Klappenwinkel enthält: die Datei verwendet `<Flaps><main_wing_flap_1>…`, der Reader kennt nur `<Flap_settings>` (`xmlplanepolarreader.cpp:207`) und überspringt das Element stillschweigend; außerdem haben die Profile des Beispiels keine Scharniere. Im Log steht „Setting flap positions“ ohne eine einzige „rotating flap“-Zeile. Die in #3 ursprünglich notierten Tags `<Flaps>`/`<main_wing_flap_N>` stammen aus dieser Datei und sind **nicht** das Format des Readers.
2. ▶ **Behoben in #9** (`PlaneTask::computePlane` übergibt T6: Winkel aus `angleRange(iw, k+1)`, T7: Verstärkung × Steuerwert; Beleg vorher: CD_viskos −10 % bei T6, −6 % bei T7 gegenüber T1 mit gleichen Ausschlägen). Vorher: **Viskos „on the fly“ übergab bei T6 und T7 nicht den tatsächlichen Klappenwinkel**: `computePlane()` reicht immer `flapCtrls(iw)` an `computeViscousDragOTF()` (`planetask.cpp:1440`) – bei T7 ist das die Verstärkung statt Verstärkung × Steuerwert, bei T6 werden die `CtrlRange`-Winkel nicht berücksichtigt. Nur Code-Befund, nicht im Lauf geprüft.
3. **Behoben in #9** (Teil 3, `%g` wie die übrigen Zahlen-Elemente). Vorher: **XML-Writer T6**: `Operating_range` und `Inertia_range` werden mit `%3.f` (0 Nachkommastellen) geschrieben (`xmlplanepolarwriter.cpp:216–232`) → z. B. Masse 0,85 kg wird als `1` exportiert.
4. **Dokumentiert in #9, kein Kern-Fix** (betrifft 13 Upstream-Header; Workarounds in `docs/headless-core.md`, Abschnitt „Installierte Header“). Befund: **Installierte Header**: `xmlplanepolarwriter.h` und 12 weitere XML-Reader/-Writer-Header inkludieren `<api/xflxmlwriter.h>` bzw. `<api/xflxmlreader.h>` – im Installationsverzeichnis liegen diese Header ohne `api/`-Unterordner; `build.sh` ergänzt daher `-I flow5-io-lib` für die Beispiele.
5. Hinweis: `flow5-lib/objects3d/xml/` ist eine nicht gebaute Kopie der XML-Reader/-Writer (in keiner `.pro`/`CMakeLists` referenziert) – bei Änderungen an XML-Code nicht verwechseln.

## Folgerungen für die Python-API (#4, #5)

- Abzubilden: `Foil.set_te_flap(x_hinge, y_hinge)`, `PlanePolar.flap_angles[wing][flap]`, `PlanePolar.avl_controls` (Name + Verstärkungsvektor über alle Klappen), T6-Bereiche; Ergebnisse `CL/Cm/…`, Scharniermomente, Steuerableitungen.
- Konventionen (links→rechts, + = unten, flugzeugweiter AVL-Index) in der Python-API **benennen** statt nur indizieren (z. B. Elevon „links/rechts“).
- Profil-Winkel am `Foil` in 3D auf 0 halten (Winkel gehört zur Polare).
- Klappen-Sweeps viskos nur „on the fly“ rechnen (interpolierter Widerstand ignoriert den Klappenwinkel) (Befund 2 aus #9 ist behoben).
- „Klappenwinkel für Flugzustand“ als Python-Funktion über T7 (keine Kern-Änderung).
