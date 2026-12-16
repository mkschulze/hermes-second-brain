---
quick_id: 261216-x2h
slug: cut-release-v0-1-1
status: complete
commit: a284c8f
tag: v0.1.1
---

# Cut release v0.1.1 — summary

Version bumped 0.1.0 -> 0.1.1 (pyproject.toml, plugin.yaml, uv.lock, README install line, test_readme) in a284c8f. Gates at that commit: ruff clean, 1089 unit passed, 331 contract (`-m hermes`) passed, `scripts/hermes-install-rehearsal` OK (install by SHA, pinned update refused, `--force --ref` moves the pin, loads on Hermes v1.0.2 and v1.0.3). After the user's confirmation, annotated tag `v0.1.1` was created on a284c8fcbd7737616e98aa44e1a93741f7cb0a21. v0.1.0 unchanged; no remote, nothing pushed.

Release content beyond v0.1.0: WR-01 (spool splits on \n only), WR-02 (purge root flags replace defaults, warning), WR-03/05/06 (fail-closed latch on a changed or lost memory.project), WR-04 (heldout log records a dirty tree).

Skipped: auto code review (diff is a version string bump only).
