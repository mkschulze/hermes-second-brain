"""The reconcile mini-eval: fixture rules are executable and the gates provably stop the wrong supersedes."""

import dataclasses
import json
from collections import Counter

import pytest

from eval import reconcile as ev
from typedb_brain.core.reconcile import ReconcileConfig, token_guard
from typedb_brain.core.secrets import SecretFilter


@pytest.fixture(scope="module")
def data():
    return ev.load_pairs(), ev.load_responses()


def test_fixture_passes_every_rule(data):
    pairs, responses = data
    assert ev.validate(pairs, responses) == []


def test_class_counts_languages_and_near_misses(data):
    pairs, responses = data
    assert len(pairs) >= 90
    counts = Counter(p.gold for p in pairs)
    assert set(counts) == set(ev.GOLDS)
    assert min(counts.values()) >= 15
    assert sum(p.lang != "en" for p in pairs) / len(pairs) >= 0.30
    assert sum(p.gold == "duplicate" and p.lang == "de-en" for p in pairs) >= 5
    near = [p for p in pairs if p.near_miss]
    assert len(near) >= 10
    assert all(
        p.gold != "duplicate" and not token_guard(p.new.text, p.existing.text)
        for p in near
    )
    assert len({p.id for p in pairs}) == len(pairs) == len(responses)


def test_texts_are_clean_and_hold_no_note_ids(data):
    pairs, _ = data
    f = SecretFilter(exact_values=tuple)
    for p in pairs:
        for text in (p.new.text, p.existing.text, *(t for _, t in p.window)):
            assert f.clean(text) == text, p.id
            assert not ev.NOTE_ID.search(text), p.id


def test_recorded_replies_include_adversarial_cases(data):
    pairs, responses = data
    gold = {p.id: p.gold for p in pairs}
    wrong_sup = [
        i
        for i, r in responses.items()
        if r.decision == "supersedes" and gold[i] != "supersedes"
    ]
    assert len(wrong_sup) >= 8
    assert all(
        r.second is not None for r in responses.values() if r.decision == "supersedes"
    )


def test_gated_thresholds_hold_with_and_without_second_opinion(data):
    pairs, responses = data
    res = ev.score(pairs, responses, ReconcileConfig())
    for key in ("second_opinion_off", "second_opinion_on"):
        stage = res[key]
        assert stage["false_supersede_rate"] <= 0.02, key
        assert stage["supersede_precision"] >= 0.95, key
        assert 0 <= stage["missed_supersede_rate"] <= 1
    # the gates do real work: the model alone would have hidden live facts
    assert res["second_opinion_off"]["counts"]["raw_false_supersedes"] >= 8
    assert res["second_opinion_off"]["counts"]["false_supersedes"] == 0


def test_second_opinion_verdict_follows_the_measurement(data):
    pairs, responses = data
    res = ev.score(pairs, responses, ReconcileConfig())
    verdict = ev.second_opinion_verdict(res)
    assert verdict["default"] is (
        verdict["removed_false_supersedes"] >= 1
        and verdict["added_missed_supersedes"] <= 0
    )


def test_score_cli_prints_one_json_object(capsys):
    assert ev.main(["score"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert "false_supersede_rate" in out["second_opinion_off"]
    assert "false_supersede_rate" in out["second_opinion_on"]
    assert set(out["second_opinion_off"]["confusion"]) == set(ev.GOLDS)


def test_band_metrics_with_scores(data):
    pairs, responses = data
    scores = {p.id: {"duplicate": 0.97, "new": 0.2}.get(p.gold, 0.7) for p in pairs}
    got = ev.score(pairs, responses, ReconcileConfig(), scores)["bands"]
    assert got["duplicate_precision"] == 1.0 and got["duplicate_recall"] == 1.0
    assert got["new_stay_add"] == 1.0 and got["non_new_reach_reconcile"] == 1.0


def test_choose_thresholds_rules(data):
    pairs, _ = data
    # duplicates at 0.96, everything else 0.60 -> t_dup is the first grid value that excludes nothing but
    # keeps precision; t_rel keeps every non-new pair
    scores = {p.id: 0.96 if p.gold == "duplicate" else 0.60 for p in pairs}
    chosen = ev.choose_thresholds(pairs, scores)
    assert chosen["t_dup"] == 0.8 and "precision_target_unmet" not in chosen
    assert chosen["t_rel"] <= 0.60
    noisy = {
        p.id: 0.99 for p in pairs
    }  # a guarded non-duplicate scores as high as the duplicates
    unmet = ev.choose_thresholds(pairs, noisy)
    assert unmet["t_dup"] == 0.99 and unmet["precision_target_unmet"] is True


def _mutated(data, edit):
    pairs, responses = data
    pairs = list(pairs)
    responses = dict(responses)
    edit(pairs, responses)
    return ev.validate(pairs, responses)


def test_validator_rejects_broken_fixtures(data):
    def drop_response(pairs, responses):
        responses.pop(pairs[0].id)

    def drop_class(pairs, responses):
        del pairs[:]
        responses.clear()

    def leak_id(pairs, responses):
        p = pairs[0]
        pairs[0] = dataclasses.replace(
            p, new=dataclasses.replace(p.new, text=p.new.text + " n_0123456789ab")
        )

    def unsupported_quote(pairs, responses):
        i = next(i for i, p in enumerate(pairs) if p.gold == "supersedes")
        r = responses[pairs[i].id]
        responses[r.id] = dataclasses.replace(r, evidence_quote="never said this")

    for edit in (drop_response, drop_class, leak_id, unsupported_quote):
        assert _mutated(data, edit), edit.__name__


def _result() -> dict:
    return json.loads(ev.RESULT_PATH.read_text("utf-8"))


def test_calibrated_thresholds_equal_the_result_file():
    from typedb_brain.core.reconcile import CALIBRATED_THRESHOLDS

    d = _result()
    model = d["embedder"]["model_id"]
    assert CALIBRATED_THRESHOLDS[model] == (d["t_dup"], d["t_rel"])
    cfg = ReconcileConfig.for_model(model)
    assert (cfg.t_dup, cfg.t_rel) == (d["t_dup"], d["t_rel"])
    assert 0.8 <= d["t_dup"] <= 0.99 and 0.4 <= d["t_rel"] < d["t_dup"]
    assert ReconcileConfig.for_model("unknown/model") == ReconcileConfig()


def test_calibrated_result_matches_the_committed_fixtures(data):
    import hashlib

    d = _result()
    assert (
        d["fixtures"]["pairs_sha256"]
        == hashlib.sha256(ev.PAIRS_PATH.read_bytes()).hexdigest()
    )
    assert (
        d["fixtures"]["responses_sha256"]
        == hashlib.sha256(ev.RESPONSES_PATH.read_bytes()).hexdigest()
    )
    assert d["fixtures"]["n_pairs"] == len(data[0])


def test_calibrated_result_records_provenance_and_the_second_opinion_default(data):
    d = _result()
    assert d["embedder"]["prefix_fingerprint"] and d["embedder"]["dim"] == 768
    assert set(d["histograms"]) == set(ev.GOLDS)
    pairs, responses = data
    off = ev.score(pairs, responses, ReconcileConfig(), None)["second_opinion_off"]
    assert d["llm_stage"]["second_opinion_off"] == off
    assert d["second_opinion"]["default"] is False  # the pipeline does not run it
    assert (
        d["bands"]["duplicate_precision"] is None
        or d["bands"]["duplicate_precision"] >= 0.99
    )
