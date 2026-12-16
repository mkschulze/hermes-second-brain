# Phase 4 — items for code review / verification

- F-A (04-08): the first recall after TypeDB stops can stall one full recall deadline (~1.5 s; an open driver connection waits its 2.0 s request timeout) before the breaker opens. Fits the amended bounded-stall wording of criterion 4; conflicts with "a stopped TypeDB adds ~no latency". Review: whether to drop the recall timeout below the deadline or open the breaker on the first connection error.
- F-B (04-08): after an outage the writer resumes storing queued episodes only after ~30 s (recall recovers in ~1.5 s). Suspected cause: the Backend shared by recall and writer threads — an abandoned recall's `_drop_backend` closes the driver while the writer is mid-call. Not verified. Episodes are not lost while the process runs, but `shutdown()` joins the writer for only 2 s, so turns taken during or just after an outage may be unstored at shutdown.
- Install rehearsal (04-06) installed base 99152cc; re-run `scripts/hermes-install-rehearsal` on the merged HEAD before verification.
  status: acknowledged
