"""TypeDB-backed long-term memory for Hermes Agent."""


def register(ctx) -> None:
    """Hermes plugin entry point; hermes_plugin is imported here so `import typedb_brain` needs no Hermes."""
    from contextlib import suppress

    from .hermes_plugin import (
        EXTRACTION_DESCRIPTION,
        EXTRACTION_MODEL,
        EXTRACTION_TASK,
        EXTRACTION_TITLE,
        TypeDBBrainProvider,
    )

    # a host without auxiliary tasks keeps memory working; extraction reports itself unavailable later
    with suppress(Exception):
        ctx.register_auxiliary_task(
            EXTRACTION_TASK,
            display_name=EXTRACTION_TITLE,
            description=EXTRACTION_DESCRIPTION,
            defaults={"model": EXTRACTION_MODEL},
        )
    ctx.register_memory_provider(
        TypeDBBrainProvider()
    )  # a new instance per call (D-13)
