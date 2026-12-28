/** Mission 44: credits as people read and write them. 1 credit = 1,000,000 microcredits, the unit of the backend. */
const DEC = /^(\d{1,15})(?:\.(\d{0,6}))?$/;

/** "50000" → "0.05"; text that is no whole number stays as it is. */
export function creditsOf(micro: string): string {
  const t = micro.trim();
  if (!/^\d+$/.test(t)) return micro;
  const p = t.padStart(7, "0");
  const rest = p.slice(-6).replace(/0+$/, "");
  return `${p.slice(0, -6).replace(/^0+(?=\d)/, "")}${rest ? `.${rest}` : ""}`;
}

/** "0.05" → "50000"; empty stays empty; what is no amount (or finer than a microcredit) stays as typed. */
export function microOf(credits: string): string {
  const t = credits.trim();
  if (t === "") return "";
  const m = DEC.exec(t);
  // a whole number is only what `DEC` accepted: anything else must not look like one
  return m ? `${m[1]}${(m[2] ?? "").padEnd(6, "0")}`.replace(/^0+(?=\d)/, "") : /^\d+$/.test(t) ? `${t}?` : t;
}

export function creditsText(micro: number): string {
  const [whole, rest] = creditsOf(String(Math.trunc(Math.abs(micro)))).split(".");
  return `${micro < 0 ? "-" : ""}${whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}${rest ? `.${rest}` : ""} credits`;
}
