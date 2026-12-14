"""read_manifest validates the whole manifest shape before restore creates anything (WR-03)."""

import copy
import hashlib
import json

import pytest

from typedb_brain.adapters.typedb import queries
from typedb_brain.adapters.typedb.errors import RestoreFailed
from typedb_brain.adapters.typedb.export import MANIFEST_FORMAT, read_manifest

PAYLOAD = b"x"
GOOD = {
    "format": MANIFEST_FORMAT,
    "project": "p",
    "db_name": "test_p",
    "schema_version": 1,
    "embedding": {
        "model_id": "m",
        "dim": 8,
        "doc_prefix": "",
        "query_prefix": "",
        "attribute": "embedding",
    },
    "counts": {
        **dict.fromkeys(queries.COUNTED_TYPES, 0),
        "note.embedding": 0,
        "note.external_ref": 0,
        "note.last_used_at": 0,
    },
    "files": {"data.jsonl": hashlib.sha256(PAYLOAD).hexdigest()},
}


def write(tmp_path, manifest):
    (tmp_path / "data.jsonl").write_bytes(PAYLOAD)
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    return tmp_path


def changed(**changes):
    manifest = copy.deepcopy(GOOD)
    manifest.update(changes)
    return manifest


def test_a_valid_manifest_is_accepted(tmp_path):
    assert read_manifest(write(tmp_path, GOOD)) == GOOD


@pytest.mark.parametrize(
    "manifest",
    [
        changed(counts=[1, 2]),
        changed(counts={}),
        changed(counts={**GOOD["counts"], "mystery": 1}),
        changed(counts={**GOOD["counts"], "concept": -1}),
        changed(counts={**GOOD["counts"], "concept": True}),
        changed(counts={**GOOD["counts"], "concept": "3"}),
        changed(embedding=[]),
        changed(embedding={**GOOD["embedding"], "dim": "8"}),
        changed(embedding={**GOOD["embedding"], "attribute": "embedding_v2"}),
        changed(embedding={"model_id": "m"}),
        changed(schema_version="1"),
        changed(schema_version=True),
        changed(project=3),
        changed(db_name=None),
        changed(files={"data.jsonl": 5}),
        [],
    ],
)
def test_a_malformed_manifest_is_refused(tmp_path, manifest):
    with pytest.raises(RestoreFailed, match="not a valid export manifest"):
        read_manifest(write(tmp_path, manifest))
