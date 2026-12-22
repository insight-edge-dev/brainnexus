"""In-memory mock of the loopback WhatsApp gateway (Mission 39 lane WA; synthetic; no network, no library).

Implements the same contract and refusal order as ``apps/whatsapp-gateway/src/gateway.ts`` (kill switch -> tenant
account -> enforcement block -> lease fence -> connected engine -> capability/policy -> idempotency + content hash ->
send), with knobs for tests: ``pair()`` simulates the QR scan, ``next_send`` / ``next_lookup`` script outcomes,
``signal()`` simulates an engine enforcement signal. The capability statuses come from ``capability_matrix.json``
(a copy of the gateway matrix; a gateway test fails if the two drift). Every receipt is ``synthetic: true``.
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from brain_nexus.publishing.whatsapp.transport import GatewayCallError

MATRIX: list[dict[str, Any]] = json.loads((Path(__file__).with_name("capability_matrix.json")).read_text("utf-8"))[
    "items"]
BLOCKING = frozenset({"ENFORCEMENT_BANNED", "ENFORCEMENT_RESTRICTED", "ENFORCEMENT_TOS_BLOCK", "RATE_LIMITED"})


def capability(engine: str, dtype: str, op: str) -> dict[str, Any]:
    return next(c for c in MATRIX if c["engine"] == engine and c["destination_type"] == dtype and c["operation"] == op)


def content_sha(dest: dict[str, Any], kind: str, text: str | None, media: dict[str, Any] | None) -> str:
    canon = json.dumps({"d": dest["id"], "t": dest["type"], "k": kind, "x": text,
                        "m": media.get("sha256") if media else None, "c": (media or {}).get("caption")},
                       separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MockGatewayTransport:
    name = "mock"
    synthetic = True

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.boot_id = str(uuid.uuid4())
        self.accounts: dict[tuple[str, str], dict[str, Any]] = {}
        self.fences: dict[tuple[str, str], dict[str, Any]] = {}
        self.kill_global = False
        self.kill_accounts: set[tuple[str, str]] = set()
        self.blocks: dict[tuple[str, str], dict[str, Any]] = {}
        self.ledger: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.outbox: list[dict[str, Any]] = []
        self.next_send: list[dict[str, Any]] = []
        self.next_lookup: list[dict[str, Any]] = []
        self.unreachable = False
        self.sent: list[dict[str, Any]] = []  # what a (fake) engine "delivered"
        self.calls: list[str] = []

    # ---- knobs ---------------------------------------------------------------------------------------------
    def pair(self, tenant: str, account: str) -> None:
        a = self.accounts[(tenant, account)]
        a.update(state="connected", qr=None)
        self._audit("connection.state", tenant, account, a["engine"], "CONNECTED")

    def signal(self, tenant: str, account: str, code: str) -> None:
        a = self.accounts[(tenant, account)]
        if code in BLOCKING:
            self.blocks[(tenant, account)] = {"code": code, "at": _now()}
            self._audit("enforcement.blocked", tenant, account, a["engine"], code, {"all_engines": True})

    # ---- helpers -------------------------------------------------------------------------------------------
    def _audit(self, typ: str, tenant: str | None, account: str | None, engine: str | None, code: str,
               detail: dict[str, Any] | None = None) -> None:
        self.outbox.append({"seq": len(self.outbox) + 1, "at": _now(), "type": typ, "tenant_id": tenant,
                            "account_id": account, "engine": engine, "code": code, "detail": detail or {}})

    def _acct(self, b: dict[str, Any]) -> dict[str, Any]:
        a = self.accounts.get((b.get("tenant_id"), b.get("account_id")))  # type: ignore[arg-type]
        if a is None:
            raise GatewayCallError(404, "ACCOUNT_NOT_FOUND")
        return a

    def _view(self, a: dict[str, Any]) -> dict[str, Any]:
        k = (a["tenant_id"], a["account_id"])
        return {"tenant_id": k[0], "account_id": k[1], "engine": a["engine"], "state": a["state"],
                "test_account": a["test_account"], "healthy": a["state"] == "connected", "restarts": 0,
                "last_error": None, "qr_available": a["state"] == "qr_pending",
                "kill_switch": "KILL_SWITCH_GLOBAL" if self.kill_global else
                ("KILL_SWITCH_ACCOUNT" if k in self.kill_accounts else None),
                "blocked": (self.blocks.get(k) or {}).get("code"), "fence": self.fences.get(k), "synthetic": True}

    def _killed(self, k: tuple[str, str]) -> str | None:
        return "KILL_SWITCH_GLOBAL" if self.kill_global else ("KILL_SWITCH_ACCOUNT" if k in self.kill_accounts
                                                              else None)

    # ---- contract ------------------------------------------------------------------------------------------
    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        b = body or {}
        with self._lock:
            self.calls.append(path)
            if self.unreachable:
                from brain_nexus.publishing.whatsapp.transport import GatewayUnavailable

                raise GatewayUnavailable("mock gateway unreachable")
            route = path.split("?")[0]
            fn = getattr(self, "_r_" + route.strip("/").replace("v1/", "").replace("/", "_"), None)
            if fn is None:
                raise GatewayCallError(404, "NOT_FOUND")
            return fn(b) if not route.startswith("/v1/audit") else fn(path)

    def _r_health(self, b: dict[str, Any]) -> dict[str, Any]:
        return {"status": "KILLED" if self.kill_global else "OK", "kill_switch_global": self.kill_global,
                "engines": [{"engine": "baileys", "synthetic": True}, {"engine": "wwebjs", "synthetic": True}],
                "accounts": len(self.accounts), "fail_closed": None}

    def _r_lease_observe(self, b: dict[str, Any]) -> dict[str, Any]:
        k = (b["tenant_id"], b["account_id"])
        cur = self.fences.get(k)
        if cur and b["fence"] < cur["fence"]:
            raise GatewayCallError(409, "FENCE_STALE", details={"current": cur["fence"]})
        if cur and b["fence"] == cur["fence"] and cur["engine"] != b["engine"]:
            raise GatewayCallError(409, "FENCE_CONFLICT")
        self.fences[k] = {"engine": b["engine"], "fence": b["fence"], "observed_at": _now()}
        self._audit("lease.observed", *k, b["engine"], "LEASE_OBSERVED", {"fence": b["fence"]})
        return self.fences[k]

    def _r_accounts_connect(self, b: dict[str, Any]) -> dict[str, Any]:
        k = (b["tenant_id"], b["account_id"])
        if (why := self._killed(k)):
            raise GatewayCallError(423, why)
        if k in self.blocks:
            raise GatewayCallError(423, "ACCOUNT_BLOCKED", details={"signal": self.blocks[k]["code"]})
        f = self.fences.get(k)
        if not f or f["engine"] != b["engine"]:
            raise GatewayCallError(409, "LEASE_NOT_HELD")
        a = self.accounts.get(k)
        if a and a["state"] != "revoked" and a["engine"] == b["engine"] and a["state"] != "disconnected":
            return self._view(a)
        if a and a["state"] != "revoked":
            a.update(engine=b["engine"], state="connected" if a.get("paired") else "qr_pending",
                     qr=None if a.get("paired") else f"SYNTHETIC-QR-{uuid.uuid4()}")
        else:
            a = {"tenant_id": k[0], "account_id": k[1], "engine": b["engine"], "state": "qr_pending",
                 "test_account": b.get("test_account") is True, "qr": f"SYNTHETIC-QR-{uuid.uuid4()}", "sends": []}
            self.accounts[k] = a
            self._audit("connection.created", *k, b["engine"], "INIT")
        self._audit("connection.state", *k, a["engine"], a["state"].upper())
        return self._view(a)

    def _r_accounts_qr(self, b: dict[str, Any]) -> dict[str, Any]:
        a = self._acct(b)
        if a["state"] != "qr_pending" or not a.get("qr"):
            raise GatewayCallError(409, "QR_NOT_AVAILABLE")
        self._audit("qr.issued", a["tenant_id"], a["account_id"], a["engine"], "QR_ISSUED")
        return {"qr": a["qr"], "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=60)).isoformat()}

    def _r_accounts_status(self, b: dict[str, Any]) -> dict[str, Any]:
        return self._view(self._acct(b))

    def _r_accounts_capabilities(self, b: dict[str, Any]) -> dict[str, Any]:
        engine = self._acct(b)["engine"] if b.get("account_id") else b.get("engine")
        return {"items": [c for c in MATRIX if c["engine"] == engine]}

    def _r_accounts_destinations(self, b: dict[str, Any]) -> dict[str, Any]:
        a = self._acct(b)
        if a["state"] != "connected":
            raise GatewayCallError(409, "NOT_CONNECTED")
        return {"items": [{"id": "120363000000000001@newsletter", "type": "channel", "name": "Synthetic channel",
                           "can_post": True}] if a["engine"] == "wwebjs" else []}

    def _r_accounts_disconnect(self, b: dict[str, Any]) -> dict[str, Any]:
        a = self._acct(b)
        if a["state"] != "revoked":
            a["paired"] = a["state"] == "connected" or a.get("paired", False)
            a["state"] = "disconnected"
        return self._view(a)

    def _r_accounts_revoke(self, b: dict[str, Any]) -> dict[str, Any]:
        a = self._acct(b)
        a.update(state="revoked", qr=None, paired=False)
        self._audit("session.deleted", a["tenant_id"], a["account_id"], a["engine"], "SESSION_FILES_DELETED")
        return self._view(a)

    def _r_kill(self, b: dict[str, Any]) -> dict[str, Any]:
        if b.get("scope") == "global":
            self.kill_global = bool(b["engaged"])
        else:
            k = (b["tenant_id"], b["account_id"])
            (self.kill_accounts.add if b["engaged"] else self.kill_accounts.discard)(k)
            self._audit("kill_switch.account", *k, None, "ENGAGED" if b["engaged"] else "RELEASED")
        return {"global": self.kill_global, "scope": b.get("scope"), "engaged": b["engaged"]}

    def _r_enforcement_clear(self, b: dict[str, Any]) -> dict[str, Any]:
        prior = self.blocks.pop((b["tenant_id"], b["account_id"]), None)
        self._audit("enforcement.cleared", b["tenant_id"], b["account_id"], None, "BLOCK_CLEARED")
        return {"cleared": prior is not None}

    def _r_send(self, b: dict[str, Any]) -> dict[str, Any]:
        k = (b.get("tenant_id"), b.get("account_id"))
        if (why := self._killed(k)):  # type: ignore[arg-type]
            raise GatewayCallError(423, why)
        a = self._acct(b)
        if k in self.blocks:
            raise GatewayCallError(423, "ACCOUNT_BLOCKED", details={"signal": self.blocks[k]["code"]})  # type: ignore[index]
        f = self.fences.get(k)  # type: ignore[arg-type]
        if not f or b["engine"] != f["engine"] or b["fence"] != f["fence"]:
            raise GatewayCallError(409, "FENCE_STALE" if f and b["fence"] < f["fence"] else "FENCE_MISMATCH")
        if a["engine"] != b["engine"] or a["state"] != "connected":
            raise GatewayCallError(409, "NOT_CONNECTED")
        d = b["destination"]
        cap = capability(a["engine"], d["type"], "send_media" if b["kind"] == "media" else "send_text")
        if cap["policy"] == "REFUSED_BY_POLICY":
            raise GatewayCallError(403, "DESTINATION_REFUSED_BY_POLICY")
        if cap["status"] == "UNSUPPORTED":
            raise GatewayCallError(422, "UNSUPPORTED_DESTINATION")
        if cap["status"] == "UNVERIFIED" and not a["test_account"]:
            raise GatewayCallError(403, "UNVERIFIED_REQUIRES_TEST_ACCOUNT")
        media = b.get("media")
        if media:
            import base64

            if hashlib.sha256(base64.b64decode(media["data_b64"])).hexdigest() != media["sha256"]:
                raise GatewayCallError(422, "MEDIA_HASH_MISMATCH")
        csha = content_sha(d, b["kind"], b.get("text"), media)
        lk = (k[0], k[1], b["idempotency_key"])
        prior = self.ledger.get(lk)  # type: ignore[arg-type]
        if prior:
            if prior["content_sha256"] != csha:
                raise GatewayCallError(409, "IDEMPOTENCY_CONFLICT")
            return {"receipt": {x: v for x, v in prior.items() if x != "superseded_by"}, "duplicate": True}
        for r in self.ledger.values():
            if (r["tenant_id"], r["account_id"]) != k or r["destination_id"] != d["id"] or \
                    r["content_sha256"] != csha or r.get("superseded_by"):
                continue
            if r["status"] == "SENT":
                raise GatewayCallError(409, "DUPLICATE_CONTENT", details={"idempotency_key": r["idempotency_key"],
                                                                          "message_id": r["message_id"]})
            if r["status"] == "AMBIGUOUS":
                if b.get("supersedes") != r["idempotency_key"] or not b.get("resolution"):
                    raise GatewayCallError(409, "AMBIGUOUS_UNRESOLVED", details={"idempotency_key": r["idempotency_key"]})
                r["superseded_by"] = b["idempotency_key"]
                self._audit("send.superseded", *k, a["engine"], b["resolution"])  # type: ignore[arg-type]
        res = self.next_send.pop(0) if self.next_send else {"outcome": "SENT"}
        mid = res.get("message_id", f"mock-{uuid.uuid4()}" if res["outcome"] != "FAILED" else None)
        rec = {"receipt_id": str(uuid.uuid4()), "engine": a["engine"], "tenant_id": k[0], "account_id": k[1],
               "destination_id": d["id"], "destination_type": d["type"], "idempotency_key": b["idempotency_key"],
               "content_sha256": csha, "status": res["outcome"],
               "message_id": None if res["outcome"] == "AMBIGUOUS" and "message_id" not in res else mid,
               "server_ack": res["outcome"] == "SENT", "code": res.get("code", "OK"), "fence": b["fence"],
               "sent_at": _now(), "synthetic": True, "superseded_by": None}
        self.ledger[lk] = rec  # type: ignore[index]
        if res.get("signal"):
            self.signal(k[0], k[1], res["signal"])  # type: ignore[arg-type]
        if res["outcome"] != "FAILED":
            self.sent.append({"key": b["idempotency_key"], "destination": d["id"], "text": b.get("text"),
                              "media_sha256": (media or {}).get("sha256")})
        self._audit(f"send.{res['outcome'].lower()}", k[0], k[1], a["engine"], rec["code"])  # type: ignore[arg-type]
        return {"receipt": {x: v for x, v in rec.items() if x != "superseded_by"}, "duplicate": False}

    def _r_reconcile(self, b: dict[str, Any]) -> dict[str, Any]:
        a = self._acct(b)
        r = self.ledger.get((a["tenant_id"], a["account_id"], b["idempotency_key"]))
        if r is None:
            return {"found": False, "code": "NEVER_SENT", "receipt": None}
        view = {x: v for x, v in r.items() if x != "superseded_by"}
        if r["status"] == "SENT":
            return {"found": True, "code": "ALREADY_SENT", "receipt": view}
        if r["status"] == "FAILED":
            return {"found": False, "code": "RECORDED_FAILED", "receipt": view}
        if a["state"] != "connected":
            return {"found": None, "code": "ENGINE_UNAVAILABLE_FOR_LOOKUP", "receipt": view}
        lk = self.next_lookup.pop(0) if self.next_lookup else {"found": None, "code": "MOCK_UNKNOWN"}
        if lk["found"] is True:
            r.update(status="SENT", message_id=lk.get("message_id") or r["message_id"] or f"mock-{uuid.uuid4()}",
                     code="RECONCILED_SENT")
        elif lk["found"] is False:
            r.update(status="FAILED", code="RECONCILED_ABSENT")
        view = {x: v for x, v in r.items() if x != "superseded_by"}
        return {"found": lk["found"], "code": r["code"] if lk["found"] is not None else f"UNRESOLVED:{lk['code']}",
                "receipt": view}

    def _r_audit_outbox(self, path: str) -> dict[str, Any]:
        after = int(path.split("after=")[1].split("&")[0]) if "after=" in path else 0
        return {"boot_id": self.boot_id, "events": [e for e in self.outbox if e["seq"] > after][:500],
                "last_seq": len(self.outbox)}


__all__ = ["MockGatewayTransport", "MATRIX", "capability", "content_sha"]
