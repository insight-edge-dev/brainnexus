"""Sandboxed, bounded parser for fetched external content (M38 lane I; QA501-Q08-03, T07; sandbox, pre-T00).

Input: the raw bytes ``egress.EgressFetcher`` returned (never trusted). Output: a ``ParsedDocument`` (plain text,
title, link strings, optional JSON data, counts, injection flags) that goes ONLY to the untrusted-input quarantine
(``quarantine_document`` -> ``MemoryIntelligence.ingest(trusted=False)``: stored ``quarantined``, never a retrieval
candidate, never knowledge). Nothing here fetches, follows links, executes scripts or resolves entities.

Isolation: by default the parse runs in a separate Python process (``-I -S``: isolated mode, no site, empty
environment), loaded from this file by path (stdlib only at module level), with a wall-clock timeout and, on POSIX,
CPU / address-space / file-descriptor limits. A crash, hang or memory blow-up kills the child, never the backend.
Windows has no rlimits: there the timeout and the input/output caps bound it (see the M38 doc).

Formats and bounds (``ParseLimits``):
* JSON: nesting depth pre-scanned on the raw bytes BEFORE ``json.loads`` (no recursion blow-up); node count; no
  NaN/Infinity; Python's int digit limit applies; duplicate keys refused.
* XML: expat with any DOCTYPE refused (no DTD -> no entity expansion, billion laughs or XXE), entity declarations
  and external entity references refused, parameter-entity parsing off; depth and node caps.
* HTML: stdlib ``HTMLParser``; script/style/template/iframe/object/embed/svg/math/noscript content dropped; links are
  recorded as strings only (never fetched); node cap; text cap.
* text: decoded with an allowlisted charset (unknown -> UTF-8 with replacement); control characters stripped.
"""

from __future__ import annotations

import base64
import codecs
import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from typing import Any
from xml.parsers import expat

KINDS = ("json", "xml", "html", "text")
_TYPE_KIND = {"application/json": "json", "application/xml": "xml", "text/xml": "xml", "text/html": "html",
              "application/xhtml+xml": "html", "text/plain": "text"}
_CHARSETS = {"utf-8", "utf-8-sig", "us-ascii", "ascii", "iso-8859-1", "latin-1", "latin1", "windows-1252", "cp1252",
             "utf-16", "utf-16-le", "utf-16-be"}
_DROP_TAGS = frozenset({"script", "style", "template", "iframe", "object", "embed", "svg", "math", "noscript",
                        "head"})
_VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source",
                   "track", "wbr"})
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_HIDDEN = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")


class ParseRefused(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


@dataclass(frozen=True)
class ParseLimits:
    max_input_bytes: int = 2 * 1024 * 1024
    max_depth: int = 64
    max_nodes: int = 50_000
    max_text_chars: int = 200_000
    max_links: int = 200
    timeout_s: float = 5.0
    max_memory_mb: int = 256  # POSIX child only


@dataclass
class ParsedDocument:
    kind: str
    text: str
    title: str | None
    links: list[str]
    data: Any
    nodes: int
    depth: int
    truncated: bool
    content_sha256: str
    hidden_unicode: bool = False
    injection_flags: list[str] = field(default_factory=list)
    isolation: str = "subprocess"
    trusted: bool = False  # always false: fetched content is untrusted input

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---- decoding -------------------------------------------------------------------------------------------------------
def _decode(data: bytes, charset: str | None) -> str:
    cs = (charset or "").strip().lower()
    if data.startswith(codecs.BOM_UTF8):
        cs = "utf-8-sig"
    elif data[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):
        cs = "utf-16"
    if cs not in _CHARSETS:
        cs = "utf-8"
    return data.decode(cs, errors="replace")


def _clean(s: str) -> str:
    return _CTRL.sub("", s)


# ---- JSON -----------------------------------------------------------------------------------------------------------
def json_depth(raw: str, limit: int) -> int:
    """Max nesting depth of a JSON text, scanned without recursion. Raises once ``limit`` is exceeded."""
    depth = best = 0
    in_str = esc = False
    for ch in raw:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "[{":
            depth += 1
            if depth > limit:
                raise ParseRefused("DEPTH_EXCEEDED", f"JSON nesting deeper than {limit}")
            best = max(best, depth)
        elif ch in "]}":
            depth -= 1
    return best


def _parse_json(text: str, lim: ParseLimits) -> tuple[Any, str, int, int, bool]:
    depth = json_depth(text, lim.max_depth)
    nodes = 0

    def pairs(kv: list[tuple[str, Any]]) -> dict[str, Any]:
        nonlocal nodes
        nodes += len(kv) + 1
        if nodes > lim.max_nodes:
            raise ParseRefused("TOO_MANY_NODES", f"more than {lim.max_nodes} JSON nodes")
        d: dict[str, Any] = {}
        for k, v in kv:
            if k in d:
                raise ParseRefused("DUPLICATE_KEY", "duplicate JSON object key")
            d[k] = v
        return d

    def no_constant(name: str) -> Any:
        raise ParseRefused("JSON_CONSTANT", f"{name} is not allowed")

    try:
        data = json.loads(text, object_pairs_hook=pairs, parse_constant=no_constant)
    except ParseRefused:
        raise
    except (ValueError, RecursionError) as e:
        raise ParseRefused("JSON_INVALID", type(e).__name__) from None
    out: list[str] = []
    size, truncated = 0, False
    stack = [data]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            stack.extend(reversed(list(o.values())))
        elif isinstance(o, list):
            nodes += len(o)
            if nodes > lim.max_nodes:
                raise ParseRefused("TOO_MANY_NODES", f"more than {lim.max_nodes} JSON nodes")
            stack.extend(reversed(o))
        elif isinstance(o, str) and o.strip():
            if size + len(o) > lim.max_text_chars:
                truncated = True
                break
            out.append(_clean(o))
            size += len(o)
    return data, "\n".join(out), nodes, depth, truncated


# ---- XML ------------------------------------------------------------------------------------------------------------
def _parse_xml(data: bytes, lim: ParseLimits) -> tuple[str, int, int, bool, str | None]:
    p = expat.ParserCreate()
    p.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    state = {"depth": 0, "max": 0, "nodes": 0, "size": 0, "truncated": False, "title": None, "in_title": False}
    parts: list[str] = []

    def refuse(code: str, msg: str):
        def h(*_a: Any) -> Any:
            raise ParseRefused(code, msg)
        return h

    p.StartDoctypeDeclHandler = refuse("DTD_REFUSED", "XML DOCTYPE/DTD is refused (no entity expansion, no XXE)")
    p.EntityDeclHandler = refuse("ENTITY_REFUSED", "XML entity declarations are refused")
    p.UnparsedEntityDeclHandler = refuse("ENTITY_REFUSED", "XML entity declarations are refused")
    p.ExternalEntityRefHandler = refuse("XXE_REFUSED", "external entities are refused")
    p.NotationDeclHandler = refuse("DTD_REFUSED", "XML notation declarations are refused")

    def start(name: str, _attrs: dict[str, str]) -> None:
        state["depth"] += 1
        state["nodes"] += 1
        state["max"] = max(state["max"], state["depth"])
        if state["depth"] > lim.max_depth:
            raise ParseRefused("DEPTH_EXCEEDED", f"XML nesting deeper than {lim.max_depth}")
        if state["nodes"] > lim.max_nodes:
            raise ParseRefused("TOO_MANY_NODES", f"more than {lim.max_nodes} XML elements")
        state["in_title"] = name.lower().rsplit(":", 1)[-1] == "title" and state["title"] is None

    def end(_name: str) -> None:
        state["depth"] -= 1
        state["in_title"] = False

    def chars(s: str) -> None:
        if state["in_title"]:
            state["title"] = _clean(s.strip())[:300] or None
        if state["size"] + len(s) > lim.max_text_chars:
            state["truncated"] = True
            return
        parts.append(s)
        state["size"] += len(s)

    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, end, chars
    try:
        p.Parse(data, True)
    except ParseRefused:
        raise
    except expat.ExpatError as e:
        raise ParseRefused("XML_INVALID", expat.ErrorString(e.code)) from None
    text = re.sub(r"\s+\n", "\n", _clean("".join(parts))).strip()
    return text, state["nodes"], state["max"], state["truncated"], state["title"]


# ---- HTML -----------------------------------------------------------------------------------------------------------
class _Html(HTMLParser):
    def __init__(self, lim: ParseLimits):
        super().__init__(convert_charrefs=True)
        self.lim, self.parts, self.links = lim, [], []
        self.stack: list[str] = []
        self.drop = 0
        self.nodes = self.max_depth = self.size = 0
        self.truncated = False
        self.title: str | None = None
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.nodes += 1
        if self.nodes > self.lim.max_nodes:
            raise ParseRefused("TOO_MANY_NODES", f"more than {self.lim.max_nodes} HTML elements")
        if tag == "title" and self.title is None:
            self._in_title = True
        if tag in _DROP_TAGS:
            self.drop += 1
        if tag == "a" and len(self.links) < self.lim.max_links:
            href = next((v for k, v in attrs if k == "href" and v), None)
            if href and re.match(r"^https?://", href.strip(), re.IGNORECASE) and len(href) <= 2048:
                self.links.append(href.strip())  # recorded as data; never fetched
        if tag not in _VOID:
            if len(self.stack) >= self.lim.max_depth:
                raise ParseRefused("DEPTH_EXCEEDED", f"HTML nesting deeper than {self.lim.max_depth}")
            self.stack.append(tag)
            self.max_depth = max(self.max_depth, len(self.stack))

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if tag in self.stack:
            while self.stack:
                t = self.stack.pop()
                if t in _DROP_TAGS:
                    self.drop = max(0, self.drop - 1)
                if t == tag:
                    break

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title = (_clean(data).strip()[:300] or None) if self.title is None else self.title
            return
        if self.drop:
            return
        if self.size + len(data) > self.lim.max_text_chars:
            self.truncated = True
            return
        self.parts.append(data)
        self.size += len(data)


def _parse_html(text: str, lim: ParseLimits) -> tuple[str, list[str], int, int, bool, str | None]:
    h = _Html(lim)
    h.feed(text)
    h.close()
    out = re.sub(r"[ \t\r\f\v]+", " ", _clean(" ".join(h.parts)))
    out = re.sub(r"\s*\n\s*", "\n", out).strip()
    return out, h.links, h.nodes, h.max_depth, h.truncated, h.title


# ---- inline (in-process) parse ---------------------------------------------------------------------------------------
def parse_inline(data: bytes, content_type: str, charset: str | None = None,
                 limits: ParseLimits = ParseLimits()) -> dict[str, Any]:
    """The bounded parse itself (runs inside the child process by default). JSON-safe dict."""
    if len(data) > limits.max_input_bytes:
        raise ParseRefused("INPUT_TOO_LARGE", f"input exceeds {limits.max_input_bytes} bytes")
    kind = _TYPE_KIND.get((content_type or "").split(";", 1)[0].strip().lower())
    if kind is None:
        raise ParseRefused("CONTENT_TYPE_REFUSED", "unsupported content type")
    sha = hashlib.sha256(data).hexdigest()
    title, links, parsed = None, [], None
    if kind == "xml":
        text, nodes, depth, truncated, title = _parse_xml(data, limits)
    else:
        decoded = _decode(data, charset)
        if kind == "json":
            parsed, text, nodes, depth, truncated = _parse_json(decoded, limits)
        elif kind == "html":
            text, links, nodes, depth, truncated, title = _parse_html(decoded, limits)
        else:
            text = _clean(decoded)
            truncated = len(text) > limits.max_text_chars
            text, nodes, depth = text[: limits.max_text_chars], 1, 0
    hidden = bool(_HIDDEN.search(text) or (title and _HIDDEN.search(title)))
    text = _HIDDEN.sub("", text)
    return {"kind": kind, "text": text, "title": title, "links": links, "data": parsed, "nodes": nodes,
            "depth": depth, "truncated": truncated, "content_sha256": sha, "hidden_unicode": hidden}


# ---- subprocess isolation --------------------------------------------------------------------------------------------
_BOOT = ("import importlib.util, sys\n"
         "spec = importlib.util.spec_from_file_location('bn_safe_parse_child', sys.argv[1])\n"
         "m = importlib.util.module_from_spec(spec); sys.modules['bn_safe_parse_child'] = m\n"
         "spec.loader.exec_module(m); m._child_main()\n")


def _child_limits(lim: ParseLimits) -> None:  # pragma: no cover - POSIX only, runs in the child
    import resource
    mem = lim.max_memory_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
    cpu = max(1, int(lim.timeout_s) + 1)
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    resource.setrlimit(resource.RLIMIT_NOFILE, (16, 16))


def _child_main() -> None:
    req = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    lim = ParseLimits(**req["limits"])
    if os.name == "posix":
        _child_limits(lim)
    try:
        out = {"ok": True, "doc": parse_inline(base64.b64decode(req["data"]), req["content_type"], req["charset"], lim)}
    except ParseRefused as e:
        out = {"ok": False, "code": e.code, "message": e.message}
    except MemoryError:
        out = {"ok": False, "code": "MEMORY_EXCEEDED", "message": "parser memory limit"}
    except RecursionError:
        out = {"ok": False, "code": "DEPTH_EXCEEDED", "message": "recursion limit"}
    sys.stdout.write(json.dumps(out))
    sys.stdout.flush()


def _run_child(data: bytes, content_type: str, charset: str | None, lim: ParseLimits) -> dict[str, Any]:
    env = {"SYSTEMROOT": os.environ["SYSTEMROOT"]} if os.name == "nt" and "SYSTEMROOT" in os.environ else {}
    payload = json.dumps({"data": base64.b64encode(data).decode("ascii"), "content_type": content_type,
                          "charset": charset, "limits": asdict(lim)}).encode("utf-8")
    try:
        r = subprocess.run([sys.executable, "-I", "-S", "-c", _BOOT, os.path.abspath(__file__)], input=payload,
                           capture_output=True, timeout=lim.timeout_s, env=env, check=False)
    except subprocess.TimeoutExpired:
        raise ParseRefused("PARSE_TIMEOUT", f"parser exceeded {lim.timeout_s} s and was killed") from None
    if r.returncode != 0 or not r.stdout:
        raise ParseRefused("PARSER_CRASHED", f"parser process exited with {r.returncode}")
    if len(r.stdout) > lim.max_input_bytes * 8 + 1_000_000:
        raise ParseRefused("OUTPUT_TOO_LARGE", "parser output exceeds the cap")
    out = json.loads(r.stdout.decode("utf-8"))
    if not out.get("ok"):
        raise ParseRefused(out.get("code", "PARSE_FAILED"), out.get("message", ""))
    return out["doc"]


def injection_flags(text: str) -> list[str]:
    """Prompt-injection markers from the existing detector (``agents.central_brain.intent.INJECTION_MARKERS``)."""
    from brain_nexus.agents.central_brain.intent import INJECTION_MARKERS

    low = text.lower()
    return [p for p in INJECTION_MARKERS if re.search(p, low)]


def parse(data: bytes, content_type: str, charset: str | None = None, *, limits: ParseLimits = ParseLimits(),
          isolation: str = "subprocess") -> ParsedDocument:
    """Bounded parse; ``isolation='subprocess'`` (default) or ``'inline'`` (same bounds, no process boundary)."""
    if isolation not in ("subprocess", "inline"):
        raise ValueError("isolation must be subprocess or inline")
    if len(data) > limits.max_input_bytes:
        raise ParseRefused("INPUT_TOO_LARGE", f"input exceeds {limits.max_input_bytes} bytes")
    d = (_run_child(data, content_type, charset, limits) if isolation == "subprocess"
         else parse_inline(data, content_type, charset, limits))
    flags = injection_flags(f"{d.get('title') or ''}\n{d['text']}")
    return ParsedDocument(kind=d["kind"], text=d["text"], title=d["title"], links=list(d["links"]), data=d["data"],
                          nodes=int(d["nodes"]), depth=int(d["depth"]), truncated=bool(d["truncated"]),
                          content_sha256=d["content_sha256"], hidden_unicode=bool(d["hidden_unicode"]),
                          injection_flags=flags, isolation=isolation)


# ---- quarantine (the only destination) ------------------------------------------------------------------------------
def quarantine_document(mi: Any, p: Any, brand_id: str, doc: ParsedDocument, *, connector_id: str, host: str,
                        correlation_id: str, domain: str = "general") -> Any:
    """Store a parsed document in the untrusted-input quarantine: ``trusted=False`` is fixed here (no parameter can
    make fetched content trusted), origin ``system`` (not a human approval), source kind ``import``. Tags carry the
    connector, and ``injection_flagged`` / ``hidden_unicode`` when the detector fired. Returns the IngestResult, or
    None when the document has no text. Promotion out of quarantine needs a separate human review path (none here)."""
    body = "\n".join(x for x in (doc.title, doc.text) if x).strip()
    if not body:
        return None
    tags = ["external", "quarantined", f"connector_{re.sub(r'[^a-z0-9_]', '_', connector_id.lower())[:40]}"]
    if doc.injection_flags:
        tags.append("injection_flagged")
    if doc.hidden_unicode:
        tags.append("hidden_unicode")
    ref = f"egress:{connector_id}:{host}#sha256={doc.content_sha256[:16]};corr={correlation_id}"[:300]
    return mi.ingest(p, brand_id, body, source_kind="import", source_ref=ref, origin="system", domain=domain,
                     trusted=False, tags=tuple(tags), synthetic=True)


def fetch_and_quarantine(fetcher: Any, mi: Any, p: Any, brand_id: str, connector_id: str, url: str, *,
                         correlation_id: str | None = None, limits: ParseLimits = ParseLimits()) -> dict[str, Any]:
    """Egress-validated fetch -> sandboxed parse -> quarantine. Returns ids, flags and the fetch record."""
    res = fetcher.fetch(connector_id, url, brand_id=brand_id, correlation_id=correlation_id)
    doc = parse(res.body, res.content_type, res.charset, limits=limits)
    ing = quarantine_document(mi, p, brand_id, doc, connector_id=connector_id, host=res.url_host,
                              correlation_id=res.record.correlation_id)
    return {"record": res.record.as_dict(), "kind": doc.kind, "injection_flags": doc.injection_flags,
            "hidden_unicode": doc.hidden_unicode, "truncated": doc.truncated,
            "chunk_ids": [str(c) for c in (ing.chunk_ids if ing else [])], "trust": "quarantined"}


__all__ = ["ParseLimits", "ParseRefused", "ParsedDocument", "fetch_and_quarantine", "injection_flags", "json_depth",
           "parse", "parse_inline", "quarantine_document"]
