# Zeitantwort der Flugdynamik im Kern (#8)

Teil von #1, gefunden in #2. Die Zeitantwort eines T7-Rechenpunkts war nur in `flow5-app` implementiert. Sie liegt jetzt in `flow5-lib` (ohne Qt) und ist damit headless und später aus Python nutzbar. Die GUI ruft nur noch die Kernfunktionen auf, ihr Verhalten ist unverändert.

## Was verschoben wurde

| Funktion | vorher (App) | Methode | jetzt (Kern) |
|---|---|---|---|
| Antwort auf Steuereingabe („Forced response“) | `StabTimeCtrls::fillCurvesForcedResponse`, `getControlInput` | RK4 auf dy/dt = A·y + B·u(t) | `stability::forcedResponse` |
| Antwort auf Anfangsbedingungen | `StabTimeCtrls::fillCurvesPerturbation` | analytisch in der Eigenvektor-Basis | `stability::initialConditionResponse` |
| Zeitverlauf eines Eigenmodes | `StabTimeCtrls::fillCurvesPerturbation` | wie oben, Anfangswert = Eigenvektor | `stability::modalResponse` |
| Lage für die 3D-Modenanimation | `Stab3dCtrls::setMode`, `getPosition` | analytische Integration der Eigenvektor-Komponenten | `stability::modePosition` |

Korrektur zur Analyse in #2: Nur die Antwort auf Steuereingaben wird per RK4 integriert. Anfangsbedingungen und Moden werden analytisch über Eigenwerte und -vektoren berechnet.

Nicht verschoben (Entscheidung in #1): XML-Skripte, Stromlinien, Optimierer, Darstellung.

## Schnittstelle

Header `flow5-lib/api/stabtimeresponse.h`, Quelle `flow5-lib/objects3d/analysis3d/stabtimeresponse.cpp`, freie Funktionen im Namensraum `stability`. Neue Dateien statt Methoden von `PlaneOpp`, damit Upstream-Merges konfliktarm bleiben: an bestehenden Kerndateien ändern sich nur die Dateilisten (`flow5-lib.pri`, `CMakeLists.txt`).

```cpp
stability::ControlHistory ctrl;           // Stützpunkte (t [s], Steuerwert), linear interpoliert,
ctrl.m_Time  = {0.0, 0.2, 0.8, 1.0};      // 0 vor dem ersten und ab dem letzten Punkt
ctrl.m_Value = {0.0, 1.0, 1.0, 0.0};

stability::TimeResponse resp;             // resp.m_Time[i], resp.m_State[i] = {4 Zustände}
bool ok = stability::forcedResponse(opp, /*bLongitudinal*/true, /*iAVLCtrl*/0, ctrl, /*dt*/0.01, /*nSteps*/1000, resp);

stability::initialConditionResponse(opp, true, {1.0, 0.5, 0.1, 0.0}, 0.01, 1000, resp);
stability::modalResponse(opp, /*iMode 0..7*/2, 0.01, 1000, resp);

std::array<double, 6> dof;                // x, y, z, rx, ry, rz [m, rad]
stability::modePosition(opp, 2, /*t*/0.5, dof);
```

- **Zustände** wie in den Zustandsmatrizen von `PlaneOpp`: längs (u, w, q, θ), seitlich (v, p, r, φ). Werte in SI und rad, als Störung um den stationären Zustand.
- **Ein AVL-Control pro Lauf**, wie in der GUI (Entscheidung zu #8). Mehrere Controls gleichzeitig lassen sich später ergänzen.
- **Zeitschritt** `dt` und Schrittzahl `nSteps` gibt der Aufrufer vor. Die GUI-Logik (`dt = max(Gesamtzeit/1000, Δt)`, höchstens 1000 Schritte, jeder n-te Punkt im Plot) sowie die Umrechnung in Anzeige-Einheiten bleiben in der App.
- **Ausgabe**: `forcedResponse` liefert den Anfangszustand bei t = 0 und den Zustand nach jedem Schritt. Die analytischen Antworten liefern die Zeiten i·dt für i = 0…nSteps−1, wie bisher in der GUI. Alle brechen vor dem ersten Wert über `stability::DIVERGENCELIMIT` (1e10) ab.
- **Rückgabe `false`** bei Nicht-T7-Punkt, ungültigem Control- oder Modenindex, `dt ≤ 0`, `nSteps` außerhalb 0…`MAXTIMESTEPS` (10⁶) oder singulärer Modalmatrix.

## Nachweis: Ergebnis unverändert

`API_examples/FlyingWingFlaps` (Referenzfall aus #3) hat einen Abschnitt 4 „Time response“. Er nimmt den getrimmten T7-Punkt bei δ = −3° und vergleicht die Kernfunktionen mit einer **eingefrorenen Kopie des bisherigen GUI-Codes** (`API_examples/FlyingWingFlaps/legacytimeresponse.h`; nur Widget-Zugriffe durch Parameter und `Curve` durch einen Punktspeicher ersetzt):

- Forced response für beide AVL-Controls („pitch“, „roll“), längs und seitlich, Eingabe als B-Spline wie im GUI-Eingabegraphen (Elevon-Puls 0…1 s)
- Anfangsbedingungen längs und seitlich, alle 8 Modalantworten
- jeweils für zwei Zeit-Einstellungen: GUI-Vorgabe (Δt = 0,001 s, 1 s) und Δt = 0,01 s, 10 s
- Modenanimation für die Modenindizes −1…8 (also auch ungültige) an 201 Zeitpunkten

Verglichen werden die Kurvenpunkte, wie die GUI sie vorher und nachher in die Graphen schreibt. Ergebnis (Lauf 2026-12-29): **maximale Abweichung 0** in allen drei Gruppen, also bitgleich.

Gegenprobe: Mit absichtlich verfälschtem Kern (Faktor 1,000001 im RK4-Endschritt und in der Modenamplitude) meldet das Beispiel Abweichungen von 9·10⁻⁵ bzw. 2·10⁻⁶ und endet mit Exit 1.

Plausibilität im Referenzfall:

| Größe | Wert |
|---|---|
| Trimmpunkt | δ = −3°, α = 7,86°, V = 7,90 m/s |
| Kurzzeitschwingung | −14,42 ± 15,08i |
| Phygoide | +0,0039 ± 1,417i (schwach instabil, Kern-Ergebnis des reibungsfreien Modells) |
| Rollmode / Taumelschwingung / Spirale | −17,29 / −0,031 ± 1,130i / −0,0066 |
| Elevon-Puls „pitch“ (TE unten) | q beginnt negativ (Nase senkt sich), Spitze q = −7,1°/s, θ = −5,0° |
| Elevon-Puls „roll“ {+1, −1} | Rollrate beginnt mit dem Vorzeichen von Lde, Spitze p = 5,0°/s |

```bash
tools/headless/run.sh tools/headless/build.sh FlyingWingFlaps
tools/headless/run.sh tools/headless/run_examples.sh FlyingWingFlaps   # Exit 0 = alle 19 Prüfungen bestanden
```

`flow5-app` baut weiterhin im Container (`qmake6 flow5.pro`, GCC 15.3, Qt 6.10), ohne Warnungen in den geänderten Dateien.

## Verhaltensunterschiede (nur Randfälle)

- **Modenanimation**: Die GUI hat Betrag und Phase des Eigenvektors in `setMode` zwischengespeichert. Jetzt liest `modePosition` sie bei jedem Aufruf aus dem aktuellen Rechenpunkt. Unterschied nur, wenn der Rechenpunkt wechselte, ohne dass `setMode` lief (vorher veralteter Eigenvektor).
- **Modalantwort**: Längs/seitlich folgt jetzt aus dem Modenindex (0…3 längs, 4…7 seitlich) statt aus dem Richtungsknopf. Die GUI hält beide konsistent (`stabtimectrls.cpp`, `m_iCurrentMode += 4` bei seitlich).
- **Ungültiger Control-Index**: vorher Ausnahme aus `std::vector::at`, jetzt keine Kurve.
- **Negative Gesamtzeit oder negatives Δt** (die Eingabefelder haben kein Minimum, `stabtimectrls.cpp:497-499`): vorher nur der Startpunkt (Gesamtzeit < 0) bzw. eine rückwärts in der Zeit gerechnete Kurve (beide < 0), jetzt keine Kurve.

## Bekannte Eigenheit (nicht geändert)

Die GUI rechnet bei der Forced Response u, w bzw. v in die Geschwindigkeitseinheit um (`Units::mstoUnit()`), bei Anfangsbedingungen und Moden nicht. Das ist unverändert übernommen. In SI-Einheiten (m/s) macht es keinen Unterschied.
