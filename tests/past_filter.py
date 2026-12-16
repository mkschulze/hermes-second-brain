"""Seeding helper for incident tests: lets raw text and credential-shaped ids reach the database.

For seeding only, never in production code: the repository's three guards (ensure_clean, parse_id,
parse_external_ref) are replaced by identity functions, so a test can store what the filter would
have masked and then prove that audit-secrets and purge find it.
"""

from typedb_brain.adapters.typedb import repository


def past_the_filter(monkeypatch) -> None:
    for name in ("ensure_clean", "parse_id", "parse_external_ref"):
        monkeypatch.setattr(repository, name, lambda value: value)
