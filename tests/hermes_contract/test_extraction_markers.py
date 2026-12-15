"""Our copies of Hermes' compaction markers equal Hermes' own at the pin (D-03, T-05-12)."""

import pytest

from typedb_brain.extraction import window

pytestmark = pytest.mark.hermes


def test_marker_constants_equal_hermes(hermes_src):
    from session_rules import turns as h

    assert window.COMPACTION_PREFIX == h._HANDOFF_MARKER_PREFIX
    assert window.LEGACY_SUMMARY_PREFIX == h.LEGACY_SUMMARY_PREFIX
    assert window.SUMMARY_MARKER_KEY == h.COMPRESSED_SUMMARY_METADATA_KEY
    assert window.SUMMARY_END_MARKER == h._SUMMARY_END_MARKER
    assert window.MERGED_PRIOR_CONTEXT_HEADER == h._MERGED_PRIOR_CONTEXT_HEADER
    assert window.CONTINUATION_TEXTS == (
        h.COMPRESSION_CONTINUATION_USER_CONTENT,
        h._LEGACY_COMPRESSION_CONTINUATION_USER_CONTENT,
    )
    # every shipped summary prefix opens with the marker we test for
    assert h.SUMMARY_PREFIX.startswith(window.COMPACTION_PREFIX)
    assert all(
        p.startswith(window.COMPACTION_PREFIX) for p in h._HISTORICAL_SUMMARY_PREFIXES
    )


def test_is_summary_row_agrees_with_hermes(hermes_src):
    from session_rules import turns as h

    rows = [
        {"role": "user", "content": h.SUMMARY_PREFIX + "\nbody"},
        {"role": "assistant", "content": h.LEGACY_SUMMARY_PREFIX + " body"},
        *(
            {"role": "user", "content": p + "\nbody"}
            for p in h._HISTORICAL_SUMMARY_PREFIXES
        ),
        {"role": "user", "content": h.COMPRESSION_CONTINUATION_USER_CONTENT},
        {"role": "user", "content": h._LEGACY_COMPRESSION_CONTINUATION_USER_CONTENT},
        {
            "role": "user",
            "content": h._MERGED_PRIOR_CONTEXT_HEADER
            + "\nold\n\n"
            + h._MERGED_SUMMARY_DELIMITER
            + "\n\n"
            + h.SUMMARY_PREFIX
            + "\nbody\n\n"
            + h._SUMMARY_END_MARKER
            + "\nlive",
        },
        {
            "role": "assistant",
            "content": "plain",
            h.COMPRESSED_SUMMARY_METADATA_KEY: True,
        },
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "[CONTEXT SUMMARY] not a prefix"},
        {"role": "user", "content": "Continue from the compressed conversation"},
    ]
    for row in rows:
        host = h.is_compaction_summary_message(
            row
        ) or h.is_compression_continuation_marker(row)
        assert window.is_summary_row(row) == host, row["content"][:40]
