/**
 * Mission 44 (beyond RC4): what kind of output a file is, in the words every page uses. The backend decides the class from
 * the recorded source of the file and of what it was made from; nothing here guesses.
 */
export type OutputClass = "real_ai" | "development_test" | "own_file" | "sandbox";

export const OUTPUT: Record<OutputClass, { label: string; title: string; badge: string; mark: string }> = {
  real_ai: { label: "Real AI", title: "A real AI provider made this file, or a file it was made from.", badge: "badge-ok", mark: "◆" },
  development_test: {
    label: "Development test",
    title: "Development test, not approved for publication. A real AI provider made it during a capped test on an internal test client.",
    badge: "badge-warn",
    mark: "⚗",
  },
  own_file: { label: "Own file", title: "A person of the client added this file.", badge: "badge-info", mark: "↥" },
  sandbox: { label: "Sandbox", title: "Made by this system without a real AI provider: own artwork, placeholder voice or plain layout.", badge: "badge-neutral", mark: "▧" },
};

/** The class the backend reports; a file it marks as synthetic without a class is a sandbox file. null: not reported. */
export function outputOf(x: { output?: string | null; synthetic?: boolean }): OutputClass | null {
  if (x.output && x.output in OUTPUT) return x.output as OutputClass;
  return x.synthetic ? "sandbox" : null;
}
