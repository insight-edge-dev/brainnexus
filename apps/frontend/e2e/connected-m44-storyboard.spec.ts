/** Mission 44: the storyboard under a piece's video, and the background style of a new piece. Everything is synthetic. */
import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { installM37, posts } from "./fixtures/m37-backend";
import { AUDIO, CID, RUN, detail, m41Gets } from "./fixtures/m41-backend";
import { STORYBOARD, videoDetail } from "./fixtures/storyboard";

/** A 22 s test pattern, recorded once by the browser itself is too slow: the seconds are proven on a small silent WAV-like file. */
const CLIP = process.env.BN_STORYBOARD_CLIP;
const open = async (page: Page, over: Record<string, unknown> = {}) => {
  const log = await installM37(page, m41Gets("editor", { [`content/items/${CID}`]: videoDetail(), [`content/items/${CID}/storyboard`]: STORYBOARD, ...over }));
  if (CLIP) await page.route("**/media/*/preview**", (r) => r.fulfill({ status: 200, contentType: "video/webm", body: readFileSync(CLIP), headers: { "accept-ranges": "bytes" } }));
  await page.goto(`/content/${CID}`);
  return log;
};
