# Batch 8 lane C: FFmpeg and font licensing for production rendering (sandbox, pre-T00)

Status: RESEARCH RECORD ONLY. **No licence is approved here; the choice is an owner decision (PENDING_OWNER).**
Not legal advice. Official pages were read by an AI agent on 2026-12-20 through a web fetch (only the page URL was sent).

## What the sandbox uses today
- `imageio-ffmpeg==0.8.2` (dev-only dependency; BSD-2-Clause wrapper) bundles an FFmpeg 9.0.2 binary.
  - Batch 7 recorded its configuration as `--enable-gpl --enable-version3` with libx264, libass and freetype.
  - That makes the binary **GPLv3**.
  - It is used only for sandbox and dev rendering, and production images exclude it (`--no-dev`).
  - The imageio-ffmpeg README does not state the licence of the bundled binary. It says the binaries are downloaded from upstream builds, pinned by SHA-256 in `tools/ffmpeg-sources.json`. The GPLv3 determination comes from the build configuration.
- The H.264 encode is libx264 (GPL).
- Subtitles are burned in with libass.
- Text uses Pillow's bundled Aileron font.

## Official statements read (2026-12-20)
| Source | Statement (quoted or summarised) |
|---|---|
| https://ffmpeg.org/legal.html | "FFmpeg is licensed under the GNU Lesser General Public License (LGPL) version 2.1 or later." Optional GPL parts: "If those parts get used the GPL applies to all of FFmpeg." "FFmpeg is not available under any other licensing terms, especially not proprietary/commercial ones". The LGPL checklist includes: compile without `--enable-gpl` and `--enable-nonfree`; use dynamic linking; "Make sure your program is not using any GPL libraries (notably libx264)." On patents: "We do not know, we are not lawyers…", and MPEG LA "is vigilant and diligent about collecting for MPEG-related technologies." |
| https://ffmpeg.org/general.html (partly read) | libx264: "x264 is under the GNU Public License Version 2 or later" and "you must upgrade FFmpeg's license to GPL in order to use it." libopenh264: "mostly useful for testing and for taking advantage of Cisco's patent portfolio license". The page lists AMD AMF (H.264/HEVC on VCE hardware) and Intel QSV with no licence note in the part read. NVENC, VAAPI and MediaFoundation were not covered. Whether libass and freetype carry a GPL note was not verified, because only a summary of that part of the page was available. |
| https://www.videolan.org/developers/x264.html | x264 "is released under the terms of the GNU GPL"; "x264 is also available under a commercial license" (contact x264licensing@videolan.org). The page https://x264.org/licensing/ returned HTTP 403 and was **not read**. |
| https://www.openh264.org/faq.html | The source is under a "Two-Clause BSD license". "Cisco provides the binary under the terms of a two-clause BSD license". For the binary, "the binary is licensed under Cisco's AVC/H.264 Patent Portfolio License from MPEG LA, at no cost to you". "Cisco is only covering the licensing fees for its own binary module". If a team builds from source, "the team is responsible for paying all applicable license fees". For Cisco's coverage, the binary must be downloaded at install time. |
| https://github.com/cisco/openh264 | BSD-2-Clause. The README does not mention royalties. |
| https://trac.ffmpeg.org/wiki/Encode/H.264 | **Not read**: a bot-check blocked the page. |
| https://dotcolon.net/font/aileron/ | "Aileron is No Rights Reserved." The page links CC0 1.0 (https://creativecommons.org/publicdomain/zero/1.0/). It permits use, modification and redistribution, with no warranty. |
| https://pillow.readthedocs.io/en/stable/reference/ImageFont.html | `load_default` loads "a version of Aileron Regular" with a limited character set. The page states no licence for the font. |

## Options for production (neutral; none approved)
| Option | Licence effect (from the pages above) | Open points for the owner |
|---|---|---|
| A. LGPL FFmpeg (no `--enable-gpl` / `--enable-nonfree`) + libopenh264 | FFmpeg stays LGPL-2.1+. OpenH264 is BSD-2. | Patent royalties are covered only for Cisco's binary module, downloaded at install time. In a container image, the binary would be baked in at build time, which may not count as "downloaded at install". Encoder quality is lower than x264. LGPL obligations still apply: dynamic linking, source offer, notices. libass/freetype licences need confirming. |
| B. LGPL FFmpeg + hardware encoder (AMF, QSV, NVENC, VAAPI) | FFmpeg stays LGPL. | The encoder must exist on the production hosts (GPU or iGPU). The vendor SDK terms and the H.264 patent position were **not read**. |
| C. GPL FFmpeg with libx264 (today's sandbox build) | The GPL applies to all of FFmpeg. | Distributing a GPL binary in images or to clients triggers GPL obligations. Calling the binary as a separate process (as `engine.py` does) affects how far those obligations reach; that needs legal review. H.264 patents are a separate question. |
| D. Commercial x264 licence + LGPL FFmpeg | x264 is available commercially from VideoLAN. FFmpeg itself has no commercial licence. | The licensing page could not be read (403). Contract terms are unknown. |
| E. Hosted or managed renderer | Outside this repository. | This would be a new provider decision (gateway, cost cap, data residency). |

Separately, for any H.264 distribution the owner should confirm the patent-pool position with counsel. The pages read name only MPEG LA; Via LA was not checked.

## Engineering notes (no change needed for any option)
- `engine.py` finds FFmpeg only through `imageio_ffmpeg.get_ffmpeg_exe()`. Each option needs one change: point the finder at an owner-approved binary through a configured path, with the version and licence recorded.
- If FFmpeg is absent, every renderer returns `RENDERER_UNAVAILABLE` (tested). A production image without FFmpeg therefore renders images only.
- The encoder arguments are in `media/render/video.py` (`-c:v libx264`). Options A and B would need an encoder switch (`libopenh264`, `h264_qsv` and so on) and a re-run of the C063 and verification tests.

## Owner decisions (PENDING_OWNER)
1. Choose a production renderer option (A to E), and have the licence and patent position reviewed by counsel.
2. Confirm that Aileron (CC0 per the designer) is acceptable, or supply licensed brand fonts. The bundled file's version was not compared with dotcolon's v0.102.
3. Decide whether libass subtitle burn-in stays (with its licence confirmed), or captions ship as sidecars only.
