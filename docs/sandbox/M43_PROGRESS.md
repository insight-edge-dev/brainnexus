# Mission 43 progress (resume here)

Operator-approved work beyond RC4 plus RC4 gaps. Updated 2026-12-25 while the work runs. Production HOLD, 0 real provider
requests, 0 external uploads, 0 publications, nothing pushed.

## Where the work is

| Branch (worktree) | Content | State |
|---|---|---|
| `development/dec21-home` (canonical checkout) | baseline `8fef508`, live database `0046_media_rights_decisions` | not changed yet |
| `m43/integration` (`m42-provider-creative`) | all lanes merged, plus execution history and graphs | tests and browser checks running |
| `m43/dashboards` (`m42-dashboards`) | media library, content workspace, requests, operations, client dashboard | done, merged |
| `m43/intelligence` (`m42-youtube-safety`) | automation events, category intelligence, workflow editor, Central Brain monitor, RC4 interface map, focused tasks | done, merged |

Migrations in one chain: `0046` → `0047_intelligence_operations` → `0048_media_library_content` → `0049_provider_selection`.
The next free number is `0050`.

## What each lane delivers

- **A Providers:** selection of a provider per role and brand (`/provider-selection`), stored in the database and checked by
  the gateway; one approval request for the owner: `docs/approvals/M43_OWNER_APPROVAL_REQUEST.md`. No call was made.
- **B Creative engine:** 16 content types, supplied data with source and date, trading concept diagrams, promotions from the
  client's own words, finance and five other categories, each with its notice. Gallery: `apps/backend/scripts/creative_gallery.py --out <dir>`
  (outside the repository).
- **C and D Media and dashboards:** `/media/library`, `/content`, `/content/{id}`, `/content/requests`, `/operations`,
  client dashboard; private delivery, range requests, downloads as single files and as a package.
- **E, F, G Intelligence and automation:** research and learning events that start automations, budgets, suspension, three
  isolated synthetic clients on Temporal.
- **Automated content uses the creative engine:** stage 14 of every production run orders its media from the Creative Lab
  with the run's own words (`agents/central_brain/production_design.py`; `BN_PRODUCTION_DESIGN=layout` gives the plain
  cards). The files are in the media library, the quality report is stored, one repair is tried, and a piece that fails or
  does not cover its topic is held with the reason. Nobody can approve a piece while its media is still being made.
- **Demo clients:** `./dev.sh demo clients [--first-run-in MIN] [--paused] [--list]` makes three synthetic clients with
  people, approved knowledge and scheduled automations.
- **RC4 interface map:** `docs/sandbox/RC4_INTERFACE_MAP.csv` (`tools/sandbox/rc4_interface_map.py`, `--check`, `--gaps`).
- **Workflow editor and execution graphs:** drafts, validation, publishing, comparison and restore of workflow versions;
  `/executions` with filters, the graph of every stored run, step details and replay from the stored records.

## Findings from looking at the output (Lane B, 2026-12-25)

The automatic score was 98 for items with visible mistakes. Each one is fixed and has a test or a new quality check:

| Seen | Fix |
|---|---|
| "Four checks" above three items | the headline follows the list; new check `S-COUNT` |
| axis labels on top of each other in a low chart | fewer scale marks, more room for the chart; new check `V-CHARTTEXT` |
| a client's three points repeated on three slides | one slide per point |
| motion graphic without movement for ten seconds | list items come in one after another |
| "₹12 / lakh" split over two captions | a figure stays with its unit |
| the same picture on every slide of a client's script | other fitting pictures between the first and last slide |

| automated runs still made plain text cards | they use the creative engine |
| sandbox playbook sentences inside a client's approved finance script | an exact script uses only its own words |
| abstract waves on baking and training pieces | nine new pictures (loaf, oven, bowl, starter, weights, mat, plate, shop, laptop) |
| a lesson about a topic the client has no knowledge on | held: `TOPIC_NOT_COVERED` |
| every run used the same six oldest knowledge items | knowledge is ranked by the topic of the run |

A video with speech stays `HELD` (`P-NARRATION`) until real narration exists: the sandbox has only timing tones.

## Known limits

- The YouTube upload would run inside the gate's database transaction; real uploads are denied in code.
- No publisher worker role with access to the vault yet.
- Steps of one graph run one after another; parallel work happens in child jobs and agents.
- A workflow draft must be saved before it is tested. A single production run ignores the requested language.
- Media jobs register their outputs without roles.

## Next

1. Browser checks on a copy of the live database, then back up and migrate the live database.
2. Merge into `development/dec21-home`, 18 journeys with three clients, one full regression, final report.
