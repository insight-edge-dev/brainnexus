/** Mission 44: caption files for the browser's player, which reads WebVTT only. SubRip differs in the header and the comma. */
export function toVtt(text: string): string {
  const t = text.replace(/^\uFEFF/, "").replace(/\r\n?/g, "\n");
  if (/^WEBVTT/.test(t)) return t;
  return `WEBVTT\n\n${t.replace(/(\d{2}:\d{2}:\d{2}),(\d{3})/g, "$1.$2")}`;
}

/** The caption file that belongs to a video or narration: WebVTT before SubRip. */
export function captionFile<T extends { mime_type: string | null; role: string | null }>(files: readonly T[]): T | null {
  const is = (f: T, m: string) => (f.mime_type ?? "").startsWith(m);
  return files.find((f) => is(f, "text/vtt")) ?? files.find((f) => is(f, "application/x-subrip") || is(f, "text/srt") || /(^|_)srt$/.test(f.role ?? "")) ?? null;
}
