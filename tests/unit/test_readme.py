"""The README keeps the release install line, the data-flow statement, the licenses and the incident commands."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text()
REHEARSAL = (ROOT / "scripts" / "hermes-install-rehearsal").read_text()


def test_readme_names_the_release_data_flow_licenses_and_commands():
    for needle in (
        "https://github.com/mkschulze/hermes-second-brain#src/typedb_brain",
        "5ced6e17d585a139c6fab4a738417a189894ca8b",  # commit of tag v0.1.4
        "--enable --yes-deps",
        "auxiliary.typedb_brain_extraction",
        "Codex with a ChatGPT account refuses",
        "not to Anthropic directly",
        "memory.extraction",
        "Gemma Terms of Use",
        "google/embeddinggemma-300m",
        "Apache License 2.0",
        "brain audit-secrets",
        "brain purge",
        "brain spool",
        "--retry",
        "docs/runbooks/purge.md",
        "brain migrate",
        "hermes plugins update",
        "--force --ref",
    ):
        assert needle in README, needle


def test_readme_and_rehearsal_share_the_install_command():
    assert "github.com/<owner>" not in README
    for part in (
        "plugins install",
        "#src/typedb_brain",
        "--ref",
        "--enable --yes-deps",
    ):
        assert part in README, part
        assert part in REHEARSAL, part


def test_data_flow_section_precedes_licenses_and_holds_the_off_switch():
    flow = README.index("## What leaves your machine")
    licenses = README.index("## License")
    assert flow < licenses
    assert flow < README.index("memory.extraction") < licenses
