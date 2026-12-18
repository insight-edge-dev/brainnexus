"""Contract tests (ADR-0016 PROPOSED): extra fields, timestamps, scope shape, generation."""

import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from brain_nexus.core.contracts import ConfigureRouteRequest, K01Envelope, PublishRequest, Route, Scope


def envelope(**over) -> dict:
    base = {
        "event_id": str(uuid.uuid4()), "event_type": "task.submitted", "schema_version": "0.1.0",
        "tenant_id": "tenant-a", "brand_id": "brand-a1", "niche_id": None, "property_id": "prop-a1-std",
        "task_id": "client-task-1", "correlation_id": "corr-1", "causation_id": None, "actor_id": "actor-a1",
        "occurred_at": "2026-12-18T10:00:00.000Z", "received_at": "2026-12-18T10:00:00.500Z",
        "idempotency_key": "idem-1", "payload_ref": "payload://immutable/1",
        "provenance": {"source_id": "src-1", "permission_ref": "perm-1"}, "status": "accepted", "trace_id": "tr-1",
    }
    base.update(over)
    return base


def test_valid_envelope_roundtrip():
    e = K01Envelope.model_validate(envelope())
    dumped = e.model_dump(mode="json")
    assert dumped["occurred_at"] == "2026-12-18T10:00:00.000Z"
    assert K01Envelope.model_validate(dumped) == e


def test_extra_field_rejected():
    with pytest.raises(ValidationError):
        K01Envelope.model_validate(envelope(unexpected="x"))


def test_camel_case_alias_rejected():
    bad = envelope()
    bad["tenantId"] = bad.pop("tenant_id")
    with pytest.raises(ValidationError):
        K01Envelope.model_validate(bad)


@pytest.mark.parametrize("field", ["tenant_id", "brand_id", "property_id", "causation_id", "trace_id"])
def test_required_fields_including_required_nullable(field):
    bad = envelope()
    del bad[field]
    with pytest.raises(ValidationError):
        K01Envelope.model_validate(bad)


@pytest.mark.parametrize("ts", [
    "2026-12-18T10:00:00Z",          # no milliseconds
    "2026-12-18T10:00:00.000",       # no zone
    "2026-12-18T10:00:00.000+05:30",  # non-UTC offset
    "2026-12-18T10:00:00.000000Z",   # microseconds
    "2026-12-18 10:00:00.000Z",      # not RFC 3339 'T'
    "2026-13-18T10:00:00.000Z",      # invalid month
    1766052000,                      # epoch number (adapter-only)
    1766052000.5,
    True,
    "",
])
def test_bad_timestamps_rejected(ts):
    with pytest.raises(ValidationError):
        K01Envelope.model_validate(envelope(occurred_at=ts))


def test_naive_and_non_utc_datetime_objects_rejected():
    with pytest.raises(ValidationError):
        K01Envelope.model_validate(envelope(occurred_at=datetime(2026, 12, 18, 10)))
    with pytest.raises(ValidationError):
        K01Envelope.model_validate(envelope(occurred_at=datetime(2026, 12, 18, 10, tzinfo=timezone(timedelta(hours=1)))))


def test_occurred_after_received_rejected():
    with pytest.raises(ValidationError):
        K01Envelope.model_validate(envelope(occurred_at="2026-12-18T10:00:01.000Z"))


def test_property_without_brand_rejected():
    with pytest.raises(ValidationError):
        K01Envelope.model_validate(envelope(brand_id=None))
    with pytest.raises(ValidationError):
        Scope(tenant_id="t", brand_id=None, property_id="p")
    assert Scope(tenant_id="t", brand_id=None, property_id=None).brand_id is None  # explicit agency scope


def test_status_enum_and_event_type_shape():
    with pytest.raises(ValidationError):
        K01Envelope.model_validate(envelope(status="ok"))
    with pytest.raises(ValidationError):
        K01Envelope.model_validate(envelope(event_type="TaskSubmitted"))


def _route():
    return Route(scope=Scope(tenant_id="t", brand_id="b", property_id="p"), platform="youtube", account_id="acc",
                 format="short")


@pytest.mark.parametrize("gen,ok", [(0, False), (-1, False), (1, True), (2**63 - 1, True), (2**63, False),
                                    ("1", False), (True, False)])
def test_generation_minimum_one(gen, ok):
    kw = dict(route=_route(), asset_sha256="a" * 64, idempotency_key="k", config_generation=gen, mode="sandbox",
              author_id="au")
    if ok:
        assert PublishRequest(**kw).config_generation == gen
    else:
        with pytest.raises(ValidationError):
            PublishRequest(**kw)


def test_expected_generation_allows_zero():
    assert ConfigureRouteRequest(route=_route(), expected_generation=0).expected_generation == 0
    with pytest.raises(ValidationError):
        ConfigureRouteRequest(route=_route(), expected_generation=-1)


def test_exported_schemas_up_to_date():
    root = Path(__file__).resolve().parents[3]
    r = subprocess.run([sys.executable, str(root / "scripts" / "export_schemas.py"), "--check"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
