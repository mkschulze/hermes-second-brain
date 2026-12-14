# Deferred items (Phase 3)

## 03-01: test_safe_wire leak check trips on worktree directory names

- `tests/integration/test_safe_wire.py::test_driver_errors_leak_nothing[CNT9|GVN7]` fail when the checkout path contains `nt-a` (for example `.claude/worktrees/agent-a...`): `tests/secret_corpus.py::leaked` counts any 4-gram of the test key `sk-ant-...` found in the rendered traceback, and the traceback prints the absolute file path.
- Pre-existing, unrelated to schema or policy work; not run in the main checkout, expected to pass there.
- Fix idea (not done, out of scope): make `leaked` ignore path segments, or render the traceback with relative paths.
