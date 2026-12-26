#!/usr/bin/env python3
"""Mission 43: RC4 requirement -> interface mapping (sandbox, pre-T00; AI-run, not gate evidence).

It adds the interface columns to the existing requirement status, it does not keep a second list of requirements:

    apps/backend/.venv/Scripts/python tools/sandbox/rc4_interface_map.py            # write
    apps/backend/.venv/Scripts/python tools/sandbox/rc4_interface_map.py --check    # stale -> exit 1
    apps/backend/.venv/Scripts/python tools/sandbox/rc4_interface_map.py --gaps     # what has no interface

Rows, status, source paths, tests and open dependencies come from docs/sandbox/RC4_REQUIREMENTS_STATUS_M38.csv
(tools/sandbox/rc4_requirements_m38.py). Everything else is scanned, never typed in by hand:

* routes: the running application's own route table (module, method, path, who may call it);
* execution state: ``agents/central_brain/execution_audit.py`` over the registry and the real router;
* pages: every ``app/**/page.tsx``, the components it imports and the API calls they make;
* audience: the portal navigation (apps/frontend/src/lib/portal.ts).

A route is linked to a requirement by one of these rules, and the ``link_rule`` column names it: ``typed`` (a typed
endpoint runs the capability), ``own`` (the row's source file is the router), ``workflow`` (the router declares the
row's workflow), ``imports`` (the router imports the row's source module), ``brain`` (the Central Brain plans it: started
or read as an execution; the router that
starts its workflow). Only when none of these holds: ``via`` (the router imports it through one other module),
``engine`` (part of the engine behind every execution) or ``every`` (used by every endpoint). A link says "this
interface leads to that code"; it is not a proof of acceptance. ``interface`` sums it up: ``page`` (a page can start or
change something there), ``page, read only``, ``api only``,
``cross-cutting`` or ``internal`` (no route leads to it, e.g. a contract, a migration or a deployment file). IDs only:
no specification text. Output: docs/sandbox/RC4_INTERFACE_MAP.csv (deterministic: no clock, no network, no database).
"""

from __future__ import annotations

import argparse
import ast
import csv
import inspect
import io
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "apps/backend/src"
FE = ROOT / "apps/frontend"
STATUS_CSV = ROOT / "docs/sandbox/RC4_REQUIREMENTS_STATUS_M38.csv"
SNAPSHOT = ROOT / "docs/sandbox/RC4_INTERFACE_MAP.csv"
BRAIN = "POST /sandbox/v1/brain/executions"
BRAIN_VIEW = ("GET /sandbox/v1/brain/executions/{execution_id}", "GET /sandbox/v1/brain-monitor/executions/{execution_id}")
BRAIN_STARTS = {"W08", "W09", "W10", "W12"}  # the workflows an objective selects; the others have a typed endpoint
ENGINE = "brain_nexus.agents.central_brain.service"
RULES = ("typed", "own", "workflow", "brain", "imports", "via", "engine")  # most specific first
# modules every router touches: importing them says nothing about a requirement
HUBS = {"brain_nexus.app", "brain_nexus.sandbox.service", "brain_nexus.sandbox.models", "brain_nexus.core.authz",
        "brain_nexus.core.contracts", "brain_nexus.core.audit", "brain_nexus.infra.db", "brain_nexus.config.settings"}
FIELDS = ("item_id", "item_type", "status", "interface", "backend", "workflow_agent", "api", "link_rule", "super_admin_pages",
          "client_pages", "permissions", "execution_evidence", "test_evidence", "remaining_dependency")
NOT_BUILDABLE = {"disabled by scope", "governance-blocked", "externally blocked"}


# ---- backend ----------------------------------------------------------------------------------------------------------
def module_of(path: str) -> str | None:
    p = path.strip()
    if not p.startswith("apps/backend/src/") or not p.endswith(".py"):
        return None
    return p[len("apps/backend/src/"):-3].replace("/", ".").removesuffix(".__init__")


def imports_of(module: str) -> set[str]:
    f = SRC / (module.replace(".", "/") + ".py")
    if not f.exists():
        return set()
    out: set[str] = set()
    for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
        if isinstance(n, ast.ImportFrom) and n.module and n.module.startswith("brain_nexus"):
            out.add(n.module)
            out |= {f"{n.module}.{a.name}" for a in n.names if (SRC / f"{n.module}.{a.name}".replace(".", "/")).with_suffix(".py").exists()}
        elif isinstance(n, ast.Import):
            out |= {a.name for a in n.names if a.name.startswith("brain_nexus")}
    return out


def _sources(fn: object, depth: int = 2) -> str:
    """The source of an endpoint and of the local helpers it closes over (where the caller is resolved)."""
    fn = inspect.unwrap(fn)  # type: ignore[arg-type]
    try:
        text = inspect.getsource(fn)  # type: ignore[arg-type]
    except (OSError, TypeError):
        return ""
    if depth:
        for cell in getattr(fn, "__closure__", None) or ():
            try:
                v = cell.cell_contents
            except ValueError:
                continue
            if inspect.isfunction(v) and v.__module__.startswith("brain_nexus"):
                text += _sources(v, depth - 1)
    return text


def audience(path: str, source: str) -> str:
    if path.startswith("/sandbox/v1/platform/") or "require_platform_admin" in source:
        return "platform administrator"
    if "client_ok=True" in source:
        return "team; client viewer reads"
    return "team"


def routes() -> list[dict]:
    from fastapi.routing import iter_route_contexts

    from brain_nexus.app import create_app

    out = []
    for r in iter_route_contexts(create_app().routes):
        if r.path and r.path.startswith("/sandbox/v1") and r.endpoint and r.include_in_schema:
            fn = inspect.unwrap(r.endpoint)
            for m in sorted((r.methods or set()) - {"HEAD", "OPTIONS"}):
                out.append({"id": f"{m} {r.path}", "method": m, "path": r.path, "module": fn.__module__,
                            "audience": audience(r.path, _sources(fn))})
    return sorted(out, key=lambda x: (x["path"], x["method"]))


# ---- frontend -----------------------------------------------------------------------------------------------------------
CALL = re.compile(r"\b(?:sandbox|optional|store)(Get|Post|Put|Patch|Delete)\s*(?:<[^()]*>)?\(\s*(`(?:[^`\\]|\\.)*`|\"[^\"]*\"|[A-Za-z_][^,)\n]*)")
LINK = re.compile(r"(`)/api/sandbox/((?:[^`\\]|\\.)*`)")  # a preview or download address
IMPORT = re.compile(r"(?:import|export)\s+(?:type\s+)?([^;]*?)\s+from\s+\"(\.{1,2}/[^\"]+)\"", re.S)
TOP = re.compile(r"^(?:export\s+)?(?:async\s+)?(?:const|function)\s+(\w+)[^\n]*", re.M)
METHOD = re.compile(r"^  (?:async\s+)?(\w+)\s*(?::|\()", re.M)


def _resolve(base: Path, spec: str) -> Path | None:
    p = (base.parent / spec).resolve()
    for c in (p, p.with_name(p.name + ".tsx"), p.with_name(p.name + ".ts"), p / "index.tsx", p / "index.ts"):
        if c.is_file():
            return c
    return None


def _literals(expr: str, consts: dict[str, str], seen: frozenset[str] = frozenset()) -> list[str]:
    """Every path an expression can be: template and string literals, following same-file constants."""
    out = []
    m = re.search(r"\?\s*([`\"].*)", expr, re.S)  # a conditional: its two results, not what it compares
    lits = re.findall(r"`((?:[^`\\]|\\.)*)`|\"([^\"]*)\"", m.group(1) if m and not re.match(r"\s*[`\"]", expr) else expr)
    if not lits:
        n = expr.strip()
        return _literals(consts[n], consts, seen | {n}) if n in consts and n not in seen else []
    for a, b in lits:
        t = a or b
        heads = [""]
        m = re.match(r"\$\{(\w+)(?:\([^{}]*\))?\}(.*)", t, re.S)
        if m and m.group(1) in consts and m.group(1) not in seen:
            heads = _literals(consts[m.group(1)], consts, seen | {m.group(1)}) or ["*"]
            t = m.group(2)
        out += [h + t for h in heads]
    return out


def _path(t: str) -> str:
    # a placeholder glued to a segment is the query (`items${qs(...)}`); any other placeholder is one path segment
    t = re.sub(r"(?<=[^/])\$\{.*", "", t, flags=re.S).split("?")[0]
    t = re.sub(r"\$\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", "*", t)
    return "/sandbox/v1/" + t.strip("/")


class Frontend:
    def __init__(self, table: list[dict]):
        self.table = [(r, r["path"].strip("/").split("/")) for r in table]
        self.text: dict[Path, str] = {}
        self.calls: dict[Path, dict[str, set[str]]] = {}
        self.unmatched: set[str] = set()

    def read(self, f: Path) -> str:
        if f not in self.text:
            t = f.read_text(encoding="utf-8")
            t = re.sub(r"/api/sandbox/\$\{clientPath\(`((?:[^`\\]|\\.)*)`\)\}", r"/api/sandbox/\1", t)
            for m in re.finditer(r"const (\w+) = <T>\([^)]*\) => (sandbox\w+)<T>\(", t):  # a file's own shorthand
                t = re.sub(rf"\b{m.group(1)}(?=<)", m.group(2), t)
            self.text[f] = re.sub(r"^\s*//.*$", "", re.sub(r"/\*.*?\*/", "", t, flags=re.S), flags=re.M)
        return self.text[f]

    def match(self, method: str, path: str) -> set[str]:
        """The routes a call can reach; an action in a variable (`/${action}`) reaches every action of that shape."""
        seg = path.strip("/").split("/")
        best, hits = -1, set()
        for r, want in self.table:
            if r["method"] != method or len(want) != len(seg):
                continue
            score = 0
            for a, b in zip(seg, want, strict=True):
                if a == b:
                    score += 3
                elif b.startswith("{"):
                    score += 2 if a == "*" else 1
                elif a == "*":
                    score += 0
                else:
                    score = -1
                    break
            if score > best:
                best, hits = score, set()
            if score == best >= 0:
                hits.add(r["id"])
        return hits

    def functions(self, f: Path) -> dict[str, set[str]]:
        """"name" or "object.method" -> routes, for every top-level function or client method that calls the API."""
        if f in self.calls:
            return self.calls[f]
        t, out = self.read(f), defaultdict(set)
        consts = {m.group(1): m.group(2) for m in re.finditer(r"const (\w+)(?::[^=]+)? = ([^;]*[`\"][^;]*);", t)}
        consts |= {m.group(1): m.group(2) for m in re.finditer(r"^function (\w+)\([^)]*\): string \{.*?return (`[^;]*`);", t, re.M | re.S)}
        tops = list(TOP.finditer(t))
        for m in [*CALL.finditer(t), *LINK.finditer(t)]:
            top = next((x for x in reversed(tops) if x.start() < m.start()), None)
            if top is None or re.fullmatch(r"sandbox(Get|Post|Put|Patch|Delete)", top.group(1)):
                continue
            key = top.group(1)
            if top.group(0).rstrip().endswith("{") and "=>" not in top.group(0) and "function" not in top.group(0):
                names = METHOD.findall(t, top.start(), m.start())
                key = f"{key}.{names[-1]}" if names else key
            verb = m.group(1).upper() if m.re is CALL else "POST" if 'method: "POST"' in t[m.end():m.end() + 90] else "GET"
            for lit in _literals(m.group(2) if m.re is CALL else "`" + m.group(2), consts):
                out[key] |= (hits := self.match(verb, _path(lit)))
                if not hits:
                    self.unmatched.add(f"{verb} {_path(lit)} ({f.name})")
        self.calls[f] = dict(out)
        return self.calls[f]

    def closure(self, page: Path) -> set[str]:
        """The routes a page can call: its components, and of each client only the functions they use."""
        files, todo, used = set(), [page], set()
        while todo:
            f = todo.pop()
            if f in files:
                continue
            files.add(f)
            t = self.read(f)
            for names, spec in IMPORT.findall(t):
                g = _resolve(f, spec)
                if g is None or g.suffix not in (".ts", ".tsx") or "contracts" in g.parts:
                    continue
                if g.parent.name == "lib" and not g.name.startswith("use-"):
                    imported = set(re.findall(r"\w+", names))
                    for key, ids in self.functions(g).items():
                        if key.split(".")[0] in imported and re.search(rf"\b{re.escape(key)}\b", t):
                            used |= ids
                else:
                    todo.append(g)
            for ids in self.functions(f).values():
                used |= ids
        return used


def pages(table: list[dict]) -> tuple[dict[str, dict], set[str]]:
    fe = Frontend(table)
    portal = (FE / "src/lib/portal.ts").read_text(encoding="utf-8")

    def nav(const: str) -> set[str]:
        m = re.search(rf"const {const}: Layout = \[(.*?)\n?\];", portal, re.S)
        return set(re.findall(r"\"(/[^\"]*)\"", m.group(1))) if m else set()
    admin, client = nav("SUPER_ADMIN"), nav("CLIENT") | nav("CLIENT_ADMIN") | nav("VIEWER")
    out: dict[str, dict] = {}
    for f in sorted((FE / "app").rglob("page.tsx")):
        rel = f.parent.relative_to(FE / "app").as_posix()
        href = "/" if rel == "." else "/" + re.sub(r"\[(\w+)\]", r"{\1}", rel)
        used = fe.closure(f)

        def under(menu: set[str], href: str = href) -> bool:
            return any(href == n or n != "/" and href.startswith(n + "/") for n in menu)
        plat = href == "/platform" or href.startswith("/platform/")
        out[href] = {"routes": used, "admin": under(admin) or plat, "client": under(client) and not plat}
    return out, fe.unmatched


# ---- mapping -----------------------------------------------------------------------------------------------------------
def short(items: list[str], n: int = 8) -> str:
    return "; ".join(items[:n]) + (f"; +{len(items) - n} more" if len(items) > n else "") if items else "-"


def build() -> tuple[list[dict], dict]:
    from brain_nexus.agents.central_brain.execution_audit import audit, triples
    from brain_nexus.agents.central_brain.service import default_registry
    from brain_nexus.agents.central_brain.runtime_paths import TYPED_ENDPOINTS

    reg = default_registry()
    state, tr = audit(reg), triples(reg)
    kinds = {**{i: "agents" for i in state["agents"]}, **{i: "capabilities" for i in state["capabilities"]},
             **{i: "workflows" for i in state["workflows"]}}
    table = routes()
    by_id = {r["id"]: r for r in table}
    page_map, unmatched = pages(table)
    pages_of = defaultdict(set)
    for href, p in page_map.items():
        for rid in p["routes"]:
            pages_of[rid].add(href)
    router_imports = {m: imports_of(m) - HUBS for m in {r["module"] for r in table}}
    docs = {m: ast.get_docstring(ast.parse((SRC / (m.replace(".", "/") + ".py")).read_text(encoding="utf-8"))) or ""
            for m in router_imports}

    def declared(r: dict) -> set[str]:
        """The workflows a router's docstring names for this route: by the lines about its path, else for the module."""
        prefix = "/" + r["path"].split("/")[3]
        lines = " ".join(x for x in docs[r["module"]].splitlines() if prefix in x)
        return set(re.findall(r"\bW\d{2}\b", lines)) or set(re.findall(r"\bW\d{2}\b", docs[r["module"]]))
    declares = {r["id"]: declared(r) for r in table}
    typed: dict[str, set[str]] = defaultdict(set)
    for (_, cap, _w), text in TYPED_ENDPOINTS.items():
        for rid in re.findall(r"POST (/sandbox/v1/[\w/{}-]+)", text):
            if f"POST {rid}" in by_id:
                typed[cap].add(f"POST {rid}")
    second = {m: set().union(*(imports_of(x) for x in direct)) - HUBS if direct else set()
              for m, direct in router_imports.items()}
    engine, todo = set(), [ENGINE]
    while todo:
        if (x := todo.pop()) not in engine:
            engine.add(x)
            todo += imports_of(x) - engine
    with STATUS_CSV.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    out = []
    for row in rows:
        ids = {x for x in [row["item_id"], *re.split(r"[ ;,]+", row["linked_ids"])] if x in kinds}
        wfs = {i for i in ids if kinds[i] == "workflows"}
        mods = {m for m in map(module_of, row["source_paths"].split(";")) if m}
        rules: dict[str, set[str]] = defaultdict(set)
        for r in table:
            m = r["module"]
            if m in mods:
                rules["own"].add(r["id"])
            elif (mods - HUBS) & router_imports[m]:
                rules["imports"].add(r["id"])
            if wfs & declares[r["id"]]:
                rules["workflow"].add(r["id"])
        for i in ids:
            rules["typed"] |= typed.get(i, set())
        planned = [t for t, v in tr.items() if v[0] == "EXECUTABLE" and set(t) & ids]
        if planned:
            runs = {t[2] for t in planned}
            rules["brain"] |= {r["id"] for r in table if r["method"] == "POST" and runs & declares[r["id"]]}
            rules["brain"] |= {*BRAIN_VIEW} | ({BRAIN} if any(t[2] in BRAIN_STARTS for t in planned) else set())
        every = False
        if not any(rules.values()):
            rules["via"] = {r["id"] for r in table if (mods - HUBS) & second[r["module"]]}
            if not rules["via"] and (mods - HUBS) & engine:
                rules["engine"] = {BRAIN, *BRAIN_VIEW}
            every = not rules["via"] and not rules["engine"] and bool(mods & HUBS)
        rules = {k: v for k, v in rules.items() if v}
        api = set().union(*rules.values()) if rules else set()
        # within a rule: the router that is most about this workflow first, and what starts work before reads
        about = wfs or {t[2] for t in planned}
        ranked = [x for k in RULES for x in sorted(rules.get(k, ()), key=lambda x: (
            len(declares[x]) or 99, -sum(docs[by_id[x]["module"]].count(w) for w in about), x.startswith("GET "), x))]
        ranked = list(dict.fromkeys(ranked))
        hrefs = {h for rid in api for h in pages_of[rid]}
        path_pages = {"/" + p.strip()[len("apps/frontend/app/"):].removesuffix("/page.tsx") for p in row["source_paths"].split(";")
                      if p.strip().startswith("apps/frontend/app/")} & set(page_map)
        hrefs |= path_pages
        # the page that serves the best endpoint first, and of those the page that is most about it: the list is cut
        first = {h: n for n, rid in reversed(list(enumerate(ranked))) for h in pages_of[rid]}
        paged = sorted(hrefs, key=lambda h: (first.get(h, len(ranked)), len(page_map[h]["routes"]), h))
        dep = [x for x in (row["remaining_technical_work"], row["external_dependency"], row["required_authorization"])
               if x not in ("-", "", "none in sandbox")]
        out.append({
            "item_id": row["item_id"], "item_type": row["item_type"], "status": row["status"],
            "interface": ("page" if any(pages_of[x] and not x.startswith("GET ") for x in api) else "page, read only")
            if hrefs else "api only" if api else "cross-cutting" if every else "internal",
            "backend": short([p.strip() for p in row["source_paths"].split(";") if p.strip() not in ("", "-")], 4),
            "workflow_agent": short(sorted(ids)), "api": "every endpoint" if every else short(ranked),
            "link_rule": "every" if every else " ".join(k for k in RULES if k in rules) or "-",
            "super_admin_pages": short([h for h in paged if page_map[h]["admin"]]),
            "client_pages": short([h for h in paged if page_map[h]["client"]]),
            "permissions": "; ".join(sorted({by_id[x]["audience"] for x in api})) or ("team; client viewer reads; platform administrator" if every else "-"),
            "execution_evidence": "; ".join(f"{i} {state[kinds[i]][i]['state']}" for i in sorted(ids)) or "-",
            "test_evidence": short([p.strip().rsplit("/", 1)[-1] for p in row["test_evidence"].split(";") if p.strip() not in ("", "-")], 5),
            "remaining_dependency": " | ".join(dep) or "-"})
    called = {rid for p in page_map.values() for rid in p["routes"]}
    reachable = set().union(*(set(p["routes"]) for p in page_map.values()))
    info = {"rows": len(out), "routes": len(table), "pages": len(page_map),
            "routes_without_page": sorted(set(by_id) - reachable), "unmatched_calls": sorted(unmatched), "called": len(called),
            "pages_not_in_a_portal": sorted(h for h, p in page_map.items() if not p["admin"] and not p["client"]),
            "gaps": [r for r in out if r["status"] not in NOT_BUILDABLE and r["interface"] in ("api only", "page, read only")],
            "internal": [r["item_id"] for r in out if r["interface"] == "internal" and r["status"] not in NOT_BUILDABLE]}
    return out, info


def render(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, FIELDS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--gaps", action="store_true")
    a = ap.parse_args()
    sys.path.insert(0, str(SRC))
    # like scripts/export_openapi.py: route metadata only, no connection, no developer .env
    os.environ.setdefault("BN_ENV", "dev")
    os.environ["BN_CONFIG_FILES"] = "0"
    os.environ.setdefault("BN_PROTO_APP_PASSWORD", "export-only-placeholder-not-a-secret")
    os.environ.setdefault("BN_PROTO_DEV_TOKENS", "{}")
    rows, info = build()
    text = render(rows)
    if a.gaps:
        info["gaps"] = [{k: g[k] for k in ("item_id", "item_type", "status", "interface", "api", "backend")} for g in info["gaps"]]
        print(json.dumps(info, indent=1))
        return 0
    if a.check:
        ok = SNAPSHOT.exists() and SNAPSHOT.read_text(encoding="utf-8") == text
        print("ok" if ok else "stale: docs/sandbox/RC4_INTERFACE_MAP.csv")
        return 0 if ok else 1
    SNAPSHOT.write_text(text, encoding="utf-8", newline="\n")
    n = Counter(r["interface"] for r in rows)
    print(f"wrote {SNAPSHOT.relative_to(ROOT).as_posix()}: {len(rows)} rows, {info['routes']} routes, {info['pages']} pages; {dict(n)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
