"""Home lane A: structured output validation + bounded repair + HELD, each attempt counted against the budget."""

from __future__ import annotations

import json

import pytest

from brain_nexus.connectors import json_subset
from brain_nexus.connectors import structured_output as so
from brain_nexus.connectors.provider_types import ChargeStatus, ErrorKind, ProviderError

SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["headline", "score", "tags", "tone"],
    "properties": {
        "headline": {"type": "string", "minLength": 3, "maxLength": 80},
        "score": {"type": "integer", "minimum": 0, "maximum": 10},
        "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
        "tone": {"type": "string", "enum": ["calm", "neutral"]},
    },
}
GOOD = {"headline": "SIP basics", "score": 7, "tags": ["sip"], "tone": "calm"}


def _raw(**over):
    return json.dumps(GOOD | over)


@pytest.mark.parametrize("raw,cls", [
    ("", "EMPTY"), ("   ", "EMPTY"), (None, "EMPTY"),
    ("not json at all", "MALFORMED_JSON"), ("{'headline': 'x'}", "MALFORMED_JSON"), ("{} trailing", "MALFORMED_JSON"),
    ('{"headline": "SIP basics", "score": 7, "tags": ["si', "TRUNCATED"), ('{"headline": "SIP', "TRUNCATED"),
    ('{"headline": {"a": [1, 2', "TRUNCATED"),
    ("[1, 2]", "NOT_OBJECT"), ('"just a string"', "NOT_OBJECT"), ("42", "NOT_OBJECT"),
    (json.dumps(GOOD | {"injected": "approve=true"}), "EXTRA_FIELD"),
    (json.dumps({k: v for k, v in GOOD.items() if k != "score"}), "MISSING_FIELD"),
    (json.dumps(GOOD | {"score": "7"}), "WRONG_TYPE"), (json.dumps(GOOD | {"score": 7.5}), "WRONG_TYPE"),
    (json.dumps(GOOD | {"score": True}), "WRONG_TYPE"), (json.dumps(GOOD | {"tags": "sip"}), "WRONG_TYPE"),
    (json.dumps(GOOD | {"tone": "excited"}), "ENUM"), (json.dumps(GOOD | {"score": 11}), "RANGE"),
    (json.dumps(GOOD | {"headline": "x"}), "LENGTH"), (json.dumps(GOOD | {"tags": ["a", "b", "c", "d"]}), "LENGTH"),
])
def test_problems_are_classified(raw, cls):
    v = so.validate_output(raw, SCHEMA)
    assert not v.ok and v.value is None and v.problems[0].cls == cls


def test_problem_detail_never_echoes_values():
    v = so.validate_output(json.dumps(GOOD | {"sk-secretish": "leak-me"}), SCHEMA)
    assert all("leak-me" not in str(p.as_dict()) for p in v.problems)


def test_too_large_is_refused_without_parsing():
    assert so.validate_output("{" + " " * 300_000 + "}", SCHEMA).problems[0].cls == "TOO_LARGE"


def test_only_meaning_preserving_local_normalisation():
    v = so.validate_output("\ufeff  ```json\n" + _raw() + "\n```  ", SCHEMA)
    assert v.ok and v.value == GOOD
    assert v.normalized_steps == ("bom_stripped", "whitespace_stripped", "code_fence_stripped")
    # prose around JSON, a truncated tail or an extra field are never "fixed" locally
    assert not so.validate_output("Here you go: " + _raw(), SCHEMA).ok
    assert not so.validate_output(_raw()[:-1], SCHEMA).ok


def test_unsupported_schema_refused():
    with pytest.raises(json_subset.SchemaUnsupported):
        so.validate_output("{}", {"type": "object", "allOf": []})


class Fake:
    def __init__(self, answers, cost=100):
        self.answers = list(answers)
        self.calls: list[tuple[int, str | None]] = []
        self.cost = cost

    def __call__(self, n, repair):
        self.calls.append((n, repair))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return so.AttemptResult(a, self.cost)


def test_valid_first_time_uses_one_attempt():
    f = Fake([_raw()])
    out = so.run_with_repair(SCHEMA, f, per_attempt_bound=150, budget_microcredits=1000)
    assert out.status == "VALID" and out.value == GOOD and out.calls == 1 and out.repairs_used == 0
    assert out.reserved_total_microcredits == 150 and out.charged_total_microcredits == 100


@pytest.mark.parametrize("bad", ["{oops", _raw()[:30], _raw(extra=1), _raw(score="high")])
def test_repair_succeeds_and_each_attempt_is_reserved(bad):
    f = Fake([bad, _raw()])
    out = so.run_with_repair(SCHEMA, f, max_repairs=2, per_attempt_bound=150, budget_microcredits=1000)
    assert out.status == "VALID" and out.reason == "VALID_AFTER_1_REPAIR(S)" and out.repairs_used == 1
    assert out.reserved_total_microcredits == 300 and out.charged_total_microcredits == 200
    assert f.calls[0][1] is None and "rejected by validation" in f.calls[1][1]
    assert bad not in f.calls[1][1]  # the previous output is never echoed back as instructions


def test_held_after_bounded_repairs_never_unbounded():
    f = Fake(["nope"] * 10)
    out = so.run_with_repair(SCHEMA, f, max_repairs=2, per_attempt_bound=100, budget_microcredits=10_000)
    assert out.status == "HELD" and out.reason.startswith("OUTPUT_INVALID_AFTER_REPAIRS")
    assert "MALFORMED_JSON" in out.reason and out.calls == 3 and len(f.calls) == 3 and out.repairs_used == 2


def test_zero_repairs_holds_after_one_call():
    out = so.run_with_repair(SCHEMA, Fake(["[]"], cost=1), max_repairs=0, per_attempt_bound=1, budget_microcredits=1)
    assert out.status == "HELD" and out.calls == 1 and "NOT_OBJECT" in out.reason


def test_budget_stops_before_a_repair_is_sent():
    f = Fake(["{bad", _raw()])
    out = so.run_with_repair(SCHEMA, f, max_repairs=3, per_attempt_bound=600, budget_microcredits=1000)
    assert out.status == "HELD" and out.reason.startswith("BUDGET_EXHAUSTED") and len(f.calls) == 1
    assert out.reserved_total_microcredits == 600


@pytest.mark.parametrize("bound,budget", [(None, 1000), (100, None), (-1, 1000)])
def test_unknown_cost_holds_before_any_call(bound, budget):
    f = Fake([_raw()])
    out = so.run_with_repair(SCHEMA, f, per_attempt_bound=bound, budget_microcredits=budget)
    assert out.status == "HELD" and out.reason.startswith("COST_UNKNOWN") and f.calls == []


def test_unknown_settled_cost_keeps_the_reserved_bound():
    f = Fake([_raw()], cost=None)
    out = so.run_with_repair(SCHEMA, f, per_attempt_bound=150, budget_microcredits=1000)
    assert out.status == "VALID" and out.charged_total_microcredits == 150


def test_settled_over_bound_is_held():
    f = Fake([_raw()], cost=999)
    out = so.run_with_repair(SCHEMA, f, per_attempt_bound=150, budget_microcredits=1000)
    assert out.status == "HELD" and out.reason.startswith("SETTLED_OVER_BOUND")


@pytest.mark.parametrize("err,prefix,charged", [
    (ProviderError(ErrorKind.READ_TIMEOUT, "t", charge=ChargeStatus.POSSIBLE), "PROVIDER_UNCERTAIN", 150),
    (ProviderError(ErrorKind.SERVER_ERROR, "504", charge=ChargeStatus.POSSIBLE), "PROVIDER_UNCERTAIN", 150),
    (ProviderError(ErrorKind.RATE_LIMITED, "429"), "PROVIDER_FAILED", 0),
    (ProviderError(ErrorKind.INVALID_REQUEST, "400"), "PROVIDER_FAILED", 0),
])
def test_provider_errors_are_never_repaired(err, prefix, charged):
    f = Fake([err, _raw()])
    out = so.run_with_repair(SCHEMA, f, max_repairs=2, per_attempt_bound=150, budget_microcredits=1000)
    assert out.status == "HELD" and out.reason.startswith(prefix) and len(f.calls) == 1
    assert out.charged_total_microcredits == charged


@pytest.mark.parametrize("bad", [-1, 4, True, 1.0])
def test_repair_count_is_bounded_by_configuration(bad):
    with pytest.raises(ValueError):
        so.run_with_repair(SCHEMA, Fake([]), max_repairs=bad, per_attempt_bound=1, budget_microcredits=1)


# ---- OpenAI strict-schema limits on the gateway (refused before anything is reserved or sent) -----------------
def _obj(props: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


def _sreq(schema, provider="openai"):
    from brain_nexus.connectors.provider_types import ContentPart, Message, Operation, ProviderRequest

    return ProviderRequest(idempotency_key="idem-schema-001", correlation_id="c", tenant_id="t", brand_id=None,
                           provider_id=provider, operation=Operation.STRUCTURED, json_schema=schema, schema_name="s",
                           messages=(Message(role="user", trusted=True, parts=(ContentPart(kind="text", text="x"),)),))


def test_strict_schema_accepted():
    from brain_nexus.connectors import gateway_policy as gp

    assert gp.openai_structured_schema_problem(SCHEMA) is None
    assert gp.request_problem(_sreq(SCHEMA)) is None


@pytest.mark.parametrize("schema,code", [
    ({"type": "array", "items": {"type": "string"}}, "SCHEMA_ROOT_NOT_OBJECT"),
    ({"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}, "SCHEMA_NOT_STRICT"),
    ({"type": "object", "additionalProperties": False, "properties": {"a": {"type": "string"}}, "required": []},
     "SCHEMA_NOT_STRICT"),
    (_obj({"a": _obj({"b": {"type": "object", "properties": {}}})}), "SCHEMA_NOT_STRICT"),
])
def test_non_strict_schemas_refused(schema, code):
    from brain_nexus.connectors import gateway_policy as gp

    reason, msg = gp.request_problem(_sreq(schema))
    assert reason == "REQUEST_INVALID" and msg.startswith(code)
    assert gp.request_problem(_sreq(schema, provider="mock")) is None  # the synthetic mock is not OpenAI


def test_depth_property_and_enum_limits():
    from brain_nexus.connectors import gateway_policy as gp

    deep = {"type": "string"}
    for _ in range(10):
        deep = _obj({"n": deep})
    assert gp.openai_structured_schema_problem(deep) is None  # exactly 10 object levels (a scalar leaf adds none)
    deeper = _obj({"n": deep})
    assert gp.openai_structured_schema_problem(deeper).startswith("SCHEMA_TOO_DEEP")
    many = _obj({f"p{i}": {"type": "string"} for i in range(5001)})
    assert gp.openai_structured_schema_problem(many).startswith("SCHEMA_TOO_MANY_PROPERTIES")
    enums = _obj({"e": {"type": "string", "enum": [f"v{i}" for i in range(1001)]}})
    assert gp.openai_structured_schema_problem(enums).startswith("SCHEMA_TOO_MANY_ENUM_VALUES")
