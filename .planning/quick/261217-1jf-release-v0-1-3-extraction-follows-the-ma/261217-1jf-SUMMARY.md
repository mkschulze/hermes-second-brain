---
quick_id: 261217-1jf
status: complete
commit: b8605f2
tag: v0.1.3
---

# Release v0.1.3 — summary

`register_auxiliary_task("typedb_brain_extraction", ...)` no longer passes `defaults={"model": "claude-sonnet-5-5"}`; `EXTRACTION_MODEL` is gone. Hermes routes a task with an empty model to the main model on the main route, so Codex (ChatGPT account) users no longer get `BadRequestError` on every extraction. README data-flow paragraph explains the default and how to override it (Codex refuses `claude-*`); contract test asserts no model default.

Gates at b8605f2: ruff clean, 1089 unit, 331 contract passed, install rehearsal OK. Tag v0.1.3 on b8605f2; README install SHA updated in 83e3e0d. Pushed main and v0.1.3 to origin.
