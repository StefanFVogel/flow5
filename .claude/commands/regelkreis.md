# Regelkreis — von der Beobachtung zum Beleg

Generischer Fehlerbehebungs- und Überwachungs-Zyklus: Beobachtungen einsammeln,
messen statt raten, Befunde in Tasks schneiden, Fixes durchlaufen lassen, am
Ende gegen den Ausgangszustand vergleichen.

**Übernommen aus dem Probelauf in `ai-information-gathering`.** Bewährt er sich,
wandert der generische Kern in `dev-standards`; flow5 behält nur den
Abschnitt „Projekt-Klebstoff" unten plus seine eigenen Umgebungs-Stolpersteine.

Wiederaufnehmbar: läuft über Stunden, überdauert eine Sitzung. Bei jedem
Aufruf orientiert er sich neu (Phase 0) und steigt dort ein, wo der Lauf
steht. **Ein Lauf gleichzeitig.**

## Aufruf

```
/regelkreis
```

Kein Argument. Phase 0 entscheidet, wo es weitergeht.

---

## Phase 0 — Orientierung (immer zuerst)

1. **`logs/regelkreis.md`** — Beobachtungen, Triage, Ausgangsbefund. Fehlt die
   Datei: neuer Lauf, weiter mit Phase 1.
2. **Kandev** — `list_related_tasks_kandev` auf dem Parent-Task für den
   kompletten Unterbaum (Subtasks, auch verschachtelte Geschwister-Tasks, die
   Kandev wegen der Verschachtelungsgrenze als Sibling statt Child anlegt).
3. **Git** — pro betroffenem Worktree `git log --oneline -5 && git status --short`.
4. **GitHub** (wenn ein Task PRs trägt) — `gh pr view`/`gh pr checks` für den
   aktuellen Stand; ein PR-Feld im Kandev-Task ist kein Ersatz für den echten
   Merge-Status.

> **Die Zustandsdatei ist keine Wahrheitsquelle für Messbares.** Task-Zustände,
> PR-Zustände und Testergebnisse werden **immer** frisch abgefragt, nie aus der
> Datei gelesen — mehrere Agenten/Subtasks arbeiten parallel, ein Status kann
> sich zwischen zwei Abfragen ändern.

Ergebnis: ein Dreizeiler „hier stehen wir" an Stefan, dann Sprung in die
passende Phase.

---

## Budget-Schleuse

*In diesem Projekt noch kein automatisiertes Ampel-Tool.* Bis es eins gibt:
vor jedem Start mehrerer paralleler Subtasks grob abschätzen, ob das in
Relation zum Umfang der Aufgabe steht, und im Zweifel Stefan fragen statt
breit zu starten. Wird das Projekt größer, lohnt ein `budget_check`-Äquivalent
wie in `dev-standards` vorgesehen.

### Frischer Koordinator statt Endlos-Session

Die Koordinator-Session (dieser Chat) wird abgelöst, bevor ihr Verlauf
unkontrolliert wächst — grober Richtwert ~300k Token oder ein Tageswechsel.
**Warum:** Re-read-from-cache dominiert die Kosten einer lange laufenden
Session, nicht neue Arbeit; jeder kurze Status-Check bezahlt den ganzen
bisherigen Verlauf. Warten im Hintergrund (`ScheduleWakeup`, Monitor für
Events) statt Nachfragen im Vordergrund hält das klein. Große Ausgaben
(Logs, Agentenberichte) nicht in den Verlauf holen, sondern in eine Datei
schreiben und nur die nötigen Zeilen lesen.

---

## Phase 1 — Beobachtungen einsammeln

Frag Stefan, was ihm aufgefallen ist — **als Prosa, nicht als Auswahlliste.**
Unschärfe ist kein Rückfragegrund, Phase 2 schärft durch Messung. Jede
Beobachtung wörtlich in die Zustandsdatei, keine Paraphrase.

Keine Beobachtungen? Dann ist der Lauf eine reine Status-/Regressionsprüfung
über die laufenden Subtasks — auch das ist ein gültiger Lauf.

---

## Phase 2 — Befund

Die wichtigste Phase — sie erzeugt die Tickets/Tasks, ein schlechter Befund
vergiftet alles danach. **Hier darf Zeit vergehen.**

*Dieses Projekt hat keine separate Deploy-Umgebung* (Desktop-App + Bibliothek,
kein K8s/Staging) — Messung läuft direkt gegen Repo-Zustand, den Headless-Build
im Container und die Beispiele/Tests (siehe Projekt-Klebstoff).

1. **Miss auch, was nicht gemeldet wurde** — eine Beobachtung ist ein Muster,
   geh damit systematisch durch verwandte Stellen.
2. **Messen schlägt Fragen.** Jede Frage für Phase 3 ist zuerst ein Kandidat
   fürs Messen.
3. **Dispatch als nativer Subagent**, nicht als Kandev-Subtask, wenn es nur um
   Befund geht (kein eigener Worktree nötig, keine Portkollisionen).
4. **Subagenten-Aussagen stichprobenhaft nachprüfen** — Kernbefund kann
   stimmen, Nebenbegründung falsch.

### Triage in drei Körbe

| Korb | Bedeutung | Folge |
|---|---|---|
| **Fehler** | soll laut Spec/Doku funktionieren, tut es nicht | Task, Fix |
| **Nie gebaut** | bewusst vertagtes Item | Task als Feature, kein Fix in diesem Lauf |
| **Test kaputt** | Code ist in Ordnung, die Prüfung misst das Falsche | Task, Fix |

---

## Phase 3 — Fragerunde und Freigabe (die Schleuse)

**Hier wird gewartet, nicht abgewogen.**

### Die harte Regel

Es geht erst weiter, wenn jede offene Frage tatsächlich geklärt ist:

1. **Stefan hat sie beantwortet**, oder
2. **eine Messung hat sie beantwortet** — am Code, am laufenden System, an den
   Tasks.

„Klingt plausibel", „im Zweifel die konservative Variante", „ich nehme X an
und schreibe die Annahme in den Task" sind **keine** Klärung — das sind
Annahmen mit besserer Tarnung.

**Ist Stefan nicht erreichbar, wartet der Lauf vollständig.** Nicht „ich fange
schon mal mit dem Unstrittigen an" — eine Antwort kann den Zuschnitt aller
Befunde verschieben, nicht nur den einen, zu dem gefragt wurde.

Rückfragen als **Prosa**, nicht als Auswahlliste — eine `ask_user_question`-
artige Abfrage, die niemand zeitnah sieht, blockiert den Lauf stundenlang.

### Mit der Freigabe

gilt: Tasks anlegen, Subtasks starten, committen, pushen, mergen — ohne
weitere Nachfrage, bezogen auf den vorgelegten Schnitt. Taucht danach eine
neue Entscheidung auf, hält der betroffene Subtask an und meldet, statt zu
raten.

---

## Phase 4 — Tasks anlegen

Pro Befund ein Kandev-Task:

- Messwerte aus Phase 2 hinein — der Subtask soll ohne Rückwärtsrecherche
  starten können.
- **Ziel-Repository benennen**, wenn mehrere beteiligt sind (hier:
  `StefanFVogel/flow5`, ggf. `StefanFVogel/dev-standards`) — ein Task ohne
  das schickt den Subtask ins falsche Repo.
- Parent aus dem bestehenden Baum bestimmen; kein passender Parent → eigener
  Task, nicht künstlich einhängen.
- Nach dem Anlegen stichprobenhaft nachlesen, ob Beschreibung und Relation
  ankamen.

---

## Phase 5 — Subtasks starten

Ein Kandev-Subtask pro Task, `workspace_mode: "new_workspace"` wenn er
isoliert laufen kann.

**Nur verketten, was verkettet werden muss.** Teilen sich Subtasks eine
Ressource (gleicher Port, gleiche Datei mit hohem Blast-Radius), seriell;
sonst parallel.

### `blocked_by` trägt nur bei natürlichem Abschluss

Ein Nachfolger startet, wenn der Vorgänger seinen Turn **selbst** beendet —
nicht, wenn die Abhängigkeit nur verschwindet (Task gelöscht, Mensch greift
ein). Hält ein Vorgänger offen (wartet auf Antwort, zweite Session hält ihn),
bleibt der Nachfolger für immer auf `CREATED` mit `sessions: []`. Abhilfe:
Task ohne `blocked_by` neu anlegen, nicht manuell verschieben (das startet den
Agenten nicht).

**Konsequenz für die Überwachung:** nicht nur auf Stillstand prüfen, sondern
auch, ob ein gerade entblockter Task überhaupt eine Session bekommen hat
(`list_task_sessions_kandev`, nicht nur `state`).

### Vor dem Verschieben nach Done

Ein Task im Schritt REVIEW ist nicht automatisch fertig. Vorher verifizieren:

- **Direkte Commits** (kein PR, selbes Repo): `git log`/`git status` im
  passenden Worktree — Commit da, Worktree sauber.
- **PR-basiert** (in flow5 der Normalfall): gemergter PR
  in den `change_requests`/`prs`-Feldern reicht als Beleg; ergänzend lokal
  prüfen, wenn der Worktree erreichbar ist.
- **Tasks mit explizitem menschlichen Freigabeschritt** (z. B. eine manuelle
  Abnahme durch Stefan selbst) werden **nie automatisch verschoben**, auch
  wenn Commits vorhanden sind. Diese Tasks einzeln in der Zustandsdatei
  benennen und bei jedem Lauf nur berichten.

Danach: Merge-Schleuse (unten) vor jedem echten Merge, TDD als Pflicht,
Aufräumen (Branch löschen, Hilfsdateien entfernen) als **eigener Schritt
nach** der Bestätigung — nie im selben Befehlsblock wie der Schritt, dessen
Erfolg es voraussetzt.

---

## Phase 6 — Schlussprüfung

Ausgangsbefund gegen jetzt, mit Zahlen **und** Namen der zuvor roten Tests/Checks.
Rote Tests, die schon vorher rot waren und nicht zum Lauf gehören, werden als
solche benannt, nicht stillschweigend übergangen.

**Task-Audit über alle Tasks des Laufs**, nicht nur die zuletzt angefassten:
passt der Zustand zum tatsächlichen Merge-/Commit-Stand? Ist die Beschreibung
noch da?

---

## Phase 7 — Stefan entscheidet

Lege vor: was behoben ist (mit Beleg), was offen blieb, was neu auffiel. Kein
Rundenzähler. Neue Runde → zurück zu Phase 1.

---

## Die Merge-Schleuse

Gemergt wird erst, wenn **jeder** Check `pass`/`skipping` meldet — nie bei
bloßer Abwesenheit von `pending` (ein `fail` ist auch nicht mehr pending).
Eine leere Check-Liste (`n == 0`) ist ein Abbruchgrund, keine stille
Zustimmung.

```bash
gh pr checks <nr> >/tmp/pr-<nr>-checks.tsv; rc=$?
awk -F'\t' -v rc=$rc 'NF>1 {
    n++
    if ($2 != "pass" && $2 != "skipping") { bad++; printf "NICHT GRÜN: %s = %s\n", $1, $2 }
  }
  END {
    if (n == 0)         { print  "ABBRUCH: kein Check gemeldet"; exit 1 }
    if (bad || rc != 0) { printf "ABBRUCH: %d von %d Checks nicht grün (gh exit %d)\n", bad, n, rc; exit 1 }
    printf "SCHLEUSE OFFEN: %d Checks, alle grün (gh exit %d)\n", n, rc
  }' /tmp/pr-<nr>-checks.tsv \
  && gh pr merge <nr> --squash
```

---

## Projekt-Klebstoff (flow5)

- **Ticket-System:** GitHub Issues in `StefanFVogel/flow5` (einziger Tracker,
  siehe `CLAUDE.md`). Jeder Kandev-Task gehört zu genau einem Issue; Befunde
  ohne Issue bekommen zuerst eins.
- **Parent-Task:** „Dev-Standards als Submodule einbinden“
  (`db8b11e5-393d-42e3-90d5-e896378925a1`), Epic #1.
- **Branch-Kette:** Subtask-PRs gehen gegen `feature/dev-standards-als-su-fda`
  (PR #11 → `main`), nicht direkt gegen `main`. Nachfolger mergen die
  Vorgänger-Branches selbst in ihren Branch.
- **Deploy-Verifikation:** entfällt. „Angekommen" heißt: gemergt + Headless-Build
  und Beispiele grün.
- **Stack / Messung** (alles im Docker-Container, ohne Display):
  - `tools/headless/run.sh tools/headless/build.sh` — Libs + Beispiele bauen
  - `tools/headless/run.sh tools/headless/run_examples.sh` — alle API-Beispiele, Exit 0 erwartet
  - `tools/headless/run.sh tools/headless/python_test.sh` — Python-Bindings (ab #4)
  - Ampel-Gate: `.venv/bin/python standards/scripts/maintain_tools.py --mode commit`
    (prüft nur .py/.js/.ts/.jsx/.tsx/.html/.sql — bei reinen C++/CMake/Shell-PRs heißt GRÜN „nichts prüfbar“, kein Qualitätsbeleg; C++-Profil offen)
- **Upstream:** `techwinder/flow5` muss mergebar bleiben — Kern-Änderungen
  minimal, kein Umformatieren bestehender Dateien. XML wird nicht erweitert (#1).
- **Keine CI-Checks auf GitHub** (Stand 2026-12-29): `gh pr checks` liefert
  `n == 0` → die Merge-Schleuse bricht ab. Bis es CI gibt, gilt als Beleg der
  lokale Container-Lauf (Build + Beispiele + Python-Tests), im PR dokumentiert;
  gemergt wird nur mit Stefans Freigabe.

### Umgebungs-Stolpersteine

| Beobachtung | Umgang |
|---|---|
| **GitHub-Credential ist pro Kandev-Task auf `flow5` gescoped.** Das private Submodule `standards/` (`dev-standards`) lässt sich in Subtask-Worktrees nicht von GitHub klonen („does not match any credential lease scope"). | Lokal klonen, `.gitmodules` nicht ändern: `git config submodule.standards.url /home/stefan/conexio/dev-standards && git -c protocol.file.allow=always submodule update --init standards` (ohne `protocol.file.allow` bricht Git mit „transport 'file' not allowed“ ab), danach `--setup`. Jedem neu startenden Subtask mitgeben. |
| **`ask_user_question_kandev` in einem Subtask blockiert ihn**, bis Stefan in der Kandev-UI antwortet. Antworten per `message_task_kandev` (auch mit `reply_to_question_id` oder `interrupt`) kommen nicht durch, solange die Frage offen ist. | Stefan die Fragen wörtlich weitergeben **und** ausdrücklich sagen, dass er sie in der UI des Tasks beantworten muss. Neuen Subtasks im Prompt sagen: Rückfragen als Prosa-Nachricht, nicht per `ask_user_question_kandev`. |
| **Der Parent kann Abhängigkeiten seiner Kinder weder entfernen noch Sessions auf ihnen starten** (`remove_task_dependency_kandev` nur für den eigenen Task, `spawn_session_kandev` scheitert ohne agent_profile). | Umschneiden = Task archivieren und mit neuem `blocked_by` neu anlegen (eigene `external_id`). |
| **`blocked_by` löst erst aus, wenn der Vorgänger seinen Turn selbst beendet.** #5 hängt an #3, #4 und #8; jeder davon kann in REVIEW mit offener Frage hängen. | Bei jedem Lauf prüfen, ob ein Vorgänger nur auf eine Frage wartet, und ob ein entblockter Task eine Session hat (`list_task_sessions_kandev`). |
| **REVIEW zählt für `blocked_by` nicht als Erfolg.** Vorgänger mit fertigem PR stehen auf REVIEW, bis der PR gemergt und der Task nach Done verschoben ist — in flow5 also erst nach Stefans Merge. Ein Nachfolger mit `blocked_by` startet daher nie von selbst (beobachtet: #5 blieb bei #3/#4/#8 = REVIEW ohne Session). | Ketten nicht über `blocked_by` bauen. Nachfolger erst anlegen, wenn die Vorgänger einen PR haben, ohne `blocked_by`, mit den Vorgänger-Branches im Prompt. |
| **Subtask bleibt nach Context-Compaction stehen.** Session zeigt `RUNNING`, aber nach dem Compaction-Eintrag kommt keine Aktivität mehr (2× beobachtet: #3 14:29, #4 16:58). | Letzten `tool_call` per `get_task_conversation_kandev` prüfen; ist er eine Compaction und > 30 min alt → `message_task_kandev` mit `delivery_mode: "interrupt"` und dem offenen Auftrag. |
| **safety_guard-Hook** (nach `--setup`) blockiert Bash-Befehle mit Pfaden außerhalb des Projekt-Roots, auch in Heredocs. | Write/Edit-Tools, Skript-Dateien oder relative Pfade; Wrapper `tools/headless/run.sh`. |
| **Upstream-Beispiel-CMake ist hart auf ein festes Install-Prefix verdrahtet.** | Pfade per `CXXFLAGS`/`LDFLAGS` (siehe `tools/headless/build.sh`), nicht die Upstream-CMakeLists ändern. |

---

## Zustandsdatei `logs/regelkreis.md`

Gitignored. Enthält **nur**, was sich nicht messen lässt:

```markdown
# Regelkreis-Lauf <Datum>

## Beobachtungen
- (wörtlich, mit Datum)

## Ausgangsbefund
- Je Beobachtung: <gemessenes Symptom>
- Tests: <grün>/<rot> · rote Tests: <Namen>

## Triage
| Befund | Korb | Repo | Begründung | Task-ID |

## Tasks mit manuellem Freigabeschritt (nie automatisch verschieben)
- <Task-ID> — <was fehlt noch, wer muss freigeben>

## Entscheidungen von Stefan
- (was gefragt wurde, was geantwortet wurde)
```
