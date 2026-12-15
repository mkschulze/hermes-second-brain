"""The fixture format is executable: the sample passes and every structural rule has a failing edit."""

import json
from pathlib import Path

import pytest

from eval import fixtures as fx
from eval.fixtures import Dataset, FixtureError, Note, Query, Retraction, Review
from typedb_brain.core.identifiers import Decision, NoteKind

SAMPLE = Path(__file__).parent.parent / "data" / "eval_sample.jsonl"
COUNTS = {
    **dict.fromkeys(fx.CATEGORIES, 1),
    "negative": 2,
}


def records() -> list[dict]:
    return [json.loads(line) for line in SAMPLE.read_text("utf-8").splitlines()]


def write(tmp_path, recs, name="f.jsonl") -> Path:
    p = tmp_path / name
    p.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), "utf-8"
    )
    return p


def find(recs, **kw) -> dict:
    return next(r for r in recs if all(r.get(k) == v for k, v in kw.items()))


def problems(path, **kw) -> list[str]:
    try:
        return fx.validate(fx.load([path]), **kw)
    except FixtureError as e:
        return [str(e)]


def test_sample_passes_with_exact_counts():
    ds = fx.load([SAMPLE])
    assert fx.validate(ds, per_category=COUNTS, offdomain=1, near=1) == []


def test_cli_prints_summary_and_exits_0(capsys):
    assert fx.main(["check", str(SAMPLE)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["per_category"] == COUNTS
    assert summary["negative"] == {"offdomain": 1, "near": 1}
    assert set(summary["jaccard"]) == {"threshold", "per_category", "flagged"}
    assert summary["problems"] == []


MUTATIONS = {
    "unknown rec": (lambda r: r[3].update(rec="bogus"), "unknown rec"),
    "unknown key": (lambda r: r[3].update(extra=1), "unknown key"),
    "duplicate note id": (
        lambda r: r.append(dict(find(r, id="s01-n1"))),
        "duplicate note id",
    ),
    "dangling link": (
        lambda r: find(r, rec="link", cluster="s01").update(target="zz-n9"),
        "does not exist",
    ),
    "gold not in dataset": (
        lambda r: find(r, id="s01-q1").update(gold=["zz-n9"]),
        "gold id is not in the dataset",
    ),
    "gold not recallable": (
        lambda r: find(r, id="s01-q1").update(gold=["s01-n5"]),
        "gold note is not recallable",
    ),
    "forbidden recallable": (
        lambda r: find(r, id="s01-q1").update(forbidden=["s01-n2"]),
        "forbidden note is recallable",
    ),
    "negative with gold": (
        lambda r: find(r, id="s01-q6").update(gold=["s01-n1"]),
        "negative query must have empty gold",
    ),
    "temporal not superseded": (
        lambda r: find(r, id="s01-q4").update(forbidden=["s01-n5"]),
        "temporal-current forbidden",
    ),
    "gated only superseded": (
        lambda r: find(r, id="s01-q5").update(forbidden=["s01-n3"]),
        "gated forbidden",
    ),
    "anaphora no context": (
        lambda r: find(r, id="s01-q3").update(context=None),
        "anaphora needs",
    ),
    "cross-lingual same lang": (
        lambda r: find(r, id="s02-q1").update(lang="en"),
        "cross-lingual query has",
    ),
    "multihop unlinked": (
        lambda r: find(r, id="s02-q2").update(acceptable=["s01-n1"]),
        "multihop gold is not linked",
    ),
    "upper-case concept": (
        lambda r: find(r, id="s01-n1").update(concepts=["Elster"]),
        "concept must be lower case",
    ),
    "secret text": (
        lambda r: find(r, id="s01-q1").update(
            text="key " + "sk-" + "ant-api03-AbCdEfGhIjKlMnOpQrSt1234"
        ),
        "secret filter",
    ),
}


@pytest.mark.parametrize("name", MUTATIONS)
def test_each_rule_has_a_failing_edit(tmp_path, name):
    edit, rule = MUTATIONS[name]
    recs = records()
    edit(recs)
    path = write(tmp_path, recs)
    found = problems(path)
    assert found, name
    assert any(rule in p and p.startswith(f"{path}:") for p in found), found
    assert fx.main(["check", str(path)]) == 1


def test_empty_file_fails(tmp_path):
    p = tmp_path / "e.jsonl"
    p.write_text("\n")
    assert "empty fixture file" in problems(p)[0]
    assert fx.main(["check", str(p)]) == 1


def test_problem_names_the_line(tmp_path):
    recs = records()
    recs[3]["extra"] = 1
    assert problems(write(tmp_path, recs))[0].endswith(":4: unknown key")


def test_exact_counts_fail_both_ways(tmp_path):
    ds = fx.load([SAMPLE])
    for cat in fx.CATEGORIES:
        for delta in (1, -1):
            want = dict(COUNTS, **{cat: COUNTS[cat] + delta})
            assert fx.validate(ds, per_category=want), (cat, delta)
    assert fx.validate(ds, offdomain=2)
    assert fx.validate(ds, near=2)
    assert fx.validate(ds, offdomain=1, near=1) == []


def test_disjoint_from(tmp_path):
    ds = fx.load([SAMPLE])
    assert fx.validate(ds, disjoint_from=ds)  # a set is not disjoint from itself

    def other(edit):
        recs = records()
        edit(recs)
        return fx.load([write(tmp_path, recs, "o.jsonl")])

    # shares nothing: renamed clusters, notes, queries and texts
    def fresh(r):
        for x in r:
            for k in ("id", "cluster", "source", "target", "newer", "older", "note"):
                if isinstance(x.get(k), str):
                    x[k] += "x"
            for k in ("gold", "acceptable", "forbidden"):
                if k in x:
                    x[k] = [i + "x" for i in x[k]]
            if x["rec"] in ("note", "query"):
                x["text"] += " (andere Fassung)"
            if x.get("context"):
                x["context"] += " (andere Fassung)"

    assert fx.validate(ds, disjoint_from=other(fresh)) == []

    def only(field, value):
        def edit(r):
            fresh(r)
            for x in r:
                if field == "cluster" and x["rec"] == "cluster" and x["id"] == "s01x":
                    x["id"] = "s01"
                if field == "note" and x["rec"] == "note" and x["id"] == "s01-n1x":
                    x["id"] = "s01-n1"
                if field == "query" and x["rec"] == "query" and x["id"] == "s01-q1x":
                    x["id"] = "s01-q1"
                if field == "text" and x["rec"] == "note" and x["id"] == "s01-n1x":
                    x["text"] = value

        return edit

    original = find(records(), id="s01-n1")["text"]
    for field in ("cluster", "note", "query", "text"):
        assert fx.validate(ds, disjoint_from=other(only(field, original))), field


def test_tokens_and_jaccard():
    assert fx.tokens("Die ELSTER-Frist, ß") == {"die", "elster", "frist", "ß"}
    assert fx.jaccard(set(), set()) == 0.0
    assert fx.jaccard({"a", "b"}, {"b", "c"}) == pytest.approx(1 / 3)


def test_flagged_query_does_not_fail_validation():
    ds = fx.load([SAMPLE])
    report = fx.jaccard_report(ds)
    assert {f["query"] for f in report["flagged"]} == {"s01-q1", "s01-q4"}
    assert fx.validate(ds) == []


def test_manifest_sha256_ignores_listing_order(tmp_path):
    a = tmp_path / "a.jsonl"
    b = tmp_path / "b.jsonl"
    a.write_text("a")
    b.write_text("b")
    assert fx.manifest_sha256([b, a]) == fx.manifest_sha256([a, b])
    before = fx.manifest_sha256([a, b])
    b.write_text("c")
    assert fx.manifest_sha256([a, b]) != before


def test_cli_output_carries_no_note_or_query_text(tmp_path, capsys):
    recs = records()
    recs[3]["extra"] = 1  # a problem is printed too
    bad = write(tmp_path, recs)
    texts = [r["text"] for r in records() if r["rec"] in ("note", "query")]
    for path in (SAMPLE, bad):
        fx.main(["check", str(path), "--fail-on-flagged", "direct,temporal-current"])
        out = capsys.readouterr()
        for t in texts:
            assert t not in out.out + out.err


def _swap_text(tmp_path, query_id, gold_id):
    recs = records()
    find(recs, id=query_id)["text"] = find(recs, id=gold_id)["text"]
    return write(tmp_path, recs)


def test_fail_on_flagged_gate(tmp_path, capsys):
    cats = "paraphrase,cross-lingual,anaphora,multihop"
    assert fx.main(["check", str(SAMPLE), "--fail-on-flagged", cats]) == 0

    para = _swap_text(tmp_path, "s01-q2", "s01-n1")
    assert fx.main(["check", str(para)]) == 0
    assert "s01-q2" in capsys.readouterr().out  # listed under flagged
    assert fx.main(["check", str(para), "--fail-on-flagged", cats]) == 1
    assert f"{para}:" in capsys.readouterr().err

    direct = _swap_text(tmp_path, "s01-q1", "s01-n1")
    assert fx.main(["check", str(direct), "--fail-on-flagged", cats]) == 0

    with pytest.raises(SystemExit) as e:
        fx.main(["check", str(SAMPLE), "--fail-on-flagged", "cross_lingual"])
    assert e.value.code == 2


def _note(i, kind=NoteKind.PROJECT_FACT):
    return Note(i, "c", kind, "de", "x", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z")


def _gated(i, forbidden):
    return Query(i, "c", "gated", None, "de", "q", None, ("g",), (), tuple(forbidden))


def test_gated_reasons_gate(capsys):
    ds = Dataset(
        notes=(
            _note("g"),
            _note("ret"),
            _note("rej", NoteKind.USER_PREFERENCE),
            _note("cand", NoteKind.ARCHITECTURAL_RULE),
            _note("old"),
            _note("new"),
            _note("cand2", NoteKind.USER_PREFERENCE),
        ),
        supersessions=(fx.Supersession("c", "new", "old"),),
        retractions=(Retraction("c", "ret"),),
        reviews=(Review("c", "rej", Decision.REJECTED),),
        queries=(
            _gated("q1", ["ret"]),
            _gated("q2", ["rej"]),
            _gated("q3", ["cand"]),
            _gated("q4", ["old", "cand2"]),
        ),
    )
    assert fx.gated_reasons(ds) == {"candidate": 2, "rejected": 1, "retracted": 1}
    assert ds.exclusion_reason("old") == "superseded"

    assert fx.main(["check", str(SAMPLE)]) == 0
    assert set(json.loads(capsys.readouterr().out)["gated_reasons"]) == {
        "candidate",
        "rejected",
        "retracted",
    }
    assert fx.main(["check", str(SAMPLE), "--expect-gated-reasons", "2"]) == 1
    assert capsys.readouterr().err.count("problem:") == 3
    assert fx.main(["check", str(SAMPLE), "--expect-gated-reasons", "0"]) == 0


def test_policy_mirror_supersession_needs_an_approved_newer_note():
    ds = Dataset(
        notes=(_note("old"), _note("new", NoteKind.USER_PREFERENCE)),
        supersessions=(fx.Supersession("c", "new", "old"),),
    )
    assert ds.exclusion_reason("old") is None  # the newer note is still a candidate
    assert ds.exclusion_reason("new") == "candidate"
    assert ds.recallable_ids() == {"old"}
    accepted = Dataset(
        notes=ds.notes,
        supersessions=ds.supersessions,
        reviews=(Review("c", "new", Decision.ACCEPTED),),
    )
    assert accepted.exclusion_reason("old") == "superseded"


def test_dev_fixture_concepts_are_canonical_and_seed_refuses_others():
    # D-15: the repository refuses non-canonical names, so the dev fixtures must already carry them
    import dataclasses

    from eval.seed import check_clean
    from typedb_brain.core.canon import canon_concept
    from typedb_brain.core.secrets import SecretFilter

    root = Path(__file__).parent.parent.parent / "eval" / "fixtures" / "dev"
    ds = fx.load(sorted(root.glob("*.jsonl")))
    names = {c for n in ds.notes for c in n.concepts}
    assert names and all(c == canon_concept(c) for c in names)
    secret_filter = SecretFilter(exact_values=lambda: ())
    check_clean(ds, secret_filter)
    bad = dataclasses.replace(ds.notes[0], concepts=("Elster",))
    with pytest.raises(ValueError):
        check_clean(Dataset(notes=(bad,)), secret_filter)
