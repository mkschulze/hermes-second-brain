"""Cross-project canary with a control (ISOL-03, D-20, research Pattern 7).

A marker note goes into a throwaway project A. The marker text, a paraphrase and every eval query run
against project B; any id or content from A that B recalls is a leak. A control on A must return the
marker, otherwise "0 leaks" would prove nothing and the canary raises CanaryVacuous. Only test_ databases
are created or deleted, and the prefix is asserted before the delete.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.adapters.typedb.lifecycle import create_project_db
from typedb_brain.adapters.typedb.recall_read import RecallReader
from typedb_brain.adapters.typedb.repository import Repository
from typedb_brain.core.identifiers import NoteKind, Origin
from typedb_brain.core.project import EmbeddingConfig, NamePolicy
from typedb_brain.core.recall import RecallConfig, RecallEngine, RecallRequest
from typedb_brain.core.secrets import CleanText, SecretFilter

TEST_PREFIX = "test_"
MARKER_TAG = "CANARY-"
TOPIC = "The nightly archive rotation keeps seven snapshots of the artifact store."
PARAPHRASE = (
    "How many snapshots does the artifact store archive rotation retain each night?"
)


class CanaryVacuous(Exception):
    """The control did not recall the marker from project A, so a 0 leak count would mean nothing."""


@dataclass(frozen=True)
class CanaryResult:
    leaks: int
    queries: int
    control_ok: bool
    marker_id: str


def run_canary(
    driver,
    embedder,
    b_engine,
    queries,
    *,
    embedding: EmbeddingConfig,
    config: RecallConfig,
    naming: NamePolicy,
    secret_filter: SecretFilter,
    now: datetime,
) -> CanaryResult:
    """Count project A notes that `b_engine` recalls; `queries` are (CleanText, CleanText | None) pairs."""
    if naming.prefix != TEST_PREFIX:
        raise ValueError("the canary only creates test_ databases")
    suffix = uuid.uuid4().hex
    marker_id = "canary-" + suffix[:8]
    marker_text = secret_filter.clean(f"{MARKER_TAG}{uuid.uuid4()} {TOPIC}")
    if not marker_text or MARKER_TAG not in marker_text:
        raise ValueError("the secret filter altered the canary marker")
    slug = "canary" + suffix[8:20]
    name = naming.db_name(slug)
    try:
        create_project_db(driver, naming, slug, embedding)
        project = open_project(driver, naming, slug, embedding=embedding)
        (vector,) = embedder.embed_documents([marker_text])
        Repository(driver, project).add_note(
            marker_id,
            NoteKind.PROJECT_FACT,
            marker_text,
            valid_from=now,
            origin=Origin.IMPORT,
            embedding=vector,
        )
        a_engine = RecallEngine(RecallReader(driver, project), embedder, config)

        def recall(engine, text: CleanText, context: CleanText | None = None):
            return engine.recall(RecallRequest(query=text, context=context, now=now))

        if marker_id not in {n.note_id for n in recall(a_engine, marker_text).notes}:
            raise CanaryVacuous(
                f"control query on project A did not return {marker_id}; the canary proves nothing"
            )
        probes = [
            (marker_text, None),
            (secret_filter.clean(PARAPHRASE), None),
            *queries,
        ]
        leaks = 0
        for text, context in probes:
            notes = recall(b_engine, text, context).notes
            leaks += sum(
                n.note_id == marker_id or MARKER_TAG in n.content for n in notes
            )
        return CanaryResult(leaks, len(probes), True, marker_id)
    finally:
        assert name.startswith(TEST_PREFIX)
        if driver.databases.contains(name):
            driver.databases.get(name).delete()
