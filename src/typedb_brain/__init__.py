"""TypeDB-backed long-term memory for Hermes Agent."""


def register(ctx) -> None:
    """Hermes plugin entry point; hermes_plugin is imported here so `import typedb_brain` needs no Hermes."""
    from .hermes_plugin import TypeDBBrainProvider

    ctx.register_memory_provider(
        TypeDBBrainProvider()
    )  # a new instance per call (D-13)
