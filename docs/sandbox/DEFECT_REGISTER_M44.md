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
| D-11 | S2 | A client cannot write or see a content strategy | no route, no page | OPEN |
| D-12 | S2 | 167 fields of 20 RC4 contracts are missing | read model `core/rc4_projection.py`: 148 fields from stored data, 19 without a truthful source stay empty with the reason beside them; `GET /sandbox/v1/contract-records/{contract}`; every stored row is checked (`test_rc4_contract_conformance.py`, `test_zz_rc4_stored_records.py`) | FIXED (the field map stays PROPOSED: the L00 review is open) |
| D-13 | S2 | Hindi pieces are held: no approved Hindi notice wording | `media/creative/wording.json` | waits for the owner |
| D-14 | S3 | `media/subtitles.py` shares cue time by length, not by speech | older caption path | OPEN |
| D-15 | S3 | Hindi search normalisation drops vowel signs | `memory/search.py`, `tokens`; `normalize` stays as it is because stored hashes depend on it | FIXED, with D-09 |
| D-16 | S3 | Release provenance and signing are not implemented beyond the recovery evidence (QA501-Q10-04) | ADR-0018 | OPEN |
| D-17 | S3 | Learning proposals of kind `prompt_template` are stored but not used | `memory/active_learning.py` | OPEN |
| D-18 | S3 | Video 1 clips cannot be a scene of the creative engine | `media/creative` | OPEN, before the full stage |
| D-19 | S3 | Eight Central Brain runs of 2026-12-20 are still open in Temporal | they wait for a decision that nobody will make | OPEN: decide in the integrated build |
| D-20 | S2 | Migration 0050 marked no internal test client on a database that already holds clients: forced row security on `tenants` hid the rows from the owner role, and the old test passed on an empty set | found by rehearsing 0049 to 0056 on a restored copy of the live data; `migrations/versions/0050_benchmark_limits.py` | FIXED (`3115522`; all five synthetic clients are marked, the test is strict) |

New findings of the browser walks and the final regression are added here and nowhere else.
