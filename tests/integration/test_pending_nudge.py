"""The first-prefetch nudge reads pending_count once per session: it must stay far inside the 1.5 s recall deadline (D-20, 05-05 shortcut)."""

import datetime as dtm
import time

import pytest
from conftest import TEST_EMBEDDING, TEST_NAMING

from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.backend import Backend
from typedb_brain.core.extraction_model import CommitPlan, PlannedNote
from typedb_brain.core.identifiers import NoteKind, Origin

pytestmark = pytest.mark.integration

T = dtm.datetime(2026, 12, 15, 9, 0, tzinfo=dtm.UTC)
STEERING, FACTS = 60, 140
DEADLINE_S = 1.5


def test_pending_count_over_a_few_hundred_notes_is_well_inside_the_recall_deadline(
    driver, project_slug, secret_filter
):
    vector = tuple([1.0] + [0.0] * (TEST_EMBEDDING.dim - 1))
    notes = tuple(
        PlannedNote(
            f"n_{i:012x}",
            NoteKind.USER_PREFERENCE if i < STEERING else NoteKind.PROJECT_FACT,
            secret_filter.clean(f"content of note {i}"),
            T,
            Origin.EXTRACTION,
            vector,
        )
        for i in range(STEERING + FACTS)
    )
    project = open_project(driver, TEST_NAMING, project_slug, embedding=TEST_EMBEDDING)
    backend = Backend(driver, project)
    assert backend.commit(CommitPlan(Origin.EXTRACTION, T, notes=notes))
    started = time.monotonic()
    count = backend.pending_count()
    seconds = time.monotonic() - started
    assert count == STEERING
    assert seconds < DEADLINE_S / 3, f"pending_count took {seconds:.3f}s"
