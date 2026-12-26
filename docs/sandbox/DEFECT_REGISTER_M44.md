# Defect register (Mission 44, the only list)

Severity: S1 stops the main purpose or risks money, data or a wrong publication; S2 a main function is wrong or missing;
S3 a limited fault. State: OPEN, IN WORK, FIXED (tested on its branch), CLOSED (seen working in the integrated build).

| ID | Sev. | Defect | Where / how to see it | State |
|---|---|---|---|---|
| D-01 | S1 | Real production runs take their words from templates; OpenAI only advises | `agents/central_brain/planner.py`, stage 6 | IN WORK, lane A |
| D-02 | S1 | A real run could contain a drawn or mock presenter, drawn pictures or tones instead of a voice | `media/creative/produce.py`; refusal added in `e39a04d`, not yet wired into real runs | IN WORK, lane A |
| D-03 | S1 | Every current video holds one picture too long and repeats framings | check `V-REPETITION` fails on all video formats | IN WORK, lane C |
| D-04 | S1 | Look rejected by the owner: small type, empty lower third, repeated notices, weak hierarchy | owner's review of 2026-12-25 | IN WORK, lane C |
| D-05 | S1 | The benchmark used the older composer and hand-written scripts; the presenter Short was one 30 s shot | `media/benchmark/orders.py` | IN WORK, lane A |
| D-06 | S2 | Quality score of 98 for drawn placeholder pictures | `V-PLACEHOLDER` added in `e061de7` | FIXED |
| D-07 | S2 | Test pictures carried an AI notice and provider names | fixture marks and strip in `e39a04d` | FIXED |
| D-08 | S2 | An approval in a real run is tied to the template text, not to the real words and file | `core/content_items.py`, production stage 9 | OPEN, lane A before the full stage |
| D-09 | S2 | Semantic search compares words, not meaning; real embeddings have no code path | search by words with word forms and English-Hindi word groups (`memory/search.py`), search by meaning behind the owner's authorization (`memory/semantic.py`), used by the pages, the composer, the topic choice and the scripts; `test_m44_search.py` | FIXED (no real embedding ordered yet: needs an authorization that names an embedding model) |
| D-10 | S2 | No model looks at the finished frames | none in the gateway | OPEN, lane A |
| D-11 | S2 | A client cannot write or see a content strategy | `/workspace/strategy` (client), `/platform/strategies` (Super Admin), `core/content_strategy.py`: versions, approval by another person of the client, a suggestion with its sources; topic choice, calendar, automation formats and script stage follow the approved version and record it; `test_m44_content_strategy.py` | FIXED |
| D-12 | S2 | 167 fields of 20 RC4 contracts are missing | read model `core/rc4_projection.py`: 148 fields from stored data, 19 without a truthful source stay empty with the reason beside them; `GET /sandbox/v1/contract-records/{contract}`; every stored row is checked (`test_rc4_contract_conformance.py`, `test_zz_rc4_stored_records.py`) | FIXED (the field map stays PROPOSED: the L00 review is open) |
| D-13 | S2 | Hindi pieces are held: no approved Hindi notice wording | `media/creative/wording.json` | waits for the owner |
| D-14 | S3 | `media/subtitles.py` shares cue time by length, not by speech | caption files and burned captions now use the cue parting and cue times of the script stage (`skills_video.split_cues`, `cue_seconds`); measured words win where a voice was measured | FIXED |
| D-15 | S3 | Hindi search normalisation drops vowel signs | `memory/search.py`, `tokens`; `normalize` stays as it is because stored hashes depend on it | FIXED, with D-09 |
| D-16 | S3 | Release provenance and signing are not implemented beyond the recovery evidence (QA501-Q10-04) | `core/release_manifest.py`, `tools/release/manifest.py`, page `/platform/release`: commit, contract, migration head, lock files, images, SBOM, digest; signature with a key of the owner | FIXED in code; every release is shown as UNSIGNED until the owner creates and registers a key |
| D-17 | S3 | Learning proposals of kind `prompt_template` are stored but not used | removed from the choices of `/learning`: agent prompts stay under prompt-registry governance; old versions stay readable | FIXED |
| D-18 | S3 | Video 1 clips cannot be a scene of the creative engine | `media/creative` | OPEN, before the full stage |
| D-19 | S3 | Eight Central Brain runs of 2026-12-20 are still open in Temporal | from the code: they wait for no decision (such a run has ended in Temporal); the program that worked on them stopped and nobody listens on their queue. The run page now offers *Continue the run* and *End the run* with a reason (`agents/central_brain/run_recovery.py`, `test_m44_run_recovery.py`) | FIXED in the product; the eight live runs still need a person to decide |
| D-20 | S2 | Migration 0050 marked no internal test client on a database that already holds clients: forced row security on `tenants` hid the rows from the owner role, and the old test passed on an empty set | found by rehearsing 0049 to 0056 on a restored copy of the live data; `migrations/versions/0050_benchmark_limits.py` | FIXED (`3115522`; all five synthetic clients are marked, the test is strict) |
| D-21 | S2 | Old voice ids are hard-coded | reported by the coordinator, being fixed in lane A | OPEN |
| D-22 | S2 | The client's tenant-wide owner was refused in Intelligence Hub, memory feedback/learning/proposals, cockpit and credit wallet | `core/client_read.own_brand`, `test_m44_client_owner.py` | FIXED (`5b5beda`) |
| D-23 | S2 | The preferences page offered an option the server refused to store | found by using the live app | FIXED (`5b5beda`) |
| D-24 | S3 | The voice list says choosable, the preferences say not open | studio lane | FIXED (`927e73e`; a right that ran out: `c08d803`) |
| D-25 | S3 | A Super Admin got "brand not found" for the origin and usage of a client's media | found by using the live app | FIXED (`5b5beda`) |
| D-26 | S2 | The knowledge base is refused for the client's owner and the Super Admin | found by using the live app | FIXED (`c6b2e28`) |
| D-27 | S3 | Thumbnails of the admin workspace answer 404: the client is missing in the address | found by using the live app | FIXED (`c6b2e28`) |
| D-28 | S2 | A Super Admin gets 403 on the `/learning` proposals and on category insights | found by using the live app | FIXED (`c6b2e28`) |
| D-29 | S3 | `/platform/readiness`: the presenter readiness answers 422 | found by using the live app; the platform asks without a brand, a client's team still names one: `test_m44_client_owner.py` (last test) | FIXED (`c6b2e28`) |
| D-30 | S2 | A client's managers were refused like the owner in D-22 | found by using the live app | FIXED (`c6b2e28`) |
| D-31 | S2 | A client's owner or manager could configure an automation but not run it | found by using the live app | FIXED (`c6b2e28`) |
| D-32 | S2 | The Super Admin could not set up a client's automation | found by using the live app | FIXED (`c6b2e28`) |
| D-33 | S3 | The page of a run started by a schedule could not be read (time format) | found by using the live app; reported by the coordinator | FIXED (development/dec21-home) |
| D-34 | S3 | A held run did not say why at the top of its page | found by using the live app; reported by the coordinator | FIXED (development/dec21-home) |
| D-35 | S3 | A daily schedule with one fixed topic gave no warning | found by using the live app; reported by the coordinator | FIXED (development/dec21-home) |
| D-36 | S3 | A running automation showed no stages on its own page | found by using the live app; reported by the coordinator | FIXED (development/dec21-home) |
| D-37 | S2 | The Super Admin was refused (403) on a client's content strategy after `own_brand()` was widened to the whole client team | found by `test_m44_content_strategy.py` on the merged code; `core/content_strategy.py`, `_scope` | FIXED (m44/rc4) |
| D-38 | S2 | A run started by hand did not carry the automation's account: its page named a planning slot instead, and the account's budget was not checked (publishing itself always names its account) | found by using the live app; reported by the coordinator | FIXED (development/dec21-home) |
| D-39 | S3 | The cockpit refused a Super Admin instead of asking which client to open | found by using the live app; reported by the coordinator | FIXED (development/dec21-home) |
| D-40 | S3 | Knowledge page: the search panel failed for a Super Admin; the review panel showed editors a refusal | found by using the live app; reported by the coordinator | FIXED (development/dec21-home) |
| D-41 | S4 | Workspace, Team: editors saw a refusal in place of the invitations they do not manage | found by using the live app; reported by the coordinator | FIXED (development/dec21-home) |
| D-42 | S2 | A finished test run kept its topic in the calendar, so the automation's real run of that topic was held; its page asked a person to resume it | found by using the live app; reported by the coordinator | FIXED (development/dec21-home) |
| D-43 | S1 | A worker that stopped in the middle of an automation run was noticed only after 30 minutes, and the next attempt did not go on with the run | found by restarting the live workers during three runs; reported by the coordinator | FIXED (development/dec21-home) |
| D-44 | S2 | A worker that stopped between "draft requested" and the first record of the draft left the run failed: its repetition was taken for a second request | found by stopping the live workers in the middle of a run; reported by the coordinator | FIXED (development/dec21-home) |
| D-45 | S2 | Two short moments remained in which a stopped worker left the run failed: after the calendar entry was stored but its answer was not, and after the finished draft was handed over | found by the crash sweep `test_m44_crash_sweep.py` (a stop after every fourth save of a run); reported by the coordinator | FIXED (development/dec21-home) |
| D-50 | S2 | A topic taken from the client's or the shared knowledge got a script without that item: the brand's other notes filled the five places for facts first | found by the two-client proof of knowledge use; the item a topic was taken from now leads: `agents/central_brain/category_knowledge.topic_first`, `test_m44_knowledge_used.py` | FIXED (m44/rc4) |

New findings of the browser walks and the final regression are added here and nowhere else.
