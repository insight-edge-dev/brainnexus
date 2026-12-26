# Mission 42: provider content, publishing safety, dashboards (2026-12-24)

Sandbox, pre-T00. AI-run, not gate evidence; independent human review is open. No real provider call, upload,
publication, deployment or push. Test results: [migration report](../operations/WORKSTATION_MIGRATION_2026-12-24.md), section 5.

## Done

| Area | Change | Commit |
|---|---|---|
| YouTube safety | A real transport is refused before anything is sent; an uncertain delivery goes to reconciliation | `b7cd378` |
| Emergency stop | Cloudinary obeys the master switch and the kill switch; approvals expire by the database clock | `b7cd378` |
| Provider content | Stored OpenAI pictures, ElevenLabs voices and HeyGen clips can be used in finished designs and videos ([details](PROVIDER_MEDIA_IN_PRODUCTION.md)) | `b369e75` |
| Media rights | An independent approver clears, restricts or withdraws provider media; migration 0046 | `b0d730f` |
| Benchmark | The paid sample picture is shown large in its own graphic; no second image is requested | `0f180a6` |
| Dashboards | "Select a client and a brand" replaces false errors; save messages stay visible; buttons follow roles; account name in the header | `1256b8f`, `c879798` |
| Captions | Burned-in captions have their own strip; quality review fails a design with text under its captions | `48c6036` |
| Scripts | No scene repeats another; shortening a script never drops a myth's fact or a figure's verified claim; quality review fails repeated narration | `ef70f6e` |
| Supplied scripts | Approved text (the paid benchmark's input) is shown uncut and each point is told once; long videos close with a recap | `21d835c` |
| Content totals | The content list and overview say when a client has more records than one read covers (5,000) | `006f0cc` |
| Security | Logs hide every configured key and passwords inside URLs | `a24828e` |
| CI | WhatsApp gateway typecheck and tests (runs once the repository is pushed) | `64c2397` |
| RC4 | Decision records for the last 6 of 29 unplaced items; two outdated "missing" entries corrected; no status changed | `699cdd7`, `90b3517` |

## Tests

The complete backend run (4,426 passed, 0 failed) was at `0111629`. Later changes were tested with the suites they touch:

| Change | Tests |
|---|---|
| Captions `48c6036` | 126 media tests; 28 benchmark tests |
| Content totals `006f0cc` | 43 API tests; complete frontend suite (692) |
| Scripts `ef70f6e`, `21d835c` | 138 planner and benchmark tests; 87 production tests; the 12-piece benchmark; contracts; secret scan |

## Known limits

- A long opening question does not fit the vertical thumbnail; the quality review reports it (`V-FIT`).
- Provider media was tested with files stored through the real import path and a fake transport. Real voice, lip-sync
  and picture quality are unknown until an authorized run.
- A worker without database access that received its permission before an emergency stop keeps it until it expires
  (at most 24 hours). Mission 43 shortened this to about a minute.
- The Content Command Center reads the newest 5,000 production runs and 5,000 automation runs per client and pages them
  in memory; it says so when older ones are left out.
- A Super Admin opens another client's media, connections and analytics through the client workspace; the brand pages
  themselves read only the signed-in organization.

## Rollback

Code: revert the commits above on a new branch. Database: the backup before migration 0046 is
`.local/backups/20261224T173032Z`; the downgrade is refused once rights decisions exist.
