"""Structure rules of the package, checked on the source tree."""

import ast
import functools
import re
from pathlib import Path

import pytest

from typedb_brain.core.identifiers import (
    Decision,
    EvidenceRole,
    ExtractionState,
    LinkKind,
    NoteKind,
    Origin,
)
from typedb_brain.core.project import SCHEMA_EMBEDDING_ATTRIBUTES

_PKG = Path(__file__).resolve().parents[2] / "src" / "typedb_brain"
_LIFECYCLE = Path("adapters/typedb/lifecycle.py")


def _sources():
    for path in sorted(_PKG.rglob("*.py")):
        yield path.relative_to(_PKG), path.read_text()


def test_only_lifecycle_creates_databases():
    offenders = [
        f"{rel}:{n}"
        for rel, text in _sources()
        if rel != _LIFECYCLE
        for n, line in enumerate(text.splitlines(), 1)
        if "databases.create" in line or "import_from_file" in line
    ]
    assert offenders == []
    assert "databases.create" in (_PKG / _LIFECYCLE).read_text()  # not vacuous


def test_only_adapter_and_infra_import_the_driver():
    offenders = []
    for rel, text in _sources():
        if rel.parts[0] in ("infra",) or rel.parts[:2] == ("adapters", "typedb"):
            continue
        for node in ast.walk(ast.parse(text)):
            names = []
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            offenders += [
                f"{rel}:{node.lineno}"
                for n in names
                if n == "typedb" or n.startswith("typedb.")
            ]
    assert offenders == []


# --- write-path rules (Plan 02-04) ---

_QUERIES = Path("adapters/typedb/queries.py")
_SCHEMA = _PKG / "adapters/typedb/schema/0001_initial.tql"
_KEYWORD = re.compile(r"\b(match|insert|put|update|delete|define|redefine|fetch)\b")
_TYPEQL_SHAPE = re.compile(r"\$[A-Za-z_]|\bisa\b")
_MUTATION = re.compile(r"\b(update|delete)\b\s+(\$|has\b|links\b)")
_ALLOWED_MUTATIONS = {
    "TOUCH_LAST_USED",
    "SET_SCHEMA_VERSION",
    "SET_BATCH_STATE",
    "RETRACT_CONTENT",
    "DROP_EMBEDDING",
    "DELETE_NOTE_RELATIONS",
    "DELETE_NOTE",
    "REDACT_TRANSCRIPT",
    "REDACT_CONCEPT_NAME",
    "REDACT_DECIDED_BY",
    "REDACT_RETRACTED_BY",
    "REDACT_RETRACTION_REASON",
}
_PURGE_MUTATIONS = {
    "DELETE_NOTE_RELATIONS",
    "DELETE_NOTE",
    "REDACT_TRANSCRIPT",
    "REDACT_CONCEPT_NAME",
    "REDACT_DECIDED_BY",
    "REDACT_RETRACTED_BY",
    "REDACT_RETRACTION_REASON",
}
_INCIDENT = Path("adapters/typedb/incident.py")
_NETWORK_MODULES = {"urllib", "http", "socket", "ssl", "httpx", "requests", "aiohttp"}
_BROAD = {"Exception", "BaseException", "TypeDBDriverException"}
_SAFE_USES = {"error_code", "type", "isinstance"}
_FREE_TEXT_PARAMS = {"content", "transcript", "concept_name", "name", "reason"}


def _literals(tree):
    """(node, text) for each string literal outside docstrings; an f-string counts as one literal."""
    docstrings, inside_fstring = set(), set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if (
            isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef)
            and body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
        ):
            docstrings.add(id(body[0].value))
        if isinstance(node, ast.JoinedStr):
            inside_fstring.update(
                id(p) for p in ast.walk(node) if isinstance(p, ast.Constant)
            )
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            yield (
                node,
                "".join(
                    v.value
                    for v in node.values
                    if isinstance(v, ast.Constant) and isinstance(v.value, str)
                ),
            )
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings
            and id(node) not in inside_fstring
        ):
            yield node, node.value


@functools.cache
def _parsed():
    return tuple((rel, ast.parse(text)) for rel, text in _sources())


def _trees():
    return iter(_parsed())  # one parse per file, so node ids stay comparable


def test_typeql_text_lives_only_in_queries_py():
    offenders = [
        f"{rel}:{node.lineno}"
        for rel, tree in _trees()
        if rel != _QUERIES
        for node, text in _literals(tree)
        if _KEYWORD.search(text) and _TYPEQL_SHAPE.search(text)
    ]
    assert offenders == []
    queries = dict(_trees())[_QUERIES]
    assert any(  # not vacuous: the detector recognises the real queries
        _KEYWORD.search(t) and _TYPEQL_SHAPE.search(t) for _, t in _literals(queries)
    )


def test_only_allowed_queries_mutate():
    allowed = set()
    for rel, tree in _trees():
        if rel == _QUERIES:
            allowed = {
                id(n.value)
                for n in tree.body
                if isinstance(n, ast.Assign)
                and len(n.targets) == 1
                and isinstance(n.targets[0], ast.Name)
                and n.targets[0].id in _ALLOWED_MUTATIONS
            }
    assert len(allowed) == len(_ALLOWED_MUTATIONS)
    seen = 0
    offenders = []
    for rel, tree in _trees():
        for node, text in _literals(tree):
            if _MUTATION.search(text):
                seen += 1
                if rel != _QUERIES or id(node) not in allowed:
                    offenders.append(f"{rel}:{node.lineno}")
    assert offenders == []
    assert seen == len(_ALLOWED_MUTATIONS)


def test_only_the_incident_module_runs_purge_mutations():
    used = {}
    for rel, tree in _trees():
        for node in ast.walk(tree):
            name = node.id if isinstance(node, ast.Name) else None
            if isinstance(node, ast.Attribute):
                name = node.attr
            if name in _PURGE_MUTATIONS and rel != _QUERIES:
                used.setdefault(rel, set()).add(name)
    assert set(used) == {_INCIDENT}
    assert used[_INCIDENT] == _PURGE_MUTATIONS


def test_only_lifecycle_deletes_databases():
    offenders = [
        f"{rel}:{n}"
        for rel, text in _sources()
        if rel != _LIFECYCLE
        for n, line in enumerate(text.splitlines(), 1)
        if "databases.get(" in line and ".delete()" in line
    ]
    assert offenders == []
    lifecycle = (_PKG / _LIFECYCLE).read_text().splitlines()
    deletes = [ln for ln in lifecycle if "databases.get(" in ln and ".delete()" in ln]
    assert len(deletes) >= 2  # create's cleanup and drop_project_db, not vacuous


def test_the_dropped_embedding_attribute_is_the_one_the_schema_defines():
    queries_text = (_PKG / _QUERIES).read_text()
    assert SCHEMA_EMBEDDING_ATTRIBUTES == {"embedding"}
    assert "delete has $e of $n" in queries_text and "has embedding $e" in queries_text


@pytest.mark.parametrize(
    "text",
    [
        "match $n isa note; delete $n;",
        "match $n isa note; delete has $a of $n;",
        "match $r isa mention; delete links (note: $x) of $r;",
        "match $n isa note; update $n has last_used_at == $t;",
        "match $n isa note;\n  delete\n    $n;",
    ],
)
def test_mutation_pattern_catches_every_delete_and_update_form(text):
    assert _MUTATION.search(text)


@pytest.mark.parametrize(
    "text", ["match $n isa note, has deleted_at $d;", "an update is pending"]
)
def test_mutation_pattern_ignores_look_alikes(text):
    assert not _MUTATION.search(text)


def _handler_uses(handler):
    parents = {
        id(child): parent
        for parent in ast.walk(handler)
        for child in ast.iter_child_nodes(parent)
    }
    for node in ast.walk(handler):
        if isinstance(node, ast.Name) and node.id == handler.name:
            parent = parents.get(id(node))
            ok = (
                isinstance(parent, ast.Call)
                and isinstance(parent.func, ast.Name)
                and parent.func.id in _SAFE_USES
                and parent.args
                and parent.args[0] is node
            )
            yield node, ok


def _is_broad(handler):
    t = handler.type
    if t is None:
        return True
    names = t.elts if isinstance(t, ast.Tuple) else [t]
    return any(
        (isinstance(n, ast.Name) and n.id in _BROAD)
        or (isinstance(n, ast.Attribute) and n.attr in _BROAD)
        for n in names
    )


def test_driver_errors_are_never_formatted_or_logged_with_tracebacks():
    offenders, checked = [], 0
    for rel, tree in _trees():
        if len(rel.parts) > 1 and rel.parts[0] not in ("adapters", "core", "cli"):
            continue  # package-root modules (backend.py, hermes_plugin.py, __init__.py) are scanned too
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if any(k.arg == "exc_info" for k in node.keywords):
                    offenders.append(f"{rel}:{node.lineno} exc_info")
                if (
                    isinstance(node.func, ast.Attribute)
                    and node.func.attr == "exception"
                ):
                    offenders.append(f"{rel}:{node.lineno} .exception(")
            if isinstance(node, ast.ExceptHandler) and node.name and _is_broad(node):
                for use, ok in _handler_uses(node):
                    checked += 1
                    if not ok:
                        offenders.append(f"{rel}:{use.lineno} bound exception used")
    assert offenders == []
    assert checked >= 2  # not vacuous: repository.py and lifecycle.py use error_code(e)


def test_package_imports_no_network_module():
    offenders = []
    for rel, tree in _trees():
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            else:
                continue
            offenders += [
                f"{rel}:{node.lineno}"
                for n in names
                if n.split(".")[0] in _NETWORK_MODULES
            ]
    assert offenders == []


def test_schema_enums_match_the_allow_lists():
    schema = _SCHEMA.read_text()

    def values(attribute):
        m = re.search(
            rf"attribute {attribute},\s+value string @values\(([^)]*)\)", schema
        )
        return set(re.findall(r'"([^"]+)"', m[1]))

    assert values("origin") == {o.value for o in Origin}
    assert values("decision") == {d.value for d in Decision}
    extraction = (_PKG / "adapters/typedb/schema/0003_extraction.tql").read_text()

    def extraction_values(attribute):
        m = re.search(
            rf"attribute {attribute},\s+value string @values\(([^)]*)\)", extraction
        )
        return set(re.findall(r'"([^"]+)"', m[1]))

    assert extraction_values("evidence_role") == {e.value for e in EvidenceRole}
    assert extraction_values("extraction_state") == {e.value for e in ExtractionState}
    assert set(re.findall(r"entity (\w+)\s+sub note;", schema)) == {
        k.value for k in NoteKind
    }
    assert set(re.findall(r"relation (\w+)\s+sub note_link", schema)) == {
        k.value for k in LinkKind
    } | {"supersession"}


def test_extraction_migration_is_additive():
    text = (_PKG / "adapters/typedb/schema/0003_extraction.tql").read_text()
    code = "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )
    assert "__EMBEDDING_DIM__" not in code
    assert not re.search(r"\b(undefine|redefine)\b", code)
    declared = re.findall(
        r"^\s*(?:attribute|entity|relation)\s+(\w+)", code, re.MULTILINE
    )
    assert declared == [
        "batch_key",
        "extraction_state",
        "extraction_attempts",
        "message_key",
        "evidence_role",
        "extraction_batch",
        "batch_session",
    ]


def test_policy_migration_defines_only_functions():
    text = (_PKG / "adapters/typedb/schema/0002_recall_policy.tql").read_text()
    assert "fun is_approved" in text and "fun is_recallable" in text
    assert "__EMBEDDING_DIM__" not in text
    declared = re.findall(r"^\s*(attribute|entity|relation)\b", text, re.MULTILINE)
    assert declared == []


def test_repository_cleans_every_free_text_parameter():
    tree = ast.parse((_PKG / "adapters/typedb/repository.py").read_text())
    [cls] = [
        n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Repository"
    ]
    covered = set()
    for method in (n for n in cls.body if isinstance(n, ast.FunctionDef)):
        params = {
            a.arg for a in method.args.args + method.args.kwonlyargs
        } & _FREE_TEXT_PARAMS
        cleaned = {
            arg.id
            for call in ast.walk(method)
            if isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == "ensure_clean"
            for arg in call.args
            if isinstance(arg, ast.Name)
        }
        assert params <= cleaned, f"{method.name}: {sorted(params - cleaned)}"
        covered |= params
    assert covered == _FREE_TEXT_PARAMS  # not vacuous
