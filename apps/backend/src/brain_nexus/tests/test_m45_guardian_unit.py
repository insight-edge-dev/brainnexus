"""Mission 45: the rules of the Guardian without a database. Every threshold, and "unknown" is never green."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from brain_nexus.connectors.egress import RawResponse
from brain_nexus.core.guardian import backups as BK
from brain_nexus.core.guardian import capacity as CA
from brain_nexus.core.guardian import destinations as DE
from brain_nexus.core.guardian import inventory as INV
from brain_nexus.core.guardian import provider_errors as PE
from brain_nexus.core.guardian import receivers as RC
from brain_nexus.core.guardian import runway as RW
from brain_nexus.sandbox.wire_times import wire_detail, wire_time
from brain_nexus.workflows.automation import places as PL

NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
DAY = NOW.date()


# ---- renewals ------------------------------------------------------------------------------------------------------
def asset(**kw):
    return {"asset_id": uuid.uuid4(), "kind": "domain", "name": "example.test", "owner_name": "Owner", "end_known": "date",
            "ends_on": DAY, "auto_renew": "unknown", "payment": "ok", "blocks_level": None, "brand_id": None, **kw}


@pytest.mark.parametrize("left,severity,level", [
    (31, None, None), (30, "warning", "30d"), (16, "warning", "30d"), (15, "warning", "15d"), (7, "warning", "7d"),
    (3, "critical", "3d"), (1, "critical", "1d"), (0, "critical", "1d"), (-1, "critical", "ran_out")])
def test_every_step_before_an_end_has_its_own_notice(left, severity, level):
    f = INV.finding(asset(ends_on=DAY + timedelta(days=left)), DAY)
    assert (f and f.severity, f and f.level) == (severity, level)


def test_an_unknown_end_or_a_failing_payment_is_never_fine():
    assert INV.finding(asset(end_known="unknown", ends_on=None), DAY).severity == "warning"
    assert INV.finding(asset(end_known="no_end", ends_on=None), DAY) is None
    assert INV.finding(asset(ends_on=DAY + timedelta(days=300), payment="failing"), DAY).severity == "critical"
    assert INV.status_of(asset(end_known="unknown", ends_on=None), DAY) == ("unknown", None)


def test_automatic_renewal_is_no_proof():
    assert "no proof" in INV.finding(asset(ends_on=DAY + timedelta(days=5), auto_renew="yes"), DAY).detail


# ---- runway --------------------------------------------------------------------------------------------------------
def use(since=0, per_day=0.0, last=None, days_ago=30):
    return RW.Use(since=since, days=per_day * 7, last_day=per_day if last is None else last, first_at=NOW - timedelta(days=days_ago), orders=1)


@pytest.mark.parametrize("amount,per_day,state,level", [
    (1000, 100, "ok", None), (700, 100, "warning", "7d"), (300, 100, "critical", "3d"), (100, 100, "critical", "24h"),
    (0, 100, "critical", "used_up"), (1000, 0, "ok", None)])
def test_every_step_of_the_runway(amount, per_day, state, level):
    j = RW.judge(amount, NOW, use(per_day=per_day), NOW)
    assert (j["state"], j["level"]) == (state, level)


def test_an_unknown_balance_is_never_green():
    assert RW.judge(None, None, RW.Use(), NOW)["state"] == "unknown"
    assert RW.judge(10**9, NOW - timedelta(days=8), use(per_day=1), NOW)["state"] == "unknown"
    u = use(per_day=1)
    u.unknown_cost = 2
    j = RW.judge(10**9, NOW, u, NOW)
    assert (j["state"], j["days_left"]) == ("unknown", None)


def test_what_was_used_since_the_statement_is_taken_off():
    assert RW.judge(1000, NOW - timedelta(days=1), use(since=1000, per_day=10), NOW)["level"] == "used_up"


def test_a_short_history_counts_only_its_own_days():
    """Two days of orders are not spread over seven: that would promise too much."""
    j = RW.judge(200, NOW, RW.Use(days=200, last_day=100, first_at=NOW - timedelta(days=2)), NOW)
    assert (j["days_left"], j["level"]) == (2.0, "3d")


def test_a_jump_in_use_is_seen_and_a_first_day_is_no_jump():
    assert RW.spike(RW.Use(days=160, last_day=100, first_at=NOW - timedelta(days=30)), NOW) == 10.0
    assert RW.spike(use(per_day=10), NOW) is None
    assert RW.spike(RW.Use(days=100, last_day=100, first_at=NOW - timedelta(hours=5)), NOW) is None


# ---- errors of providers -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kind,code,status,cls", [
    ("quota_exhausted", "insufficient_quota", 429, "quota"), ("quota_exhausted", "payment_required", 402, "billing"),
    ("quota_exhausted", None, 402, "billing"), ("quota_exhausted", "project_spend_limit_exceeded", 429, "hard_limit"),
    ("authentication", None, 401, "sign_in"), ("rate_limited", None, 429, "rate"), ("read_timeout", None, None, "transient"),
    ("server_error", None, 503, "transient"), ("invalid_request", None, 400, "order"), ("budget_exceeded", None, None, "own_stop"),
    ("something_new", "x", 418, "unknown"), (None, None, None, "unknown")])
def test_the_class_of_every_error(kind, code, status, cls):
    assert PE.classify(kind, code, status) == cls


def test_what_the_system_did_is_said():
    assert "Nothing was charged" in PE.what_happened("FAILED_NOT_CHARGED", 3)
    assert "without another try" in PE.what_happened("UNCERTAIN", 1)


# ---- links ---------------------------------------------------------------------------------------------------------
class Page:
    """A stand-in for the network: answers by address."""
    certificate_ends_at = NOW + timedelta(days=60)

    def __init__(self, answers):
        self.answers = answers

    def request(self, *, scheme, ip, port, host, path, headers, max_bytes, **_):
        status, hdrs, body = self.answers[f"{scheme}://{host}{path}"]
        return RawResponse(status, {"content-type": "text/html", **hdrs}, body, False)


def public(_host, _port):
    return ["93.184.216.34"]


NOTICE = "Made up for tests: this page belongs to a made up shop."
PAGE = (200, {}, b'<html><head><meta name="viewport" content="width=device-width"></head><body><p>' + NOTICE.encode() + b"</p></body></html>")


def look(answers, resolver=public, monkeypatch=None):
    return DE.look("https://shop.test/offer", transport=Page(answers), resolver=resolver)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv(DE.ENABLED_ENV, "1")


def test_a_working_link_is_healthy_and_says_what_was_seen(on):
    r = look({"https://shop.test/offer": (301, {"location": "https://www.shop.test/offer"}, b""), "https://www.shop.test/offer": PAGE})
    assert (r["result"], r["http_status"], r["redirects"], r["final_host"], r["mobile_ready"]) == ("healthy", 200, 1, "www.shop.test", True)
    assert r["certificate_ends_at"] == Page.certificate_ends_at and r["stand_in"] is True


@pytest.mark.parametrize("answers,resolver,code", [
    ({"https://shop.test/offer": (500, {}, b"")}, public, "HTTP_STATUS"),
    ({"https://shop.test/offer": (404, {}, b"")}, public, "HTTP_STATUS"),
    ({"https://shop.test/offer": (302, {"location": "https://elsewhere.test/"}, b"")}, public, "HOST_NOT_ALLOWLISTED"),
    ({"https://shop.test/offer": (302, {"location": "http://shop.test/offer"}, b"")}, public, "SCHEME_REFUSED"),
    ({"https://shop.test/offer": PAGE}, lambda *_: [], "DNS_EMPTY")])
def test_a_link_that_does_not_work_is_unhealthy(on, answers, resolver, code):
    r = look(answers, resolver)
    assert (r["result"], r["code"]) == ("unhealthy", code)


def test_an_address_inside_the_network_is_never_asked(on):
    r = look({"https://shop.test/offer": PAGE}, lambda *_: ["127.0.0.1"])
    assert (r["result"], r["code"], r["http_status"]) == ("unhealthy", "ADDRESS_LOOPBACK", None)


def test_switched_off_means_not_checked(monkeypatch):
    monkeypatch.delenv(DE.ENABLED_ENV, raising=False)
    assert look({"https://shop.test/offer": PAGE})["result"] == "not_checked"


GOOD = (b'<html><head><title>Offer</title><meta name="Description" content="What it is"><link rel="canonical" href="/offer">'
        b"</head><body><svg><title>drawing</title></svg><h1>Our <b>offer</b></h1></body></html>")


@pytest.mark.parametrize("page,robots,points", [
    ((200, {}, GOOD), (200, {"content-type": "text/plain"}, b"User-agent: *\nDisallow: /cart\n"), []),
    ((200, {}, GOOD), (404, {}, b"no such file"), []),
    ((200, {}, GOOD), (200, {"content-type": "text/plain"}, b"User-agent: *\nDisallow: /\n"), ["robots"]),
    ((200, {}, GOOD), (200, {"content-type": "text/plain"}, b"User-agent: OtherBot\nDisallow: /\n"), []),
    ((200, {"x-robots-tag": "noindex, nofollow"}, GOOD), (404, {}, b""), ["noindex"]),
    ((200, {"x-robots-tag": "otherbot: noindex"}, GOOD), (404, {}, b""), []),
    ((200, {}, GOOD.replace(b"<title>Offer", b'<meta name="robots" content="NOINDEX"><title>Offer')), (404, {}, b""), ["noindex"]),
    ((200, {}, GOOD.replace(b'"/offer"', b'"https://www.shop.test/offer/"')), (404, {}, b""), []),
    ((200, {}, GOOD.replace(b'"/offer"', b'"/other"')), (404, {}, b""), ["canonical"]),
    ((200, {}, b"<html><body><svg><title>drawing</title></svg><h1> </h1></body></html>"), (404, {}, b""), ["title", "description", "heading"])])
def test_what_a_page_says_to_search_engines(on, page, robots, points):
    r = look({"https://shop.test/offer": page, "https://shop.test/robots.txt": robots})
    assert (r["result"], r["search"]["points"], r["search"]["robots_read"]) == ("healthy", points, True)
    assert r["search"]["original"] == ("https://shop.test/other" if points == ["canonical"] else None)


def test_a_robots_file_nobody_could_read_is_not_known_and_the_link_still_works(on):
    for broken in ((503, {}, b""), (429, {}, b"")):
        r = look({"https://shop.test/offer": (200, {}, GOOD), "https://shop.test/robots.txt": broken})
        assert (r["result"], r["search"]["points"], r["search"]["robots_read"]) == ("healthy", [], False)
    moved = look({"https://shop.test/offer": (301, {"location": "/new"}, b""), "https://shop.test/new": (200, {}, GOOD.replace(b"/offer", b"/new")),
                  "https://shop.test/robots.txt": (404, {}, b"")})
    assert moved["search"]["points"] == []  # the page behind the redirect names itself
    assert "search" not in look({"https://shop.test/offer": (500, {}, b"")})


def test_the_real_network_is_refused_in_tests(on):
    r = DE.look("https://shop.test/offer")
    assert (r["result"], r["code"]) == ("not_checked", "REAL_TRANSPORT_IN_TEST")


def test_links_are_found_in_any_content():
    got = DE.links_in({"text": "Read https://a.test/x. Or (https://b.test/y?z=1), again https://a.test/x.", "deep": [{"url": "https://c.test"}]})
    assert got == ["https://a.test/x", "https://b.test/y?z=1", "https://c.test"]


# ---- backups -------------------------------------------------------------------------------------------------------
def record(**kw):
    return {"backup_at": NOW - timedelta(hours=2), "backup_where": "this computer", "backup_whole": True, "failed_at": None,
            "restore_at": NOW - timedelta(days=1), "restore_ok": True, "restore_seconds": 300.0, "restore_problems": [], "readable": True, **kw}


def states(**kw):
    return {k: v["state"] for k, v in BK.judge(record(**kw), NOW).items()}


def test_the_answers_about_backups():
    assert states() == {"backup_age": "ok", "restore_check": "ok", "restore_time": "ok", "backup_away": "warning"}
    assert states(backup_at=NOW - timedelta(hours=27))["backup_age"] == "critical"
    assert states(backup_whole=False)["backup_age"] == "critical"
    assert states(failed_at=NOW - timedelta(hours=1))["backup_age"] == "critical"
    assert states(failed_at=NOW - timedelta(hours=9))["backup_age"] == "ok"  # a later backup worked
    assert states(restore_at=NOW - timedelta(days=9))["restore_check"] == "warning"
    assert states(restore_ok=False)["restore_check"] == "critical"
    assert states(restore_seconds=7300.0)["restore_time"] == "warning"
    assert states(backup_where="away from the server")["backup_away"] == "ok"


def test_no_record_of_a_backup_is_unknown_never_fine():
    got = states(backup_at=None, backup_where=None, backup_whole=None, restore_at=None, restore_ok=None, restore_seconds=None, readable=False)
    assert set(got.values()) == {"unknown"}
    assert states(backup_at=None, backup_where=None)["backup_age"] == "critical"  # the folder can be read and holds none


def test_the_records_of_the_scripts_are_read(tmp_path):
    ident = (NOW - timedelta(hours=3)).strftime("%Y%m%dT%H%M%SZ")
    (tmp_path / ident).mkdir()
    import hashlib

    (tmp_path / ident / "db.dump").write_bytes(b"x")
    (tmp_path / ident / "SHA256SUMS").write_bytes(f"{hashlib.sha256(b'x').hexdigest()}  ./db.dump\n".encode())
    (tmp_path / "LATEST").write_text(ident + "\n", encoding="ascii")
    (tmp_path / "restore_checks").mkdir()
    (tmp_path / "restore_checks" / f"{ident}.json").write_text(json.dumps({"verified": True, "seconds": 61, "problems": []}), encoding="utf-8")
    m = tmp_path / "metrics"
    m.mkdir()
    (m / "brain_nexus_backup.prom").write_text(
        f'# TYPE x gauge\nbrain_nexus_backup_last_success_timestamp_seconds{{deploy_env="staging"}} {(NOW - timedelta(hours=1)).timestamp()}\n',
        encoding="utf-8")
    b = BK.read(NOW, {BK.DIR_ENV: str(tmp_path), BK.METRICS_ENV: str(m)})
    assert (b["backup_where"], b["restore_ok"], b["restore_seconds"]) == ("away from the server", True, 61)
    b = BK.read(NOW, {BK.DIR_ENV: str(tmp_path)})
    assert (b["backup_where"], b["backup_whole"]) == ("this computer", True)
    assert BK.read(NOW, {})["readable"] is False


# ---- capacity ------------------------------------------------------------------------------------------------------
def test_one_full_moment_is_no_alert_and_three_are():
    assert CA.level("memory_used", [99.0]) == "ok"
    assert CA.level("memory_used", [50.0, 95.0, 95.0]) == "ok"
    assert CA.level("memory_used", [95.0, 96.0, 97.0]) == "critical"
    assert CA.level("disk_used", [76.0, 95.0, 95.0]) == "warning"


def test_a_growing_disk_says_when_it_is_full():
    grow = [(NOW + timedelta(hours=2 * i), 50 + i) for i in range(24)]
    assert CA.days_to_full(grow) == pytest.approx((100 - 73) / 12, abs=0.1)
    assert CA.days_to_full(grow[:5]) is None
    assert CA.days_to_full([(t, 50.0) for t, _ in grow]) is None


def test_this_machine_can_be_read():
    assert 0 < CA.memory_used() <= 100
    assert CA.disk_used("no/such/place") is None


# ---- queue, receivers ----------------------------------------------------------------------------------------------
def test_the_priority_of_a_run():
    assert [PL.priority_of("manual"), PL.priority_of("schedule"), PL.priority_of("test"), PL.priority_of("event", {"event": "content_request"}),
            PL.priority_of("event", {"event": "research_opportunity"})] == [1, 2, 3, 1, 2]


def test_urgent_work_never_takes_every_place_away(monkeypatch):
    monkeypatch.setenv("BN_MAX_RUNNING_RUNS", "2")
    monkeypatch.setenv("BN_RESERVED_URGENT_RUNS", "9")
    assert PL.limits()["kept_for_urgent"] == 1


def test_a_message_carries_no_detail(monkeypatch):
    monkeypatch.setenv(RC.ORIGIN_ENV, "https://app.test")
    m = RC.message({"severity": "critical", "title": "A worker does not run", "detail": "client text", "link": "/platform/guardian"})
    assert m == "[critical] A worker does not run\nhttps://app.test/platform/guardian"


def test_dates_are_days_not_moments():
    assert INV.today(datetime(2026, 12, 31, 23, 59, tzinfo=timezone(timedelta(hours=-5)))) == date(2027, 1, 1)


def test_a_time_has_one_form_whatever_it_was_read_from():
    want = "2026-12-27T00:30:00.123Z"
    for v in (datetime(2026, 12, 27, 0, 30, 0, 123456, tzinfo=timezone.utc), "2026-12-27T00:30:00.123456+00:00",
              "2026-12-27T06:00:00.123456+05:30", "2026-12-27T00:30:00.123456", want):
        assert wire_time(v) == want
    assert wire_time(None) is None
    with pytest.raises(ValueError):
        wire_time("yesterday")
    assert wire_detail({"ends_at": "2026-12-27T06:00:00+05:30", "text": "2026-12-27T06:00:00+05:30", "list": [{"until": 1, "x_until": None}]}) == {
        "ends_at": "2026-12-27T00:30:00.000Z", "text": "2026-12-27T06:00:00+05:30", "list": [{"until": 1, "x_until": None}]}


# ---- the restore check leaves a record that the page reads --------------------------------------------------------
def restore_script():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[3] / "scripts" / "restore_verify.py"
    spec = importlib.util.spec_from_file_location("restore_verify_m45", path)
    rv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rv)
    return rv


def test_a_restore_check_leaves_its_result_good_or_bad(tmp_path):
    from brain_nexus.core.guardian import backups as B

    rv = restore_script()
    rv.write_record(tmp_path, "20261227T010000Z", 0.0, verified=False, problems=["the restored database has no tables"])
    got = B.read(env={"BN_BACKUP_DIR": str(tmp_path)})
    assert got["restore_ok"] is False and got["restore_problems"] == ["the restored database has no tables"]
    assert B.judge(got, got["restore_at"])["restore_check"]["state"] == "critical"
    assert not list((tmp_path / "restore_checks").glob("*.tmp"))
    for compared, says in (({"tables": 3, "rows": 1234}, "All 1,234 rows are"), (None, "Its rows were not compared")):
        rv.write_record(tmp_path, "20261227T010000Z", 0.0, verified=True, problems=[], compared=compared)
        got = B.read(env={"BN_BACKUP_DIR": str(tmp_path)})
        answer = B.judge(got, got["restore_at"])["restore_check"]
        assert answer["state"] == "ok" and says in answer["text"]
    with pytest.raises(SystemExit):  # a check of any other folder, or of counts only, is no record
        rv.main(["--backup", str(tmp_path), "--record"])


def test_the_launch_run_takes_the_restore_from_its_record_and_not_from_what_is_typed(tmp_path, monkeypatch):
    from brain_nexus.agents.central_brain import b6f_pipeline as W25
    from brain_nexus.core.guardian import backups as B

    typed = [{"drill_id": "said", "kind": "backup_restore", "result": "PASS"}, {"drill_id": "alert", "kind": "alert", "result": "PASS"}]
    monkeypatch.setattr(W25, "_val", lambda ctx, key, default=None: ctx.get(key, default))

    def drills() -> dict[str, str]:
        got = W25.w25_step_inputs(3, {"w25_restore": {"drill": W25.restore_drill()}}, {"drills": typed}, {}, "", {}, None)["drills"]
        return {x["kind"]: x["result"] for x in got} | {"n": len(got)}

    monkeypatch.delenv(B.METRICS_ENV, raising=False)
    monkeypatch.setenv(B.DIR_ENV, str(tmp_path))
    assert W25.restore_drill() is None and drills()["n"] == 2  # no record here: only what a person stated
    rv = restore_script()
    rv.write_record(tmp_path, "20261227T010000Z", 0.0, verified=False, problems=["the restored database has no tables"])
    assert drills() == {"backup_restore": "FAIL", "alert": "PASS", "n": 2}
    for f in (tmp_path / "restore_checks").iterdir():
        f.unlink()
    good = rv.write_record(tmp_path, "20261227T010000Z", 0.0, verified=True, problems=[])
    assert drills()["backup_restore"] == "PASS" and good.stem in W25.restore_drill()["ref"]
    assert W25.restore_drill(datetime.now(timezone.utc) + timedelta(days=9))["result"] == "NOT_RUN"  # too old to count
