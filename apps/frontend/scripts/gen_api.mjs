#!/usr/bin/env node
// Deterministic OpenAPI -> TypeScript type generator (in-repo, no extra dependency).
// Usage:
//   node scripts/gen_api.mjs [--input <openapi.json>] [--out <file>] [--check]
// Defaults: ../../packages/contracts/openapi.json (single authoritative copy) -> src/contracts/generated.ts
import { readFileSync, writeFileSync, mkdirSync, existsSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const argv = process.argv.slice(2);
function arg(name, fallback) {
  const i = argv.indexOf(name);
  return i >= 0 && argv[i + 1] ? argv[i + 1] : fallback;
}
const input = resolve(ROOT, arg("--input", "../../packages/contracts/openapi.json"));
const out = resolve(ROOT, arg("--out", "src/contracts/generated.ts"));
const check = argv.includes("--check");

const spec = JSON.parse(readFileSync(input, "utf8"));
const schemas = spec.components?.schemas ?? {};

/** Schema names become TS identifiers: Pydantic's split models ("Provenance-Output", "Cue-Input") use "-". */
function ident(name) {
  return name.replace(/[^A-Za-z0-9_$]/g, "_");
}

function refName(ref) {
  return ident(ref.split("/").pop());
}

function tsType(s, indent) {
  if (s === true || s === undefined) return "unknown";
  if (s === false) return "never";
  if (s.$ref) return refName(s.$ref);
  if (s.const !== undefined) return JSON.stringify(s.const);
  if (s.enum) return s.enum.map((v) => JSON.stringify(v)).join(" | ");
  if (s.anyOf) return s.anyOf.map((x) => tsType(x, indent)).join(" | ");
  if (s.oneOf) return s.oneOf.map((x) => tsType(x, indent)).join(" | ");
  if (s.allOf) return s.allOf.map((x) => tsType(x, indent)).join(" & ");
  if (s.type === "array") {
    const inner = tsType(s.items, indent);
    return /[|&\s]/.test(inner) ? `(${inner})[]` : `${inner}[]`;
  }
  if (s.type === "null") return "null";
  if (s.type === "boolean") return "boolean";
  if (s.type === "integer" || s.type === "number") return "number";
  if (s.type === "string") {
    if (s.format === "date-time") return "UtcTimestamp";
    return "string";
  }
  if (s.type === "object" || s.properties) {
    const req = new Set(s.required ?? []);
    const keys = Object.keys(s.properties ?? {}).sort();
    if (keys.length === 0) {
      const extra = s.additionalProperties;
      return extra && typeof extra === "object" ? `Record<string, ${tsType(extra, indent)}>` : "Record<string, unknown>";
    }
    const pad = " ".repeat(indent + 2);
    const lines = keys.map((k) => {
      const prop = s.properties[k];
      const opt = req.has(k) ? "" : "?";
      const doc = prop.description ? `${pad}/** ${prop.description.replace(/\*\//g, "* /")} */\n` : "";
      return `${doc}${pad}${JSON.stringify(k)}${opt}: ${tsType(prop, indent + 2)};`;
    });
    return `{\n${lines.join("\n")}\n${" ".repeat(indent)}}`;
  }
  return "unknown";
}

function render() {
  const names = Object.keys(schemas).sort();
  const blocks = names.map((name) => {
    const s = schemas[name];
    const id = ident(name);
    if (s.enum) return `export type ${id} = ${tsType(s, 0)};`;
    if (s.anyOf || s.oneOf || s.allOf || s.type !== "object" && !s.properties) {
      return `export type ${id} = ${tsType(s, 0)};`;
    }
    return `export interface ${id} ${tsType(s, 0)}`;
  });
  return [
    "/**",
    " * AUTO-GENERATED — do not edit by hand.",
    " * Source: packages/contracts/openapi.json (exported from the backend prototype by",
    " * apps/backend/scripts/export_openapi.py). Regenerate with: npm run gen:api",
    " * PROTOTYPE /sandbox/v1 contract; not T04 and not the frozen baseline.",
    " */",
    "",
    '/** RFC 3339 UTC timestamp, exactly YYYY-MM-DDTHH:MM:SS.mmmZ */',
    "export type UtcTimestamp = string;",
    "",
    ...blocks.flatMap((b) => [b, ""]),
  ].join("\n");
}

const content = render();
if (check) {
  if (!existsSync(out) || readFileSync(out, "utf8") !== content) {
    console.error("stale:", out);
    process.exit(1);
  }
  console.log("ok");
} else {
  mkdirSync(dirname(out), { recursive: true });
  writeFileSync(out, content, { encoding: "utf8" });
  console.log("wrote", out);
}
