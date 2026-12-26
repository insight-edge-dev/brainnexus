/**
 * Mission 45: a client's people never read which AI services the platform uses. The pages of both dashboards are the
 * same, so the names pass through here: the shell says whose portal this is, and for a client each service is called by
 * what it does. Unknown portal (offline, loading) keeps the names of the console. Display only; the list of the
 * services itself is refused by the backend (PLATFORM_ONLY).
 */
import { useSyncExternalStore } from "react";

let client = false;
const listeners = new Set<() => void>();
export const isClientAudience = (): boolean => client;
export function setClientAudience(v: boolean): void {
  if (v === client) return;
  client = v;
  listeners.forEach((f) => f());
}
const subscribe = (f: () => void) => {
  listeners.add(f);
  return () => void listeners.delete(f);
};
/** A page that shows a service's name calls this once, so that it draws again when the portal is known. */
export const useClientAudience = (): boolean => useSyncExternalStore(subscribe, isClientAudience, () => false);

const SERVICE: Record<string, string> = {
  heygen: "Presenter service", elevenlabs: "Voice service", openai: "Text and picture service", cloudinary: "Media storage",
  openai_image: "Generated picture", heygen_voice: "The presenter's own voice", provider_tts: "The presenter's own voice", video_1: "Generated video scenes", hyperframes: "Extended motion graphics",
  eleven_v4: "Version 4", eleven_v3: "Version 3", eleven_multilingual_v2: "Multilingual", eleven_flash_v2_5: "Fast (newer)", eleven_flash_v2: "Fast",
};
/** What a client reads for one id, or null when the name can stay. */
export const serviceName = (id: string): string | null => (client ? (SERVICE[id] ?? null) : null);

const WORDS: [RegExp, string][] = [
  [/\bHeyGen(?:'s)?\b/g, "the presenter service"], [/\bEleven ?Labs\b/g, "the voice service"], [/\bEleven (v\d)/g, "voice model $1"], [/\bOpenAI\b/g, "the text and picture service"],
  [/\bCloudinary\b/g, "the media storage"], [/\bHyperFrames\b/gi, "the graphics service"],
];
/** A sentence of the backend with the names of the services replaced, for a client. */
export const forAudience = (s: string): string => (client ? WORDS.reduce((t, [re, w]) => t.replace(re, w), s).replace(/^the /, "The ") : s);
