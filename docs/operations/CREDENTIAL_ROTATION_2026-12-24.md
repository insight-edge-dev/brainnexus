# Credential rotation checklist (opened 2026-12-24)

Status: **OPEN. No credential has been rotated.** Names only; never put a value in this file, a chat, a log or a
command line. Every integration below stays disabled until its row is done.

## Why

The owner reported on 2026-12-24 that some YouTube and ElevenLabs credentials and the YouTube token encryption key
were visible in screenshots. Treat them as exposed. The owner has not said which names were visible; if a whole `.env`
or key file was visible, extend this list to every key in it.

## What depends on them (checked in the restored database, 2026-12-24)

`platform_token_vault`, `youtube_connections`, `youtube_oauth_sessions` and `youtube_upload_sessions` hold 0 rows, so
nothing stored was encrypted with `BN_YOUTUBE_TOKEN_KEY` and replacing it needs no re-encryption. **Check the four
counts again immediately before replacing it.** If any row exists, stop: revoke the Google grant first with the old
key still loaded, because the application cannot read old tokens with a new key and has no re-encryption tool.

## Steps

| # | Who | Step | Done (name, UTC) |
|---|---|---|---|
| 1 | Owner | ElevenLabs console: review usage, create a new key in the same account, delete the exposed key | |
| 2 | Owner | Google Cloud console: review API usage, delete the exposed `YOUTUBE_API_KEY`, create one restricted to YouTube Data API v3 | |
| 3 | Owner | Google Cloud console: issue a new `GOOGLE_CLIENT_SECRET` for the OAuth client, then disable and delete the old one | |
| 4 | Owner | Google account of each channel owner: remove any Brain Nexus access grant (none is expected) | |
| 5 | Developer | Confirm the four tables above still hold 0 rows | |
| 6 | Owner | In an editor, set the new values of steps 1-3 in the root `.env`; set a new 64-hex-character `BN_YOUTUBE_TOKEN_KEY` and a new `BN_YOUTUBE_TOKEN_KEY_ID` in the same edit | |
| 7 | Developer | Restart the backend; `./dev.sh config check` reports presence only | |
| 8 | Owner | Decide on the old copies listed below | |
| 9 | Owner | Validate the new keys live only after a separate authorization (these are real provider calls) | |

## Old copies

- `.local/backups/env.bak-20261221T164244Z` still holds the current `OPENAI_API_KEY`.
- `Backups/bn-restore/state/` (outside the repo, readable only by the owner's Windows account and SYSTEM): the old
  `.env`, `BN API KEYS.txt`, `env.txt`, database role hashes and the old assistant session history.
- The encrypted migration package and its copies. Do not extract its `.env` over a rotated one.
- The source laptop.

A search of the restored logs, `.local` and `docs` found no other copy of the current `.env` values.

## Do not change

- `.local/sandbox.env`: its audit key and key id verify the audit log.
- `.local/wa-gateway.env`: the WhatsApp session key.

## Known gaps to fix before a real channel is connected

- The token vault stores a key id but never reads it, so only one key can work at a time.
- The log scrubber does not cover `BN_YOUTUBE_TOKEN_KEY`, `BN_WA_SESSION_KEY` or `BN_MEDIA_ACCESS_SIGNING_KEY`.
