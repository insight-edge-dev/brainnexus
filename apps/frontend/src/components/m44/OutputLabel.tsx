import { OUTPUT, outputOf } from "../../lib/output-class";

/** Real AI, development test, own file or sandbox: the same four labels wherever a file is shown. */
export function OutputLabel({ of, long = false }: { of: { output?: string | null; synthetic?: boolean }; long?: boolean }) {
  const k = outputOf(of);
  if (!k)
    return (
      <span className="badge badge-neutral" data-testid="output-label" data-output="none">
        Origin not reported
      </span>
    );
  const o = OUTPUT[k];
  return (
    <span className={`badge ${o.badge} output-${k}`} title={o.title} data-testid="output-label" data-output={k}>
      <span aria-hidden="true">{o.mark}</span> {long && k === "development_test" ? "Development test, not approved for publication" : o.label}
    </span>
  );
}
