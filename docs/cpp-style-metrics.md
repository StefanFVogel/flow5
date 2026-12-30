# C++-Stil: Messbericht (generiert)

Erzeugt am 2026-12-30 auf Upstream-Stand v7.60 plus Kern-Änderungen aus PR #14 (`stabtimeresponse`) mit

```bash
python3 tools/cpp-style/measure_cpp_style.py              # Stilmerkmale
tools/headless/run.sh tools/cpp-style/clang_format_fit.sh # Passgenauigkeit .clang-format
```

Nicht von Hand bearbeiten, sondern neu erzeugen. Auswertung und Regeln: [cpp-style.md](cpp-style.md).

- **Prozent** = Anteil unter den konkurrierenden Alternativen derselben Tabelle.
- **/kLOC** = Vorkommen je 1000 Zeilen (bei unabhängigen Merkmalen).
- Heuristik per Regex auf kommentar- und stringfreiem Text, kein C++-Parser: als Anteile lesen, nicht als exakte Zählung.
- `flow5-lib` enthält das nicht gebaute Verzeichnis `objects3d/xml/` (21 Dateien, 4272 Zeilen, Altkopie der Reader aus `flow5-io-lib`); daher stammen alle `QString`-Treffer in `flow5-lib`.

## Passgenauigkeit `.clang-format` (Dry-Run über alle Dateien)

| Modul | Dateien | Zeilen | geänderte Zeilen | unverändert | strukturell unverändert |
|---|---|---|---|---|---|
| flow5-lib | 279 | 96133 | 20377 | 78.8 % | 97.4 % |
| flow5-io-lib | 53 | 17650 | 3365 | 80.9 % | 97.6 % |
| XFoil-lib | 4 | 14181 | 4342 | 69.4 % | 95.8 % |
| flow5-app | 605 | 197888 | 27371 | 86.2 % | 99.0 % |
| **gesamt** | | 325852 | 55455 | **83.0 %** | **98.3 %** |

## Stilmerkmale je Modul

| Modul | Dateien | Header | Zeilen |
|---|---|---|---|
| flow5-lib | 279 | 140 | 96134 |
| flow5-io-lib | 53 | 27 | 17650 |
| XFoil-lib | 4 | 3 | 14181 |
| flow5-app | 605 | 306 | 197889 |

| Einrückung | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| Leerzeichen, Vielfaches von 4 | 62062 (96 %) | 12858 (99 %) | 10610 (95 %) | 126989 (99 %) |
| Leerzeichen, sonst | 2483 (4 %) | 124 (1 %) | 545 (5 %) | 1463 (1 %) |
| Tab | 59 (0 %) | 0 (0 %) | 0 (0 %) | 22 (0 %) |

| Leerraum | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| Trailing Whitespace | 525 (5.5/kLOC) | 89 (5.0/kLOC) | 4 (0.3/kLOC) | 1107 (5.6/kLOC) |
| Zeile mit Tab | 101 (1.1/kLOC) | 1 (0.1/kLOC) | 0 (0.0/kLOC) | 59 (0.3/kLOC) |

| Zeilenlänge | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| > 100 Zeichen | 3275 (34.1/kLOC) | 442 (25.0/kLOC) | 86 (6.1/kLOC) | 4124 (20.8/kLOC) |
| > 120 Zeichen | 1277 (13.3/kLOC) | 149 (8.4/kLOC) | 19 (1.3/kLOC) | 1454 (7.3/kLOC) |
| > 150 Zeichen | 279 (2.9/kLOC) | 26 (1.5/kLOC) | 3 (0.2/kLOC) | 187 (0.9/kLOC) |
| > 200 Zeichen | 33 (0.3/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 3 (0.0/kLOC) |

| Lizenzkopf | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| GPL-Kopf (erste 30 Zeilen) | 279 (100 %) | 53 (100 %) | 3 (75 %) | 605 (100 %) |
| kein GPL-Kopf | 0 (0 %) | 0 (0 %) | 1 (25 %) | 0 (0 %) |

| Dateinamen | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| nur Kleinbuchstaben | 279 (100 %) | 53 (100 %) | 4 (100 %) | 605 (100 %) |

| Kommentare | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| /** ... */ (Doxygen-Block) | 1115 (11.6/kLOC) | 74 (4.2/kLOC) | 93 (6.6/kLOC) | 904 (4.6/kLOC) |
| /**< bzw. ///< (Member-Doku) | 746 (7.8/kLOC) | 0 (0.0/kLOC) | 11 (0.8/kLOC) | 254 (1.3/kLOC) |
| /// (Dreifach-Slash) | 3 (0.0/kLOC) | 0 (0.0/kLOC) | 5 (0.4/kLOC) | 0 (0.0/kLOC) |
| @brief | 72 (0.7/kLOC) | 0 (0.0/kLOC) | 4 (0.3/kLOC) | 7 (0.0/kLOC) |
| \brief | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) |
| // ganze Kommentarzeile | 3153 (32.8/kLOC) | 595 (33.7/kLOC) | 1745 (123.1/kLOC) | 2973 (15.0/kLOC) |
| auskommentierter Code (// ...;) | 572 (6.0/kLOC) | 80 (4.5/kLOC) | 256 (18.1/kLOC) | 934 (4.7/kLOC) |

| Einzeiler-Rumpf | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| {return m_x;} (eng) | 1492 (100 %) | 11 (85 %) | 8 (100 %) | 845 (100 %) |
| { return m_x; } (mit Leerzeichen) | 2 (0 %) | 2 (15 %) | 0 (0 %) | 3 (0 %) |

| if-Klammer | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| if( | 4471 (88 %) | 940 (75 %) | 422 (95 %) | 8079 (91 %) |
| if ( | 610 (12 %) | 315 (25 %) | 23 (5 %) | 800 (9 %) |

| for-Klammer | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| for( | 1672 (77 %) | 312 (56 %) | 108 (35 %) | 1698 (80 %) |
| for ( | 502 (23 %) | 241 (44 %) | 199 (65 %) | 421 (20 %) |

| while/switch-Klammer | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| while(/switch( | 164 (76 %) | 95 (89 %) | 5 (83 %) | 293 (62 %) |
| while (/switch ( | 51 (24 %) | 12 (11 %) | 1 (17 %) | 178 (38 %) |

| Klammerstil (Block-Öffnung) | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| '{' allein auf Zeile (Allman) | 8193 (99 %) | 1679 (100 %) | 476 (63 %) | 15958 (100 %) |
| '... {' am Zeilenende (K&R) | 48 (1 %) | 4 (0 %) | 281 (37 %) | 21 (0 %) |

| else-Stil | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| 'else' auf eigener Zeile | 1635 (100 %) | 740 (100 %) | 145 (100 %) | 2651 (100 %) |
| '} else' (cuddled) | 0 (0 %) | 0 (0 %) | 0 (0 %) | 0 (0 %) |

| Zugriffsspezifizierer | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| eingerückt (4) public/private/protected: | 237 (99 %) | 47 (100 %) | 6 (100 %) | 1102 (99 %) |
| Spalte 0 public/private/protected: | 2 (1 %) | 0 (0 %) | 0 (0 %) | 8 (1 %) |

| const-Stellung (Referenzen) | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| T const & | 2345 (83 %) | 137 (80 %) | 2 (67 %) | 1685 (71 %) |
| const T & | 480 (17 %) | 35 (20 %) | 1 (33 %) | 685 (29 %) |

| const-Stellung (Zeiger) | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| T const * | 721 (79 %) | 51 (78 %) | 2 (50 %) | 886 (85 %) |
| const T * | 187 (21 %) | 14 (22 %) | 2 (50 %) | 156 (15 %) |

| Zeiger-Bindung | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| T *p (am Namen) | 1574 (88 %) | 290 (94 %) | 47 (92 %) | 8266 (94 %) |
| T* p (am Typ) | 117 (7 %) | 18 (6 %) | 4 (8 %) | 230 (3 %) |
| T * p (beidseitig) | 92 (5 %) | 2 (1 %) | 0 (0 %) | 259 (3 %) |

| Referenz-Bindung | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| T &r (am Namen) | 4229 (95 %) | 556 (97 %) | 184 (100 %) | 3396 (95 %) |
| T& r (am Typ) | 63 (1 %) | 4 (1 %) | 0 (0 %) | 60 (2 %) |
| T & r (beidseitig) | 146 (3 %) | 13 (2 %) | 0 (0 %) | 133 (4 %) |

| Zuweisung (Anweisung) | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| a=b (ohne Leerzeichen) | 414 (6 %) | 100 (19 %) | 2 (0 %) | 302 (3 %) |
| a = b (mit Leerzeichen) | 6262 (94 %) | 434 (81 %) | 3035 (100 %) | 8926 (97 %) |

| Binäre Operatoren (+ - / == != <= >= && ||) | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| a+b (eng) | 10461 (68 %) | 884 (81 %) | 2167 (58 %) | 13860 (80 %) |
| a + b (mit Leerzeichen) | 4828 (32 %) | 213 (19 %) | 1556 (42 %) | 3492 (20 %) |

| Komma | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| f(a,b) (eng) | 1427 (7 %) | 284 (9 %) | 1862 (41 %) | 3646 (11 %) |
| f(a, b) (mit Leerzeichen) | 18080 (93 %) | 2893 (91 %) | 2679 (59 %) | 29954 (89 %) |

| Default-Argument | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| bool b=true (ohne Leerzeichen) | 1802 (99 %) | 487 (100 %) | 81 (95 %) | 2176 (95 %) |
| bool b = true (mit Leerzeichen) | 11 (1 %) | 0 (0 %) | 4 (5 %) | 118 (5 %) |

| Include-Klammern | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| #include <...> | 1472 (100 %) | 333 (100 %) | 5 (83 %) | 5562 (95 %) |
| #include "..." | 6 (0 %) | 0 (0 %) | 1 (17 %) | 285 (5 %) |

| Header-Schutz | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| #pragma once | 137 (99 %) | 26 (96 %) | 2 (67 %) | 299 (100 %) |
| #ifndef ..._H | 1 (1 %) | 1 (4 %) | 1 (33 %) | 0 (0 %) |

| Null-Zeiger | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| nullptr | 325 (100 %) | 53 (100 %) | – | 1066 (100 %) |
| NULL | 0 (0 %) | 0 (0 %) | – | 1 (0 %) |

| Cast-Stil | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| static_cast/dynamic_cast/... | 66 (7 %) | 39 (10 %) | 0 (0 %) | 505 (20 %) |
| Funktions-Cast int(x)/double(x) | 940 (93 %) | 356 (90 %) | 33 (100 %) | 1998 (80 %) |
| C-Cast (int)x/(double)x | 3 (0 %) | 0 (0 %) | 0 (0 %) | 1 (0 %) |

| connect()-Stil | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| SIGNAL()/SLOT()-Makros | – | – | – | 1932 (97 %) |
| Zeiger auf Member (&Class::sig) | – | – | – | 70 (3 %) |

| Ownership | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| new T | 118 (1.2/kLOC) | 69 (3.9/kLOC) | 0 (0.0/kLOC) | 5094 (25.7/kLOC) |
| delete | 98 (1.0/kLOC) | 43 (2.4/kLOC) | 0 (0.0/kLOC) | 269 (1.4/kLOC) |
| std::unique_ptr | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) |
| std::shared_ptr | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) |
| QScopedPointer/QSharedPointer | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) |
| QPointer | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 7 (0.0/kLOC) |

| Fehlerbehandlung | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| throw | 1 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) |
| try | 61 (0.6/kLOC) | 3 (0.2/kLOC) | 0 (0.0/kLOC) | 11 (0.1/kLOC) |
| catch | 126 (1.3/kLOC) | 5 (0.3/kLOC) | 0 (0.0/kLOC) | 16 (0.1/kLOC) |
| assert( | 104 (1.1/kLOC) | 8 (0.5/kLOC) | 0 (0.0/kLOC) | 4 (0.0/kLOC) |
| Q_ASSERT | 1 (0.0/kLOC) | 1 (0.1/kLOC) | 0 (0.0/kLOC) | 129 (0.7/kLOC) |
| return false; | 520 (5.4/kLOC) | 164 (9.3/kLOC) | 29 (2.0/kLOC) | 144 (0.7/kLOC) |
| std::optional | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) |

| Container / Strings | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| std::vector | 1576 (16.4/kLOC) | 60 (3.4/kLOC) | 0 (0.0/kLOC) | 473 (2.4/kLOC) |
| std::array | 5 (0.1/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 4 (0.0/kLOC) |
| std::map/unordered_map | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) |
| std::string | 1334 (13.9/kLOC) | 71 (4.0/kLOC) | 35 (2.5/kLOC) | 251 (1.3/kLOC) |
| QVector | 14 (0.1/kLOC) | 7 (0.4/kLOC) | 0 (0.0/kLOC) | 741 (3.7/kLOC) |
| QList | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 70 (0.4/kLOC) |
| QMap/QHash | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 15 (0.1/kLOC) |
| QString | 433 (4.5/kLOC) | 798 (45.2/kLOC) | 0 (0.0/kLOC) | 3467 (17.5/kLOC) |
| QStringList | 33 (0.3/kLOC) | 47 (2.7/kLOC) | 0 (0.0/kLOC) | 201 (1.0/kLOC) |
| C-Array-Deklaration double x[N] | 82 (0.9/kLOC) | 3 (0.2/kLOC) | 45 (3.2/kLOC) | 40 (0.2/kLOC) |

| Konstanten / Enums | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| #define NAME wert | 59 (0.6/kLOC) | 0 (0.0/kLOC) | 19 (1.3/kLOC) | 83 (0.4/kLOC) |
| constexpr | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) |
| static const | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) |
| const double/int x = (Variable) | 26 (0.3/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 15 (0.1/kLOC) |
| enum enumXxx | 32 (0.3/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 19 (0.1/kLOC) |
| enum (anderer Name) | 2 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 4 (0.0/kLOC) |
| enum class | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) |

| C++-Features | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| auto | 24 (0.2/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 11 (0.1/kLOC) |
| override | 528 (5.5/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 1132 (5.7/kLOC) |
| virtual | 272 (2.8/kLOC) | 4 (0.2/kLOC) | 1 (0.1/kLOC) | 213 (1.1/kLOC) |
| final | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) |
| range-for for(x : v) | 17 (0.2/kLOC) | 3 (0.2/kLOC) | 0 (0.0/kLOC) | 29 (0.1/kLOC) |
| Lambda | 4 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 10 (0.1/kLOC) |
| std::format | 1028 (10.7/kLOC) | 9 (0.5/kLOC) | 0 (0.0/kLOC) | 4 (0.0/kLOC) |
| std::thread/async/future | 54 (0.6/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 6 (0.0/kLOC) |
| std::mutex | 9 (0.1/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 9 (0.0/kLOC) |
| using X = (Alias) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) |
| typedef | 1 (0.0/kLOC) | 1 (0.1/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) |
| using namespace | 1 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) |
| namespace-Block | 27 (0.3/kLOC) | 5 (0.3/kLOC) | 0 (0.0/kLOC) | 16 (0.1/kLOC) |
| template< | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) |
| = default / = delete | 21 (0.2/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 4 (0.0/kLOC) |
| noexcept | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) |
| [[nodiscard]]/[[maybe_unused]] | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) |

| Qt-Spezifika | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| Q_OBJECT | 0 (0.0/kLOC) | 1 (0.1/kLOC) | 0 (0.0/kLOC) | 243 (1.2/kLOC) |
| Slot-Deklaration void onXxx() | 0 (0.0/kLOC) | 1 (0.1/kLOC) | 0 (0.0/kLOC) | 1504 (7.6/kLOC) |
| emit | 0 (0.0/kLOC) | 3 (0.2/kLOC) | 0 (0.0/kLOC) | 399 (2.0/kLOC) |
| tr( | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 0 (0.0/kLOC) | 2526 (12.8/kLOC) |

| Zeiger-Parameter (Objekt) | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| p-Präfix | 585 (74 %) | 164 (99 %) | 0 (0 %) | 2383 (84 %) |
| ohne p-Präfix | 209 (26 %) | 2 (1 %) | 39 (100 %) | 467 (16 %) |

| Zeiger-Parameter (Zahlen-Array double*/int*) | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| ohne p-Präfix | 509 (99 %) | – | 41 (100 %) | 54 (96 %) |
| p-Präfix | 6 (1 %) | – | 0 (0 %) | 2 (4 %) |

| Include-Gruppenfolge (S=std Q=Qt X=extern P=Projekt) | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| S,P | 128 (48 %) | 0 (0 %) | 2 (100 %) | 3 (0 %) |
| P | 108 (40 %) | 32 (62 %) | 0 (0 %) | 53 (9 %) |
| S | 6 (2 %) | 0 (0 %) | 0 (0 %) | 0 (0 %) |
| X,P | 7 (3 %) | 0 (0 %) | 0 (0 %) | 3 (0 %) |
| P,S | 3 (1 %) | 0 (0 %) | 0 (0 %) | 0 (0 %) |
| X,P,X | 1 (0 %) | 0 (0 %) | 0 (0 %) | 0 (0 %) |
| S,X,P | 6 (2 %) | 1 (2 %) | 0 (0 %) | 0 (0 %) |
| S,P,S | 1 (0 %) | 0 (0 %) | 0 (0 %) | 0 (0 %) |
| stärker gemischt | 3 (1 %) | 2 (4 %) | 0 (0 %) | 3 (0 %) |
| Q,P | 3 (1 %) | 15 (29 %) | 0 (0 %) | 399 (66 %) |
| Q,S,P | 1 (0 %) | 1 (2 %) | 0 (0 %) | 0 (0 %) |
| Q | 0 (0 %) | 1 (2 %) | 0 (0 %) | 86 (14 %) |
| S,Q | 0 (0 %) | 0 (0 %) | 0 (0 %) | 2 (0 %) |
| S,Q,P | 0 (0 %) | 0 (0 %) | 0 (0 %) | 14 (2 %) |
| P,Q,P | 0 (0 %) | 0 (0 %) | 0 (0 %) | 6 (1 %) |
| Q,P,X | 0 (0 %) | 0 (0 %) | 0 (0 %) | 1 (0 %) |
| S,P,Q,P | 0 (0 %) | 0 (0 %) | 0 (0 %) | 1 (0 %) |
| Q,X,P | 0 (0 %) | 0 (0 %) | 0 (0 %) | 9 (2 %) |
| X,Q | 0 (0 %) | 0 (0 %) | 0 (0 %) | 1 (0 %) |
| X,Q,P | 0 (0 %) | 0 (0 %) | 0 (0 %) | 4 (1 %) |
| P,Q,X,P | 0 (0 %) | 0 (0 %) | 0 (0 %) | 1 (0 %) |
| Q,X | 0 (0 %) | 0 (0 %) | 0 (0 %) | 2 (0 %) |
| S,Q,X,P | 0 (0 %) | 0 (0 %) | 0 (0 %) | 2 (0 %) |
| Q,X,Q,P | 0 (0 %) | 0 (0 %) | 0 (0 %) | 1 (0 %) |
| Q,P,X,P | 0 (0 %) | 0 (0 %) | 0 (0 %) | 1 (0 %) |
| Q,P,Q | 0 (0 %) | 0 (0 %) | 0 (0 %) | 5 (1 %) |
| P,S,P | 0 (0 %) | 0 (0 %) | 0 (0 %) | 1 (0 %) |
| P,Q | 0 (0 %) | 0 (0 %) | 0 (0 %) | 2 (0 %) |

| Eigener Header in .cpp | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| nach anderen Includes | 83 (60 %) | 9 (35 %) | 1 (100 %) | 274 (92 %) |
| erstes Include | 56 (40 %) | 17 (65 %) | 0 (0 %) | 24 (8 %) |
| nicht inkludiert | 0 (0 %) | 0 (0 %) | 0 (0 %) | 1 (0 %) |

| Leerzeilen vor Funktionsdefinition (.cpp) | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| 2 | 1823 (90 %) | 190 (89 %) | 114 (76 %) | 4534 (96 %) |
| 1 | 90 (4 %) | 10 (5 %) | 9 (6 %) | 79 (2 %) |
| 0 | 10 (0 %) | 0 (0 %) | 0 (0 %) | 11 (0 %) |
| 3+ | 94 (5 %) | 14 (7 %) | 27 (18 %) | 96 (2 %) |

| Bool-Parameter | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| b-Präfix (bMeta) | 624 (94 %) | 185 (94 %) | 8 (67 %) | 744 (90 %) |
| ohne b-Präfix | 43 (6 %) | 11 (6 %) | 4 (33 %) | 81 (10 %) |

| Klassennamen | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| PascalCase | 118 (98 %) | 22 (100 %) | 1 (50 %) | 256 (84 %) |
| beginnt klein (z. B. gl3dView, fl5Color) | 3 (2 %) | 0 (0 %) | 1 (50 %) | 48 (16 %) |

| Member-Präfix | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| m_ (struct) | 111 (10 %) | 0 (0 %) | 0 (0 %) | 53 (2 %) |
| ohne m_/s_ (struct) | 72 (6 %) | 0 (0 %) | 0 (0 %) | 5 (0 %) |
| m_ | 833 (73 %) | 8 (73 %) | 3 (7 %) | 2508 (78 %) |
| s_ | 72 (6 %) | 3 (27 %) | 2 (5 %) | 638 (20 %) |
| ohne m_/s_ | 50 (4 %) | 0 (0 %) | 38 (88 %) | 20 (1 %) |

| Getter (name() const) | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| ohne get (x()) | 1377 (100 %) | 4 (100 %) | 5 (100 %) | 595 (100 %) |
| get-Präfix (getX) | 2 (0 %) | 0 (0 %) | 0 (0 %) | 2 (0 %) |

| Methodennamen | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| beginnt klein (camelCase) | 4136 (96 %) | 209 (100 %) | 149 (90 %) | 6639 (99 %) |
| beginnt groß | 183 (4 %) | 1 (0 %) | 16 (10 %) | 50 (1 %) |

| Bool-Member | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| m_bName | 158 (99 %) | 3 (100 %) | 3 (100 %) | 447 (99 %) |
| ohne b | 2 (1 %) | 0 (0 %) | 0 (0 %) | 5 (1 %) |

| Zeiger-Member | flow5-lib | flow5-io-lib | XFoil-lib | flow5-app |
|---|---|---|---|---|
| m_pName (m_pFoil) | 22 (81 %) | 8 (100 %) | – | 599 (43 %) |
| ohne p | 5 (19 %) | 0 (0 %) | – | 72 (5 %) |
| m_p + Widget-Kürzel (m_ppbOK, m_pchShow) | 0 (0 %) | 0 (0 %) | – | 728 (52 %) |
