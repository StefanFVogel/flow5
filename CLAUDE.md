# CLAUDE.md

@standards/rules/coding-general.md
@standards/rules/skill-graphify.md

## Projekt: flow5

C++/Qt-Projekt (`flow5.pro`, Module `flow5-app`, `flow5-lib`, `flow5-io-lib`, `XFoil-lib`, `API_examples`).

### Dev-Standards

- Eingebunden als Git-Submodule unter `standards/` (`StefanFVogel/dev-standards`, Branch `main`).
- Setup / Re-Sync: `python3 -m venv .venv && .venv/bin/python standards/scripts/maintain_tools.py --setup`
- Standards aktualisieren: `git submodule update --remote standards`, danach Setup erneut ausführen.

### Tasks & Bugs: nur GitHub Issues

- Einziger Ort für Tasks und Bugs ist der GitHub Issue Tracker dieses Repos: https://github.com/StefanFVogel/flow5/issues
- Keine anderen Tracker (Jira, Mantis, Vikunja, TODO-Dateien o. Ä.) verwenden.
- Konfiguration für `/ticket`: `.claude/tracker.yaml` (`tracker: github`).
- Branches: `feature/<issue-nr>-<kurzbeschreibung>`, Commits: `feat(#<issue-nr>): ...`, PRs mit `Closes #<issue-nr>`.
