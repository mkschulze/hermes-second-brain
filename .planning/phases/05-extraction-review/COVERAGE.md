# API Coverage — Hermes plugin host API at 750c82d (PluginLlm, plugin context, plugin storage, MemoryProvider write side)

> Full coverage by default. Opt-outs are explicit, reasoned decisions.

| capability | decision | reason |
|---|---|---|
| PluginLlm.complete_structured | INTEGRATE | |
| PluginLlm task routing (task=typedb_brain_extraction) | INTEGRATE | |
| PluginLlm json_schema output | INTEGRATE | |
| PluginLlm.complete (free-text) | OPT-OUT | extraction and reconcile need structured JSON; complete_structured covers both calls |
| PluginLlm.acomplete / acomplete_structured | OPT-OUT | the extraction worker is a synchronous background thread; no event loop in the provider |
| PluginLlm provider/model/agent_id/profile overrides | OPT-OUT | routing goes through the plugin's own auxiliary task, which the user repoints; overrides are operator-gated (D-01) |
| PluginLlm image inputs | OPT-OUT | conversation memory is text only |
| PluginLlm json_mode without a schema | OPT-OUT | a JSON schema is always sent; json_mode would be weaker |
| PluginContext.register_auxiliary_task | INTEGRATE | |
| PluginContext.register_tool | OPT-OUT | memory tools are served through MemoryProvider.get_tool_schemas/handle_tool_call, which the manager routes |
| PluginContext.register_hook | OPT-OUT | the MemoryProvider hooks cover every trigger this phase needs |
| PluginContext.register_skill | OPT-OUT | not needed: no skill ships with the memory provider |
| PluginContext.register_cli_command | OPT-OUT | the brain CLI is its own console script; the memory collector ignores CLI registration |
| PluginContext.register_redaction_patterns | OPT-OUT | not needed yet: own SecretFilter plus redact_for_egress already filter every egress |
| plugins.plugin_storage.plugin_data_dir | INTEGRATE | |
| plugins.plugin_storage.plugin_db | OPT-OUT | the spool is JSONL files and recorded progress lives in TypeDB (D-02, D-09) |
| MemoryProvider.on_pre_compress | INTEGRATE | |
| MemoryProvider.on_session_end | INTEGRATE | |
| MemoryProvider.on_memory_write | INTEGRATE | |
| MemoryProvider.sync_turn messages= (periodic windows) | INTEGRATE | |
| MemoryProvider.get_tool_schemas / handle_tool_call | INTEGRATE | |
| MemoryProvider.on_turn_start | INTEGRATE | |
| MemoryProvider.on_delegation | OPT-OUT | subagent results are not a memory source in v1; subagent sessions are suppressed by the host |
| MemoryProvider.system_prompt_block | OPT-OUT | Phase 4 decision: inert recall block only, no system prompt reinforcement |
| MemoryProvider config schema and config-field hooks | OPT-OUT | get_config_schema, save_config, read/write_config_fields: config comes from memory.project, memory.extraction and the profile .env |
| MemoryProvider.backup_paths | OPT-OUT | not needed yet: knowledge lives in TypeDB (brain export); the spool is a rebuildable cache |
| MemoryProvider.on_profile_created / on_profile_renamed | OPT-OUT | per-profile state resolves through plugin_data_dir on every call; nothing to migrate |
| MemoryProvider.identity_signature | OPT-OUT | not needed: one provider instance per load, no cross-profile identity to report |
| pre_compress checkpoint API version 2 | OPT-OUT | fail-closed archiving is not needed; on_pre_compress spools and returns (STACK research) |
