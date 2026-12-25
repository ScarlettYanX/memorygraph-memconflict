"""CPU regression tests for the Dream adapter backfill / relaxation changes."""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "src/adapters", ROOT / "src/pipeline", ROOT / "src/retrieval",
          ROOT / "vendor/memorygraph/src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from span_relocator import hydrate, find_normalized, normalize_excerpt, _snake_case_predicate  # noqa: E402
from datetime_parser import normalize_candidates, parse, precision_of  # noqa: E402
from id_guard import is_protected_handle, match_leaks  # noqa: E402
from failure_policy import route  # noqa: E402
from memorygraph.providers.openai_compatible import _parse_extraction  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


def _obs(oid="M01", content="Hello world.", actor="user", source_key="0:dialogue_turn_1:0"):
    return {
        "observation_id": oid,
        "source_key": source_key,
        "actor_type": actor,
        "content": content,
        "chunks": [dict(chunk_id=f"{oid}_chunk_1", ordinal=0, start_offset=0,
                        end_offset=len(content), content=content)],
    }


def _real(observations):
    return {"payload": {"observations": observations}}


def _cands(claims=None, entities=None, **top):
    d = {"entities": entities if entities is not None else [], "claims": claims or []}
    d.update(top)
    return d


def _entity(lid="ent_1", name="speaker", oid="M01", excerpt="Hello"):
    return {"local_id": lid, "name": name, "entity_type": "person", "description": None,
            "evidence_span": {"observation_id": oid, "excerpt": excerpt}}


def _claim(lid="clm_1", subj="ent_1", pred="has_value", value="world", oid="M01",
           excerpt="world", obj=None, **extra):
    c = {"local_id": lid, "subject_local_id": subj, "predicate": pred,
         "object": obj if obj is not None else {"kind": "string", "value": value},
         "polarity": "positive", "explicitness": "explicit",
         "evidence_spans": [{"observation_id": oid, "excerpt": excerpt}],
         "extraction_confidence": 0.95, "valid_from": None, "valid_to": None}
    c.update(extra)
    return c


# ---------------------------------------------------------------------------
# 1. Backfill: A/B (4 fields deleted) and C (4 optional fields omitted / null)
# ---------------------------------------------------------------------------

def test_ab_deleted_fields_restored():
    d = _cands(entities=[_entity()], claims=[_claim()])
    for k in ("warnings", "provider_notes"):
        d.pop(k, None)
    d["entities"][0].pop("description")
    d["claims"][0].pop("explicitness")
    out, parsed, audit, removed, undeclared = hydrate({"output_text": json.dumps(d)}, _real([_obs()]))
    assert not removed and not undeclared
    batch = _parse_extraction(parsed)
    assert len(batch.claims) == 1 and batch.entities[0].description is None
    assert batch.claims[0].explicitness.value == "explicit"
    assert batch.warnings == () and batch.provider_notes == ()


@pytest.mark.parametrize("mode", ["missing", "null"])
def test_c_optional_fields_restored(mode):
    c = _claim()
    for k in ("polarity", "valid_from", "valid_to", "extraction_confidence"):
        if mode == "missing":
            c.pop(k, None)
        else:
            c[k] = None
    out, parsed, audit, removed, undeclared = hydrate(
        {"output_text": json.dumps(_cands(entities=[_entity()], claims=[c]))}, _real([_obs()]))
    cc = parsed["claims"][0]
    assert cc["polarity"] == "positive"
    assert cc["extraction_confidence"] == 0.95
    assert cc["valid_from"] is None and cc["valid_to"] is None
    batch = _parse_extraction(parsed)
    assert batch.claims[0].polarity.value == "positive"


def test_fixed_fields_null_values_restored():
    d = _cands(entities=[_entity()], claims=[_claim()], warnings=None, provider_notes=None)
    d["entities"][0]["description"] = None
    d["claims"][0]["explicitness"] = None
    out, parsed, *_ = hydrate({"output_text": json.dumps(d)}, _real([_obs()]))
    batch = _parse_extraction(parsed)
    assert batch.warnings == () and batch.claims[0].explicitness.value == "explicit"


def test_span_fields_preserved():
    out, parsed, *_ = hydrate({"output_text": json.dumps(_cands(entities=[_entity()], claims=[_claim()]))},
                              _real([_obs()]))
    sp = parsed["claims"][0]["evidence_spans"][0]
    for k in ("candidate_id", "chunk_id", "start_offset", "end_offset", "excerpt", "observation_id"):
        assert k in sp
    assert sp["start_offset"] == 6 and sp["end_offset"] == 11 and sp["excerpt"] == "world"


# ---------------------------------------------------------------------------
# 2. Dates
# ---------------------------------------------------------------------------

def test_date_formats_and_precision():
    for raw, exp in [("2018", "2018-01-01T00:00:00+00:00"),
                     ("2022-02-04", "2022-02-04T00:00:00+00:00"),
                     ("2026-03", "2026-03-01T00:00:00+00:00"),
                     ("2022-02-04T01:00", "2022-02-04T01:00:00+00:00"),
                     ("2022-02-04T12:00:00+02:00", "2022-02-04T10:00:00+00:00")]:
        assert parse(raw).isoformat() == exp
    assert precision_of("2018") == "year"
    assert precision_of("2026-03") == "month"
    assert precision_of("2022-02-04") == "day"
    assert precision_of("2022-02-04T01:00") == "timestamp"


def test_bad_date_quarantines_only_one_claim():
    good = _claim(lid="clm_1", valid_from="2018")
    bad = _claim(lid="clm_2", valid_from="tonight")
    d, audit = normalize_candidates({"claims": [good, bad]})
    assert [c["local_id"] for c in d["claims"]] == ["clm_1"]
    assert d["claims"][0]["valid_from"].startswith("2018-01-01")
    warn = [a for a in audit if a.get("status") == "warning"]
    quar = [a for a in audit if a.get("status") == "quarantined"]
    assert len(warn) == 1 and warn[0]["warning"] == "invalid_timestamp" and warn[0]["claim"] == "clm_2"
    assert len(quar) == 1 and quar[0]["claim"] == "clm_2"
    # never silently becomes None
    assert bad["valid_from"] == "tonight"


def test_fixture_dates_f398_and_8518():
    for name, expected in [("f398", "2018-01-01"), ("8518", "2022-02-04")]:
        x = json.loads((FIX / f"{name}.json").read_text())
        c = _claim(valid_from=x["valid_from"])
        d, audit = normalize_candidates({"claims": [c]})
        assert d["claims"][0]["valid_from"].startswith(expected)


def test_invalid_interval_quarantines_claim():
    c = _claim(lid="clm_1", valid_from="2022-05-01", valid_to="2022-01-01")
    d, audit = normalize_candidates({"claims": [c]})
    assert d["claims"] == []
    assert any(a.get("status") == "quarantined" for a in audit)


# ---------------------------------------------------------------------------
# 3. Excerpt normalization fallback
# ---------------------------------------------------------------------------

def test_excerpt_normalized_match_unique():
    content = "I don’t snore much — and no one’s reported pauses."
    quote = "I don't snore much - and no one's reported pauses."
    assert find_normalized(content, quote) is not None
    obs = _obs(content=content)
    c = _claim(excerpt=quote)
    out, parsed, audit, removed, undeclared = hydrate(
        {"output_text": json.dumps(_cands(entities=[_entity(excerpt="Hello")], claims=[c]))},
        _real([obs]))
    assert not removed
    sp = parsed["claims"][0]["evidence_spans"][0]
    assert content[sp["start_offset"]:sp["end_offset"]] == sp["excerpt"]
    assert any(a.get("warning") == "excerpt_normalized_match" for a in audit)


def test_excerpt_normalized_match_whitespace():
    content = "foo   bar\n baz"
    assert find_normalized(content, "foo bar baz") is not None


def test_excerpt_fabricated_or_ambiguous_rejected():
    content = "I don't snore much and no one's reported pauses."
    assert find_normalized(content, "I never snore") is None
    ambiguous = "no no"
    assert find_normalized(ambiguous, "no") is None
    obs = _obs(content=content)
    c = _claim(excerpt="I never snore")
    out, parsed, audit, removed, undeclared = hydrate(
        {"output_text": json.dumps(_cands(entities=[_entity(excerpt="Hello")], claims=[c]))},
        _real([obs]))
    assert removed == ["clm_1"] and parsed["claims"] == []


# ---------------------------------------------------------------------------
# 4. Multi-span keep-good / drop-bad, agent-only skip, single-claim isolation
# ---------------------------------------------------------------------------

def test_multi_span_drops_agent_and_keeps_user():
    obs = [_obs("M01", "user says hello world.", "user"),
           _obs("M02", "agent replies world.", "agent", source_key="0:dialogue_turn_1:1")]
    c = _claim(excerpt="hello world")
    c["evidence_spans"].append({"observation_id": "M02", "excerpt": "world"})
    out, parsed, audit, removed, undeclared = hydrate(
        {"output_text": json.dumps(_cands(entities=[_entity(excerpt="hello")], claims=[c]))},
        _real(obs))
    assert removed == []
    spans = parsed["claims"][0]["evidence_spans"]
    assert len(spans) == 1 and spans[0]["excerpt"] == "hello world"
    stats = [a for a in audit if a.get("kind") == "stats"][0]
    assert stats["agent_span_dropped"] == 1 and stats["multi_span_partial_dropped"] == 1
    assert stats["agent_cited_claims_count"] == 1


def test_agent_only_claim_skipped_without_failing_batch():
    obs = [_obs("M01", "user says hello world.", "user"),
           _obs("M02", "agent replies world.", "agent", source_key="0:dialogue_turn_1:1")]
    good = _claim(lid="clm_1", excerpt="hello world")
    bad = _claim(lid="clm_2", oid="M02", excerpt="world")
    out, parsed, audit, removed, undeclared = hydrate(
        {"output_text": json.dumps(_cands(entities=[_entity(excerpt="hello")], claims=[good, bad]))},
        _real(obs))
    assert [c["local_id"] for c in parsed["claims"]] == ["clm_1"]
    assert removed == ["clm_2"]
    stats = [a for a in audit if a.get("kind") == "stats"][0]
    assert stats["agent_cited_claims_count"] == 1


# ---------------------------------------------------------------------------
# 5. Huaxin ent_1 not_verbatim decoupling
# ---------------------------------------------------------------------------

def test_huaxin_speaker_not_verbatim_decoupled():
    v = json.loads((FIX / "3c2e-s8.json").read_text())
    out, d, audit, removed, undeclared = hydrate(
        {"output_text": json.dumps(v["candidates"])}, v["bundle"])
    ent_audit = [a for a in audit if a.get("kind") == "entity" and a.get("local_id") == "ent_1"]
    assert ent_audit and ent_audit[0]["status"] == "not_verbatim"
    assert ent_audit[0].get("entity_handle_only") is True
    # user-evidenced claims still survive
    preds = {c["predicate"] for c in d["claims"]}
    assert "current_employer_industry" in preds
    assert "expected_monthly_income_range" in preds
    # agent-evidenced claims are skipped, not fatal
    assert "requested_first_month_actions" not in preds
    assert "current_employer" not in preds  # invented ellipsis, not verbatim


# ---------------------------------------------------------------------------
# 6. Undeclared entity object -> string (except protected handles)
# ---------------------------------------------------------------------------

def test_undeclared_object_entity_downgraded_to_string():
    obs = [_obs("M01", "I have a friend called Alice.", "user")]
    c = _claim(subj="ent_1", pred="has_friend", obj={"kind": "entity", "value": "ent_2"},
               excerpt="friend called Alice")
    out, parsed, audit, removed, undeclared = hydrate(
        {"output_text": json.dumps(_cands(entities=[_entity(excerpt="I have a friend")], claims=[c]))},
        _real(obs))
    assert not removed and not undeclared
    assert parsed["claims"][0]["object"] == {"kind": "string", "value": "ent_2"}
    assert any(a.get("warning") == "entity_downgraded_to_string" for a in audit)


@pytest.mark.parametrize("label", ["EXAMPLE_MSG_1", "clm_2", "claim_3", "cand_ex1"])
def test_protected_handles_not_downgraded(label):
    assert is_protected_handle(label)
    obs = [_obs("M01", "I have a friend called Alice.", "user")]
    c = _claim(subj="ent_1", pred="has_friend", obj={"kind": "entity", "value": label},
               excerpt="friend called Alice")
    out, parsed, audit, removed, undeclared = hydrate(
        {"output_text": json.dumps(_cands(entities=[_entity(excerpt="I have a friend")], claims=[c]))},
        _real(obs))
    assert parsed["claims"] == []
    assert undeclared and undeclared[0]["claim"] == "clm_1"


def test_9841_s6_undeclared_subject_only_blocks_that_claim():
    v = json.loads((FIX / "9841-s6.json").read_text())
    out, d, audit, removed, undeclared = hydrate(
        {"output_text": json.dumps(v["candidates"])}, v["bundle"])
    assert d["claims"] == []
    assert len(undeclared) == 6
    # other legal claims in the same batch survive
    good = _claim(lid="clm_x", subj="ent_1", pred="has_title", value="Junior",
                  excerpt="my title is Junior")
    cands = copy.deepcopy(v["candidates"])
    cands["claims"].append(good)
    out, d, audit, removed, undeclared = hydrate(
        {"output_text": json.dumps(cands)}, v["bundle"])
    assert [c["local_id"] for c in d["claims"]] == ["clm_x"]
    assert len(undeclared) == 6


# ---------------------------------------------------------------------------
# 7. Predicate normalization and number/boolean coercion
# ---------------------------------------------------------------------------

def test_predicate_snake_case_and_invalid_quarantine():
    assert _snake_case_predicate("Current Employer") == "current_employer"
    assert _snake_case_predicate("has-friend") == "has_friend"
    obs = [_obs("M01", "I work at Acme and I am 30.", "user")]
    good = _claim(lid="clm_1", pred="Current Employer", value="Acme", excerpt="work at Acme")
    bad = _claim(lid="clm_2", pred="wants_café", value="x", excerpt="I am 30")
    out, parsed, audit, removed, undeclared = hydrate(
        {"output_text": json.dumps(_cands(entities=[_entity(excerpt="I work")], claims=[good, bad]))},
        _real(obs))
    assert [c["predicate"] for c in parsed["claims"]] == ["current_employer"]
    assert removed == ["clm_2"]
    assert any(a.get("warning") == "predicate_normalized" for a in audit)
    assert any(a.get("warning") == "predicate_invalid_quarantined" for a in audit)


def test_number_and_boolean_coercion():
    obs = [_obs("M01", "I am 30 and I like tea.", "user")]
    num = _claim(lid="clm_1", pred="age", obj={"kind": "number", "value": "30"}, excerpt="I am 30")
    flag = _claim(lid="clm_2", pred="likes_tea", obj={"kind": "boolean", "value": "true"},
                  excerpt="I like tea")
    out, parsed, audit, removed, undeclared = hydrate(
        {"output_text": json.dumps(_cands(entities=[_entity(excerpt="I am")], claims=[num, flag]))},
        _real(obs))
    assert not removed
    assert parsed["claims"][0]["object"] == {"kind": "number", "value": 30}
    assert parsed["claims"][1]["object"] == {"kind": "boolean", "value": True}
    assert _parse_extraction(parsed)


def test_number_unparseable_downgraded_to_string():
    obs = [_obs("M01", "I am thirty years old.", "user")]
    num = _claim(lid="clm_1", pred="age", obj={"kind": "number", "value": "thirty"},
                 excerpt="I am thirty")
    out, parsed, audit, removed, undeclared = hydrate(
        {"output_text": json.dumps(_cands(entities=[_entity(excerpt="I am")], claims=[num]))},
        _real(obs))
    assert parsed["claims"][0]["object"] == {"kind": "string", "value": "thirty"}


# ---------------------------------------------------------------------------
# 8. Retry / split routing
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("message,expected", [
    ("Provider timestamp must include a timezone.", "skip"),
    ("Invalid isoformat string: '2018'", "skip"),
    ("Predicate names must start with a letter", "skip"),
    ("Boolean-valued claims require true or false.", "skip"),
    ("undeclared subject_local_id", "skip"),
    ("not_verbatim", "skip"),
    ("max_output_tokens", "split"),
    ("context length exceeded", "split"),
    ("HTTP 413", "split"),
    ("HTTP 503", "retry"),
    ("timed out", "retry"),
    ("transport_error", "retry"),
])
def test_route(message, expected):
    assert route(message) == expected


def test_runner_deterministic_error_no_retry_no_split(tmp_path, monkeypatch):
    import importlib
    run = tmp_path / "run"
    (run / "config").mkdir(parents=True)
    cfg = json.loads((ROOT / "configs/base_qwen3vl8b.yaml").read_text())
    cfg["experiment"] = "cpu"
    (run / "config/profile.json").write_text(json.dumps(cfg))
    (run / "config.snapshot.yaml").write_text('{"prompt":{}}')
    monkeypatch.chdir(run)
    sys.modules.pop("runner", None)
    runner = importlib.import_module("runner")
    calls = []

    def fail(*args):
        calls.append(len(args[5]))
        raise runner.BatchProblem("Provider timestamp must include a timezone.")
    monkeypatch.setattr(runner, "apply_batch", fail)
    monkeypatch.setattr(runner.time, "sleep", lambda s: None)
    out = runner.build(tmp_path / "absent.db", "b", "p", {"Session_ID": 1}, 0, list(range(12)), run)
    assert calls == [12] and len(out) == 1 and out[0]["status"] == "skipped_error"


def test_runner_split_max_depth_two(tmp_path, monkeypatch):
    import importlib
    run = tmp_path / "run"
    (run / "config").mkdir(parents=True)
    cfg = json.loads((ROOT / "configs/base_qwen3vl8b.yaml").read_text())
    cfg["experiment"] = "cpu"
    (run / "config/profile.json").write_text(json.dumps(cfg))
    (run / "config.snapshot.yaml").write_text('{"prompt":{}}')
    monkeypatch.chdir(run)
    sys.modules.pop("runner", None)
    runner = importlib.import_module("runner")
    calls = []

    def fail(*args):
        calls.append(len(args[5]))
        raise runner.BatchProblem("memorygraph_extract: incomplete {'reason': 'max_output_tokens'}")
    monkeypatch.setattr(runner, "apply_batch", fail)
    monkeypatch.setattr(runner.time, "sleep", lambda s: None)
    out = runner.build(tmp_path / "absent.db", "b", "p", {"Session_ID": 1}, 0, list(range(12)), run)
    # 12 -> 6+6 -> 3+3+3+3, each leaf skipped at depth 2; no single-message recursion
    assert calls == [12, 6, 3, 3, 6, 3, 3]
    assert len(out) == 4 and all(x["status"] == "skipped_error" for x in out)


def test_runner_network_error_retries_twice(tmp_path, monkeypatch):
    import importlib
    run = tmp_path / "run"
    (run / "config").mkdir(parents=True)
    cfg = json.loads((ROOT / "configs/base_qwen3vl8b.yaml").read_text())
    cfg["experiment"] = "cpu"
    (run / "config/profile.json").write_text(json.dumps(cfg))
    (run / "config.snapshot.yaml").write_text('{"prompt":{}}')
    monkeypatch.chdir(run)
    sys.modules.pop("runner", None)
    runner = importlib.import_module("runner")
    calls = []

    def fail(*args):
        calls.append(len(args[5]))
        raise runner.BatchProblem("HTTP 503 upstream unavailable")
    monkeypatch.setattr(runner, "apply_batch", fail)
    monkeypatch.setattr(runner.time, "sleep", lambda s: None)
    out = runner.build(tmp_path / "absent.db", "b", "p", {"Session_ID": 1}, 0, list(range(12)), run)
    assert calls == [12, 12, 12] and len(out) == 1 and out[0]["status"] == "skipped_error"
