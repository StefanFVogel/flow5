# CLAUDE.md

@standards/rules/coding-general.md
@standards/rules/skill-graphify.md

## Projekt: flow5

C++/Qt-Projekt (`flow5.pro`, Module `flow5-app`, `flow5-lib`, `flow5-io-lib`, `XFoil-lib`, `API_examples`).

### Schnittstellen-Strategie (Epic #1)

- **Python ist die primäre Automatisierungs-Schnittstelle** (Bindings auf `flow5-lib`/`flow5-io-lib`, darauf CLI und MCP-Server).
- **XML-Schnittstelle: beibehalten, nicht erweitern.** Vorhandene Reader/Writer weiter nutzen; keine neuen XML-Elemente, keine Verlagerung der XML-Skript-Ausführung aus `flow5-app`. Neue Fähigkeiten nur über die Python-API.
- Kern-Änderungen klein halten (Upstream `techwinder/flow5` bleibt mergebar). Headless-Build: `tools/headless/`, Analyse: `docs/headless-core.md`.

### C++-Stil

- Neuer C++-Code folgt dem gemessenen Upstream-Stil: `docs/cpp-style.md` (Kern strikt; Bindings `python/src/bindings/`: Upstream-Formatierung, zusätzlich `constexpr`, `unique_ptr`, Exceptions an der Python-Grenze – Variante B).
- `.clang-format` **nur für neue/geänderte Zeilen** (`git clang-format` bzw. `tools/cpp-style/check_new_lines.sh`); bestehende Upstream-Dateien nie umformatieren.

### Dev-Standards

- Eingebunden als Git-Submodule unter `standards/` (`StefanFVogel/dev-standards`, Branch `main`).
- Setup / Re-Sync: `python3 -m venv .venv && .venv/bin/python standards/scripts/maintain_tools.py --setup`
- Standards aktualisieren: `git submodule update --remote standards`, danach Setup erneut ausführen.

### Tasks & Bugs: nur GitHub Issues

- Einziger Ort für Tasks und Bugs ist der GitHub Issue Tracker dieses Repos: https://github.com/StefanFVogel/flow5/issues
- Keine anderen Tracker (Jira, Mantis, Vikunja, TODO-Dateien o. Ä.) verwenden.
- Konfiguration für `/ticket`: `.claude/tracker.yaml` (`tracker: github`).
- Branches: `feature/<issue-nr>-<kurzbeschreibung>`, Commits: `feat(#<issue-nr>): ...`, PRs mit `Closes #<issue-nr>`.
