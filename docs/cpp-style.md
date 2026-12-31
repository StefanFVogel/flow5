# C++-Stil von flow5 (Upstream `techwinder/flow5`)

Ergebnis von Issue #16 (Teil von Epic #1). Stand: flow5 v7.60, 2026-12-29.

Der Stil ist **aus dem Upstream-Code gemessen**, nicht festgelegt. Ziel: Neuer Code im Fork (Kern-Änderungen, Bindings, Beispiele) sieht aus wie Upstream-Code, damit Upstream-PRs mergebar bleiben und Diffs klein sind. Die Regeln gelten zunächst nur lokal in diesem Repo; eine Übernahme als Profil in `dev-standards` ist ein eigener Schritt.

- Alle Zahlen stammen aus [cpp-style-metrics.md](cpp-style-metrics.md) und sind mit [`tools/cpp-style/measure_cpp_style.py`](../tools/cpp-style/measure_cpp_style.py) reproduzierbar.
- Stichprobe: **alle** `.h`/`.cpp` der vier Module, also 941 Dateien und 325 854 Zeilen (keine Auswahl).

| Modul | Dateien | Zeilen | Charakter |
|---|---|---|---|
| `flow5-lib` | 279 | 96 134 | Kern, reines STL, kein Qt (außer nicht gebautem `objects3d/xml/`) |
| `flow5-io-lib` | 53 | 17 650 | Import/Export, Qt6Core (`QString`) |
| `XFoil-lib` | 4 | 14 181 | C++-Übersetzung des Fortran-Originals (eine Datei mit ~13 000 Zeilen) |
| `flow5-app` | 605 | 197 889 | Qt-GUI (Widgets, OpenGL) |

**Einstufung** (Schwellen aus `/analyze`): **verbindlich** = in den Kern-Modulen `flow5-lib` und `flow5-io-lib` jeweils ≥ 80 % (Abweichungen sind Befunde). **Dominant** = 80–99 %, Ausreißer werden benannt. Unter 80 % steht ein Merkmal unter [uneinheitlich / offen](#uneinheitlich--offen). Angaben in der Form „88 / 75 / 95 / 91 %“ beziehen sich immer auf lib / io / XFoil / app.

> Heuristik-Hinweis: Gezählt wird per Regex auf kommentar- und stringfreiem Text, nicht mit einem C++-Parser. Die Anteile sind belastbar, Einzelzahlen können um wenige Prozent abweichen.

---

## Verbindlich (Upstream-Stil)

### 1. Datei- und Header-Aufbau

| Regel | Beleg (lib / io / XFoil / app) | Beispiel | Gegenbeispiel |
|---|---|---|---|
| **GPL-v3-Kopf** als `/****…****/`-Block am Dateianfang (`flow5 application`, `Copyright © 2025 André Deperrois`). Gilt in **jeder** `.h`/`.cpp`. | 100 / 100 / 75 / 100 % | `flow5-lib/api/foil.h:1-23` | `XFoil-lib/xfoil-lib_global.h` (einzige Datei ohne Kopf) |
| **`#pragma once`**, keine `#ifndef`-Guards | 99 / 96 / 67 / 100 % der Header mit Guard | `flow5-lib/api/foil.h:25` | `#ifndef` nur in den drei `*_global.h`: `flow5-lib/api/fl5lib_global.h`, `flow5-io-lib/api/flow5-io-lib_global.h`, `XFoil-lib/xfoil-lib_global.h` |
| **Dateinamen klein**, ohne Trennzeichen, Endung `.h`/`.cpp`, Name = Klasse in Kleinbuchstaben (`PlaneXfl` → `planexfl.h`) | 100 % in allen Modulen | `flow5-lib/api/planexfl.h` | – (Ausnahme mit Bindestrich/Unterstrich: `*_global.h`, `flow5-io.h`) |
| **Includes mit spitzen Klammern**, auch für Projekt-Header (die Include-Pfade stehen in `.pri`/`.pro`) | 100 / 100 / 83 / 95 % | `flow5-lib/objects2d/foilobjects/foil.cpp:29-36` | `flow5-lib/api/cubicspline.h:31` (`#include "spline.h"`), in `flow5-app` 285×, z. B. `flow5-app/modules/xobjects.cpp:30` |
| **Export-Makro** je Library vor dem Klassennamen: `FL5LIB_EXPORT` (577×), `FL5IOLIB_EXPORT` (69×), `XFOILLIBSHARED_EXPORT` (3×); freie Funktionen ebenso | – | `flow5-lib/api/foil.h:37` `class FL5LIB_EXPORT Foil : public XflObject`, `flow5-io-lib/api/flow5-io.h:91` | – |
| Vorwärtsdeklarationen (`class BSpline;`) statt Includes im Header, wo möglich | – | `flow5-lib/api/foil.h:35` | – |

### 2. Formatierung

| Regel | Beleg | Beispiel | Gegenbeispiel |
|---|---|---|---|
| **4 Leerzeichen**, keine Tabs | Einrückung Vielfaches von 4: 96 / 99 / 95 / 99 %; Tabs < 0,1 % | durchgängig | 59 Tab-Zeilen in lib, z. B. Kommentarausrichtung in `flow5-lib/api/foil.h:225` |
| **Allman**: `{` auf eigener Zeile – bei Klassen, Funktionen und Kontrollblöcken | 99 / 100 / **63** / 100 % | `flow5-lib/objects2d/foilobjects/foil.cpp:42-45` | `flow5-lib/objects3d/planeobjects/fuse/fuseflatfaces.cpp:201` `if(n0>=0) {`; XFoil siehe [Modulunterschiede](#modulunterschiede) |
| **`else` auf eigener Zeile**, nie `} else` | 100 % in allen Modulen | – | keins gefunden |
| **Zugriffsspezifizierer eine Stufe eingerückt**, Member zwei Stufen (`class X` / `{` / `    public:` / `        void f();`) | 99 / 100 / 100 / 99 % | `flow5-lib/api/foil.h:37-41` | 10 Stellen in Spalte 0, z. B. in `flow5-app` |
| **Namespace-Inhalt eingerückt**, `{` auf eigener Zeile | 45 von 46 Namespace-Blöcken | `flow5-lib/api/objects2d.h:41-44` | `flow5-lib/api/mathelem.h:34` |
| **Kein Leerzeichen nach `if`/`switch`/`while`**: `if(x)` | `if(`: 88 / 75 / 95 / 91 % | `flow5-lib/objects2d/foilobjects/foil.cpp:50` `if(pFoil) copy(pFoil);` | `flow5-lib/objects2d/objects2d.cpp:222` `if (pOpp == pOldOpp)` |
| **Zuweisung mit Leerzeichen**: `a = b;` | 94 / 81 / 100 / 97 % | `flow5-lib/objects2d/foilobjects/foil.cpp:73` | `flow5-lib/api/foil.h:116` `{m_bTEFlap=b;}` (Einzeiler-Setter sind eng) |
| **Default-Argumente ohne Leerzeichen**: `bool bMeta=true` | 99 / 100 / 95 / 95 % | `flow5-lib/api/foil.h:106` | 118× in `flow5-app` |
| **Komma mit folgendem Leerzeichen**: `f(a, b)` | 93 / 91 / 59 / 89 % | `flow5-lib/api/foil.h:125` | `fl5Color(155,155,155)` in `flow5-lib/objects2d/foilobjects/foil.cpp:67` |
| **Einzeilige Inline-Rümpfe ohne Innenleerzeichen**: `{return m_x;}`, `{m_x=x;}` | 100 / 85 / 100 / 100 % | `flow5-lib/api/foil.h:166` `bool isFilled() const {return m_bFill;}` | 7× `{ return …; }`, davon 2 in `flow5-io-lib` |
| **Zeiger und Referenz am Namen**: `Foil *pFoil`, `Vector2d const &pt` | `*` am Namen: 88 / 94 / 92 / 94 %, `&` am Namen: 95 / 97 / 100 / 95 % | `flow5-lib/api/foil.h:51` | `flow5-lib/api/foil.h:45` `Vector2d const& pt`, `flow5-lib/api/planexfl.h:193` `int wingIndex(WingXfl* pWing) const;` |
| **Zwei Leerzeilen** zwischen Funktionsdefinitionen in `.cpp` (ein Doku-Kommentar direkt über der Funktion gehört zur Funktion) | 90 / 89 / 76 / 96 % | `flow5-lib/objects2d/foilobjects/foil.cpp:46-54` | 3+ Leerzeilen: 5 % lib, 18 % XFoil |

### 3. Benennung

| Regel | Beleg | Beispiel | Gegenbeispiel |
|---|---|---|---|
| **Klassen in PascalCase**, Domänen-Kürzel bleiben groß (`PlaneXfl`, `WingXfl`, `XFoilTask`) | 98 / 100 / – / 84 % | `flow5-lib/api/planexfl.h` | OpenGL-Klassen in `flow5-app` mit kleinem Präfix `gl3d…` (`gl3dXPlaneView`) sowie `fl5Color` (`flow5-lib`) – eine eigene Konvention (16 % in app) |
| **Methoden in camelCase**, Abkürzungen am Anfang bleiben groß (`TEGap()`, `LEFlapAngle()`) | Beginn klein: 96 / 100 / 90 / 99 % | `flow5-lib/api/foil.h:51` | die großen Anfänge sind fast nur solche Abkürzungen, z. B. `foil.h:61` `TEGap()` |
| **Getter ohne `get`**: `name()`, `area()`, Setter mit `set`: `setName()`, Bool-Abfragen mit `is`/`has` | `x() const` ohne `get`: 100 % (lib 1376 : 2, app 594 : 2); `void setX(` 706× lib; `bool is…/has…()` 303× lib | `flow5-lib/api/foil.h:114-116` `hasTEFlap()` / `setTEFlap()` | `flow5-lib/api/polar.h:80` `getCm0()`, `flow5-app/interfaces/opengl/controls/gl3dgeomcontrols.h:62` `getDistance()` |
| **Member-Präfix `m_`**, statische Member **`s_`** | in Klassen: lib 95 %, io 100 %, app 99 % | `flow5-lib/api/foil.h:225` `m_Description`, `XFoil-lib/xfoil.cpp:31` `XFoil::s_bCancel` | Werttypen mit öffentlichen Feldern ohne Präfix: `Vector3d::x/y/z` (`flow5-lib/api/vector3d.h:41-43`); XFoil siehe unten |
| **Bool-Member `m_b…`** / `s_b…` | 99 % in allen Modulen | `flow5-lib/api/foil.h:228` `m_bFill` | 7 Stellen ohne `b` |
| **Zeiger-Member `m_p…`** | lib 81 %, io 100 %, app 95 % (davon 52 % mit Widget-Kürzel, siehe app) | `flow5-lib/analysis3d/task3d.cpp:76` `m_pPA` | `double *m_dCp` (Zahlen-Arrays mit `m_d…`) |
| **Container-Member/-Globale `oa`** („object array“) für Vektoren von Objektzeigern | – | `flow5-lib/api/objects2d.h:44` `s_oaFoil` | – |
| **Zeiger-Parameter auf Objekte `p…`**: `Foil const *pFoil` | 74 / 99 / 0 / 84 % | `flow5-lib/api/foil.h:106` | numerische Arrays (`double *x`, `int *p`) tragen **kein** `p` (99 %), z. B. `flow5-lib/api/panel3.h:89` – das ist Regel, kein Ausreißer |
| **Bool-Parameter `b…`**: `bool bMeta` | 94 / 94 / 67 / 90 % | `flow5-lib/api/foil.h:106` | `void setTEFlap(bool b)` (`foil.h:116`) |
| **Enums**: unscoped `enum enumXxx {WERT1, WERT2};`, Werte in GROSSBUCHSTABEN, meist in Namespace (`xfl::`) oder Klasse | `enum enum…`: 32 von 34 (lib), 19 von 23 (app); `enum class`: 0 | `flow5-lib/api/enums_objects.h:30` `enum enumPolarType {T1POLAR, …}` | `flow5-lib/api/testpanels.h:45` `enum PANELMETHOD`; einige Werte in PascalCase (`flow5-lib/api/part.h:41` `enumPartType {Wing, Fuse, Sail, OtherPart}`) |
| **Konstanten** als `#define NAME wert` (GROSS) oder `const double NAME` in Namespaces; kein `constexpr` | `#define`: 59 / 0 / 19 / 83; `constexpr`: 0 | `flow5-lib/objects2d/foilobjects/foil.cpp:39` `#define MIDPOINTCOUNT 103` | – (für neuen Code siehe [offen](#uneinheitlich--offen)) |

### 4. Sprache, Bibliotheken, Ownership

| Regel | Beleg | Beispiel / Gegenbeispiel |
|---|---|---|
| **C++20** (`CONFIG += c++20`, `CMAKE_CXX_STANDARD 20`), Mindest-GCC 13.3 wegen `std::format` | `flow5-lib/flow5-lib.pro:15`, `flow5-lib/CMakeLists.txt:8`, `flow5-app/flow5-app.pro:30` | `XFoil-lib/XFoil-lib.pro:17` fällt bei Qt 5 auf C++17 zurück |
| **Kern = STL, kein Qt**: `std::vector`, `std::string`, `std::format` (1028× in lib), `std::thread` für Parallelität | lib: `std::vector` 16,4/kLOC, `QVector` 0,1/kLOC (nur im nicht gebauten `objects3d/xml/`) | `flow5-lib/analysis3d/task3d.cpp:188`; `flow5-lib/objects2d/analysis2d/polarnamemaker.cpp:100` |
| **`nullptr`**, nie `NULL` | 100 % (1 × `NULL` in app) | – |
| **`override`** bei überschriebenen virtuellen Methoden; `virtual` in der Basisklasse | `override` 528× lib, 1132× app | `flow5-lib/api/quadmesh.h:50` |
| **Funktions-Casts** `int(x)`, `double(n)`; `static_cast` seltener, C-Casts praktisch nie | funktional 93 / 90 / 100 / 80 % | `flow5-lib/api/foil.h:150` `int(m_Node.size())` |
| **Wenig modernes C++**: `auto` (35×), Lambdas (14×), range-for (49×), `= default` (25×) sind selten; **kein** `constexpr`, `noexcept`, `[[nodiscard]]`, Templates, `using`-Aliase, `std::optional`, `std::map` | siehe [Messbericht](cpp-style-metrics.md#stilmerkmale-je-modul) | `flow5-lib/api/node.h:78` `virtual ~Node() = default;`, `flow5-lib/objects3d/sailobjects/sails/sailspline.cpp:533` |
| **Ownership mit Rohzeigern**: `new`/`delete`, Objekte gehören den globalen Stores (`Objects2d::s_oaFoil`, `Objects3d`) bzw. in Qt dem Parent-Widget; **keine Smart Pointer** | `unique_ptr`/`shared_ptr`/`QScopedPointer`: 0 in allen Modulen; `new` 118× lib, 5094× app | `flow5-lib/objects2d/objects2d.cpp:46` `delete s_oaFoil.at(i);`, `flow5-lib/objects2d/analysis2d/xfoiltask.cpp:299` |
| **Fehlerbehandlung über Rückgabewerte**: `bool` + Log-String als Out-Parameter (`std::string &logmsg` 67×, `&log` 24×); **keine eigenen Exceptions** | `return false;` 5,4/kLOC lib; `throw` 1× in allen Modulen (`flow5-lib/objects3d/planeobjects/fuse/fuse.cpp:247`) | `flow5-lib/api/quadmesh.h:50` `cleanMesh(std::string &logmsg)`; `try`/`catch` nur um Fremdbibliotheken (gmsh, OpenCASCADE, `std::runtime_error`): `flow5-lib/panels/mesh/gmesh_globals.cpp:417`, `flow5-lib/objects3d/planeobjects/fuse/fuse.cpp:250` |
| **Doxygen** mit `/** … */` vor Funktionen/Klassen und `/**< … */` hinter Membern; `@brief` statt `\brief` | lib: `/** */` 11,5/kLOC, `/**< */` 7,7/kLOC; `@brief` 72, `\brief` 0 | `flow5-lib/api/foil.h:225-228`, `flow5-lib/api/apilog.h:31` |

---

## Uneinheitlich / offen

Diese Merkmale sind **nicht** verbindlich. Für neuen Code steht jeweils ein Vorschlag dabei; die Entscheidung trifft Stefan.

| Merkmal | Messung (lib / io / XFoil / app) | Befund | Vorschlag für neuen Code |
|---|---|---|---|
| **Leerzeichen um binäre Operatoren** (`a+b` vs. `a + b`) | eng: 68 / 81 / 58 / 80 % | überwiegend eng, aber in denselben Dateien gemischt (`flow5-lib/objects2d/foilobjects/foil.cpp:57` `k=0;k<…` neben `:73` `m_Color = …`). `clang-format` kann „eng“ nicht abbilden. | offen: tolerieren, was `clang-format` liefert (`a + b`), oder per Hand eng |
| **`for(` vs. `for (`** | `for(`: 77 / 56 / 35 / 80 % | in io und XFoil gemischt | wie `if(`: ohne Leerzeichen (`clang-format` setzt das so um) |
| **`const`-Stellung** (`T const &` vs. `const T &`) | Referenzen: 83 / 80 / – / 71 %, Zeiger: 79 / 78 / – / 85 % | `T const &` dominiert, aber in app knapp unter 80 %; mitunter innerhalb einer Datei gemischt (`flow5-lib/api/foil.h:41` `Foil(const Foil *pFoil)` neben `:106` `Foil const *pSrcFoil`; `flow5-lib/objects3d/planeobjects/plane/planexfl.cpp:57`) | `T const &` / `T const *` (Mehrheit, Ausgangsbefund im Issue) |
| **Include-Reihenfolge** | lib: std → Projekt 48 %, nur Projekt 41 %; app: Qt → Projekt 66 %; Blöcke alphabetisch sortiert: nur 37 / 41 / – / 25 % | eigener Header in `.cpp` an erster Stelle nur 40 / 65 / 0 / 8 % (lib meist: std-Header, dann eigener Header, dann andere – `foil.cpp:26-36`) | Gruppen std → Qt → Fremdbibliothek → Projekt, durch Leerzeile getrennt; **nicht** automatisch sortieren (`SortIncludes: Never`) |
| **Zeilenlänge** | > 100 Zeichen: 3,4 / 2,5 / 0,6 / 2,1 % der Zeilen; > 150: 0,3 / 0,1 / 0,0 / 0,1 % | kein festes Limit, lange Signaturen und Doku-Kommentare bleiben einzeilig | kein hartes Limit (`ColumnLimit: 0`); ~120 Zeichen als Richtwert |
| **Ausrichtung in Spalten** (Zuweisungsblöcke, Member-Kommentare, Deklarationen) | nicht gezählt, sichtbar in `foil.cpp:67-71`, `foil.h:61-73`, `objects2d.h:44-46` | punktuell, nicht systematisch | nicht erzwingen; vorhandene Ausrichtung in geänderten Blöcken beibehalten |
| **Kommentare** | ganze Kommentarzeilen 32,7 / 33,7 / 123 / 15,1 je kLOC; auskommentierter Code 6,0 / 4,5 / 18,1 / 4,7 je kLOC | viel auskommentierter Code (`flow5-lib/api/foil.h:180-181`) | im Fork keinen auskommentierten Code hinzufügen (`coding-general.md`), Doxygen wie Upstream |
| **Assertions** | `assert(`: 104 / 8 / 0 / 4; `Q_ASSERT`: 1 / 1 / 0 / 129 | Kern nutzt `assert`, app `Q_ASSERT` | Kern: `assert` aus `<cassert>` (kein Qt) |
| **Struct-Member** | in `struct`: `m_` 107, ohne Präfix 72 (lib) | Werttypen mal mit, mal ohne Präfix | Klassen immer `m_`; einfache Datenträger ohne Präfix nur bei Werttypen à la `Vector3d` |
| **Trailing Whitespace** | 5,5 / 5,0 / 0,3 / 5,6 je kLOC | vorhanden, aber selten | in neuen Zeilen vermeiden |
| **Konstanten in neuem Code** | `#define` vs. `const` vs. kein `constexpr` | Upstream nutzt `#define`/`const double`; `coding-general.md` verlangt benannte Konstanten | `#define NAME` im Upstream-Stil für Kern-Änderungen; `constexpr` nur in Bindings (siehe unten) |

---

## Modulunterschiede

**`XFoil-lib`** ist ein zeilennaher Port des Fortran-Originals von Drela/Youngren (`XFoil-lib/xfoil.h:33-40`). Der Code ist bewusst nicht im flow5-Stil gehalten und sollte nicht als Vorbild dienen:
- Klammern zu 37 % im K&R-Stil (`XFoil-lib/xfoil.cpp:339` `for (int l=0; l<nn; l++){`).
- `for (` überwiegt mit 65 %.
- Member ohne `m_` (88 %) und mit Fortran-Namen (`blData` mit `xz, uz, tz, …`, `XFoil-lib/xfoil.h:50-55`).
- C-Arrays fester Größe statt Container (3,2 je kLOC, keine `std::vector`).
- Viele Trenn-Kommentare (`// ----`), 18 je kLOC auskommentierter Code.
- **Regel:** In XFoil-lib nur minimal und im lokalen Stil der umgebenden Zeilen ändern.

**`flow5-app`** zeigt den Qt-GUI-Stil:
- `QString` (17,5 je kLOC), `QVector` (3,7 je kLOC), `tr()` 2526×.
- Ownership über Qt-Parents (`new` 25,7 je kLOC, aber `delete` nur 1,4 je kLOC).
- `connect()` zu **97 %** mit `SIGNAL()`/`SLOT()`-Makros (`flow5-app/modules/xplane/analysis/planeanalysisdlg.cpp:97`).
- Slots heißen `onXxx()` (1504×, `flow5-app/modules/xplane/controls/stab3dctrls.h:74`).
- Widget-Zeiger tragen ein Typkürzel nach `m_p`: `m_ppb` = QPushButton, `m_pch` = QCheckBox, `m_prb` = QRadioButton (`flow5-app/modules/xplane/analysis/planeanalysisdlg.h:98-103`).
- OpenGL-Klassen beginnen mit `gl3d`.

**`flow5-io-lib`** liegt zwischen Kern und App:
- Qt6Core mit `QString` in der API (`flow5-io-lib/api/flow5-io.h:74`) neben `std::string` (`:91`).
- Am konsequentesten bei den `p`-Parametern (99 %).
- Am häufigsten `a=b` ohne Leerzeichen (19 %).

**`flow5-lib`** ist der Maßstab für Kern-Code: STL, `std::format`, Doxygen-Member-Kommentare, kein Qt. Das Verzeichnis `flow5-lib/objects3d/xml/` wird nicht gebaut (fehlt in `.pro`/`.pri`/`CMakeLists.txt`). Es ist eine ältere Kopie der Reader aus `flow5-io-lib` und für alle `QString`-Treffer in `flow5-lib` verantwortlich.

---

## Einordnung von neuem Code

| Bereich | Stil | Begründung |
|---|---|---|
| **Kern-Änderungen** in `flow5-lib`, `flow5-io-lib` (z. B. PR #14) | **Upstream-Stil strikt**, alle verbindlichen Regeln oben. Lokaler Stil der Datei vor Modulstil (bei Abweichungen wie `const T &` den Stil der umgebenden Zeilen übernehmen) | Upstream-PR-Fähigkeit, minimale Diffs. Die mit PR #14 gemergten Dateien `stabtimeresponse.h/.cpp` erreichen im Dry-Run 80,7 % bzw. 96,4 % strukturell |
| **`XFoil-lib`** | lokaler Stil der umgebenden Zeilen | Fortran-Port, siehe oben |
| **`flow5-app`** | Upstream-Stil plus Qt-Konventionen von oben (`onXxx`, `m_ppb…`, `SIGNAL/SLOT` wie in der Datei) | wie Kern |
| **`API_examples/`** | Upstream-Stil | sind Teil des Upstream-Repos |
| **Bindings** `python/src/bindings/` | **Upstream-Formatierung mit eigenen Ergänzungen** (entschieden: Variante B, siehe unten) | liegen nur im Fork, gehen nicht upstream |

### Bindings: Entscheidung Variante B

**Entschieden von Stefan (2026-12-30):** Die Bindings in `python/src/bindings/` übernehmen die Upstream-Formatierung, dürfen aber an der Python-Grenze eigene C++-Mittel nutzen.

**Gilt wie im Kern:**
- Formatierung nach [`.clang-format`](../.clang-format): Allman, 4 Leerzeichen, eingerückter Namespace-Inhalt, `if(`/`for(`, `T *p`/`T &r`
- Datei-Aufbau: GPL-Kopf, `#pragma once`
- C++-Namen nach den Benennungsregeln oben: `m_`-Member, `p`-Zeiger, Getter ohne `get`
- Python-seitige Namen (`nb::def("rerun_polar", …)`, Keyword-Argumente) bleiben `snake_case`, weil sie zur Python-API gehören.

**Zusätzlich erlaubt (abweichend vom Kern):**
- `constexpr`-Konstanten statt `#define`
- `std::unique_ptr`/RAII für Objekte, deren Lebensdauer über die Sprachgrenze reicht
- Exceptions (`throw std::runtime_error` u. ä.) an der Python-Grenze, die nanobind in Python-Exceptions übersetzt. Aufrufe in den Kern behalten dessen Fehlerkonvention (`bool` + `logmsg`); die Bindings übersetzen sie in Exceptions.
- anonyme Namespaces für dateilokale Hilfsfunktionen
- `snake_case` für rein Python-seitige Hilfsstrukturen

**Begründung:** Die Bindings gehen nicht upstream, deshalb zählt dort vor allem, dass sie neben dem Kern-Code lesbar sind. Fehlerbehandlung und Ownership an der Python-Grenze ergeben sich aus nanobind, nicht aus Geschmack.

**Bestand:** Mit Issue #53 sind alle Bindings (12 Dateien, 3090 Zeilen) einmalig umgestellt worden. Sie entsprechen der `.clang-format` vollständig: `clang-format` schlägt für keine Zeile mehr etwas vor. Deshalb gelten die Regeln für jede Binding-Zeile. Gemischte Dateien gibt es nicht mehr.
- Formatierung: `clang-format -i` auf `python/src/bindings/` ist erlaubt, weil die Dateien nur im Fork liegen. Dazu kommen der GPL-Kopf wie in `fuse.cpp` und zwei Leerzeilen zwischen Funktionsdefinitionen in `.cpp`, auch nach `} // namespace` vor der nächsten Definition. Inline-Methoden innerhalb einer Klasse trennt eine Leerzeile, wie im Upstream: Dort stehen zwischen aufeinanderfolgenden Inline-Methoden in Headern von flow5-lib und flow5-app 62-mal eine, 12-mal zwei und 24-mal keine Leerzeile (z. B. `flow5-lib/api/cartesianframe.h:43-97`). Eigenständige Kommentarzeilen stehen auf der Einrückung des Codes, den sie beschreiben.
- Benennung: Freie Funktionen und lokale Variablen sind camelCase (`ensureIdle`, `setTEFlap`). Zeiger auf Objekte und `unique_ptr` tragen `p` (`pPlane`), `bool`-Parameter tragen `b` (`bThickSurfaces`). Numerische Puffer (`double *xy`) bleiben ohne `p`, wie im Upstream. Globale Variablen beginnen mit `g_` (`g_analysisRunning`). Die Handle-Member tragen `m_` (`m_Name`, `m_bThickSurfaces`).
- Python-seitige Hilfsstrukturen sind Records, deren Felder einzeln mit `def_rw`/`def_ro` an Python gebunden sind (`PolarInput`, `WingInput`, `FuseInput`, `StabilityResult` …). Ihre Felder bleiben `snake_case` und ohne `m_`, denn sie spiegeln die Python-Felder 1:1.
- `XxxHandle::get()` löst den Handle zum Kern-Objekt auf, so wie `std::unique_ptr::get()`. Es ist kein Getter im Sinne von „Getter ohne `get`“.

---

## Werkzeuge

### Messung wiederholen

```bash
python3 tools/cpp-style/measure_cpp_style.py [modul ...]                 # Stilmerkmale (nur Lesen)
tools/headless/run.sh tools/cpp-style/clang_format_fit.sh [modul ...]    # Passgenauigkeit .clang-format (Dry-Run)
```

### `.clang-format` – nur für neue/geänderte Zeilen

Die [`.clang-format`](../.clang-format) im Repo-Root bildet die messbaren Regeln nach: Allman, 4 Leerzeichen, eingerückte Zugriffsspezifizierer und Namespaces, `if(`, `T *p`/`T &r`, kein Zeilenlimit, keine Include-Sortierung.

> **Bestehende Upstream-Dateien NIE mit `clang-format -i` umformatieren.** Das würde jede Zeile mit engen Operatoren ändern und Upstream-Merges unmöglich machen.

```bash
git clang-format --diff <basis-branch>         # mit lokal installiertem clang-format
tools/cpp-style/check_new_lines.sh [basis] [pfad ...]   # ohne lokale Installation (git auf dem Host, clang-format-diff im Container)
```

Beide Befehle prüfen nur die Zeilen, die gegenüber der Basis neu oder geändert sind. `check_new_lines.sh` endet mit Exit 1, wenn es Vorschläge gibt. Es ändert keine Quelldateien und schreibt nur eine Patchdatei unter `build-headless/` (`cpp-style-new-lines.patch`). `clang-format` ist im Headless-Image enthalten (`tools/headless/Dockerfile`, Pakete `clang-tools-extra`, `git-clang-format`). `git clang-format` funktioniert im Container nicht, wenn das Repo ein Git-Worktree ist, weil die `.git`-Datei dann auf einen Pfad außerhalb des Mounts zeigt. Deshalb gibt es `check_new_lines.sh`.

**Passgenauigkeit** (clang-format 21.1.8, Dry-Run über alle 941 Dateien; Details in [cpp-style-metrics.md](cpp-style-metrics.md)):

| Modul | unverändert | strukturell unverändert¹ |
|---|---|---|
| flow5-lib | 78,8 % | 97,4 % |
| flow5-io-lib | 80,9 % | 97,6 % |
| XFoil-lib | 69,4 % | 95,8 % |
| flow5-app | 86,2 % | 99,0 % |
| **gesamt** | **83,0 %** | **98,3 %** |

¹ ohne Leerraum innerhalb der Zeile, also nur Einrückung, Zeilenumbrüche und Klammern.

Was `clang-format` grundsätzlich **nicht** nachbilden kann. Diese Unterschiede machen den größten Teil der übrigen 17 % aus und sind bei neuen Zeilen hinzunehmen:
- **enge binäre Operatoren** (`a+b`) und **enge Default-Argumente** (`bool b=true`). `clang-format` setzt immer Leerzeichen.
- **`{return m_x;}`**. `clang-format` formatiert einzeilige Rümpfe als `{ return m_x; }`.
- **Spaltenausrichtung** von Zuweisungsblöcken. Die Optionen `AlignConsecutiveAssignments`/`Declarations` verschlechtern die Passung (81,9 % bzw. 81,3 % statt 82,7 %), weil Upstream nur punktuell ausrichtet.

Bei der Angleichung der eigenen Kern- und Beispielzeilen (Issue #53) sind weitere Stellen aufgefallen, an denen `clang-format` vom Upstream-Stil abweicht:
- **Template-Argumente** `std::vector<PlaneOpp*>`: Upstream schreibt sie in flow5-lib/io-lib ohne Leerzeichen (152 : 18), `clang-format` setzt `<PlaneOpp *>`. Die Regel `T *p` gilt nur für Deklarationen mit Namen.
- **Umbrüche vor einem Operator** (`… && bB` in der nächsten Zeile): `clang-format` zieht solche Zeilen trotz `ColumnLimit: 0` zu einer langen Zeile zusammen.
- **Member von `struct`s ohne Zugriffsspezifizierer**: Upstream rückt sie eine Stufe ein (`flow5-lib/api/boid.h`), `clang-format` wegen `IndentAccessModifiers` zwei.
- **`<< std::endl << std::endl`**: `clang-format` bricht die Kette um.

Wer in einer Upstream-Datei oder in Kern- und Beispielcode im Upstream-Stil arbeitet, darf die Vorschläge von `clang-format` an diesen Stellen ignorieren und dem Stil der umgebenden Zeilen folgen. Die Prüfung lässt sich mit `tools/cpp-style/check_new_lines.sh <basis> <pfad …>` auf die eigenen Dateien beschränken. Basis für die Fork-Zeilen ist der zuletzt übernommene Upstream-Stand: Der Diff gegen eine ältere Basis enthält auch Upstream-Änderungen. `API_examples/FlyingWingFlaps/legacytimeresponse.h` bleibt als eingefrorene Kopie des früheren GUI-Codes unverändert.

Getestete Varianten: Gegenüber dem ersten Entwurf (82,7 %) verbessert nur `AlignAfterOpenBracket: Align` die Passung (83,0 %). `MaxEmptyLinesToKeep: 6`, `AlignOperands: Align` und `AllowShortFunctionsOnASingleLine: Inline` ändern nichts Messbares.
