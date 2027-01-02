# Mission 48: the fault scenarios

PROPOSED. Made by `tools/sandbox/m48_matrices.py`; do not edit by hand.

Tests ran on commit `b949861f3253cb410455e0a9dc2d128ebd2a1dec`: throwaway PostgreSQL 16 and Temporal in Docker on a development computer; stand-ins for every outside party; no network. The reviewer of every row is PENDING.
The results of each test are in `M48_FAULT_RESULTS.json`. All tests of the matrices ran on the commit named here. While they ran, test_m39_yt_unit.py and the CI workflow were edited. Three of the test files read that workflow (test_fm7_security.py, test_m45_launch_bundle.py, test_m47_release_rules.py); they were run again on 0a3b92d3d, the commit with the edits, and passed. Files whose tests build on each other were run whole, because they fail when single tests are picked out of them.
A scenario is NOT COVERED as soon as one part of its expected result is not shown, or a test shows that the product does not do it.

## Count

| Status | 52 scenarios | 20 of the intelligence engine (IE-01 to IE-20) |
|---|---|---|
| TESTED OFFLINE | 49 | 19 |
| NEEDS STAGING | 2 | 0 |
| NEEDS NATIVE PLATFORM | 1 | 0 |
| NOT COVERED | 0 | 0 |
| HELD | 0 | 1 |

## Defects

What the scenarios found in the product, and where it stands now. The test of each one failed before its repair.

| ID | What | Place | Repair | Shown by | State |
|---|---|---|---|---|---|
| D1 | A post by hand goes on during an open critical incident | publishing/manual_release.py, _check_item | Ask live_upload._incident there and refuse with INCIDENT_OPEN, for review, GO and posting. | a test that failed before the repair | Repaired (fc5cb4391); its test passes on the commit named above. |
| D2 | A GO from before an incident is good again after it was closed | publishing/live_upload.py, _go; the same in manual_release._check_item | Refuse a GO older than the newest incident of this place (as INCIDENT_SINCE in core/release_center.py). | a test that failed before the repair | Repaired (fc5cb4391); its test passes on the commit named above. |
| D3 | The workers for publishing and generation are not watched | workflows/worker_heartbeat.py, ROLES and _queues | Add both queues when they are switched on. | a test that failed before the repair | Repaired (0b03e7320); its test passes on the commit named above. |
| D4 | A full quota or a refused permission at the check of the YouTube channel is tried again after seconds | publishing/youtube/adapter.py, the except of _token_of_channel in deliver | QUOTA_EXCEEDED with the wait until the new day; a refused permission as ACCOUNT_... so that the engine holds it. | a test that failed before the repair | Repaired (fc5cb4391); its test passes on the commit named above. |
| D5 | The pause YouTube asks for (Retry-After) is not read | publishing/youtube/google_api.py, GoogleApiError; adapter.py | Carry the header, bounded, into retry_after_s of the result. | a test that failed before the repair | Repaired (fc5cb4391); its test passes on the commit named above. |
| D6 | No program compares the version of the tables with its own | app.py, readyz; workflows/worker_main.py | Compare alembic_version with the head of the package: not ready, and a worker does not start. | a test that failed before the repair | Repaired (fc5cb4391); its test passes on the commit named above. |
| D7 | A run without progress is not reported | core/guardian/capacity.py, check; automation_load of migration 0069 | An alert for runs that are older than their limit and still running. | a test that failed before the repair | Repaired (merge 379bed707); its test passes on the commit named above. |
| D8 | The independent watchdog has only stand-in receivers | analytics/watchdog (real receivers are refused) | A real receiver, as in core/guardian/receivers.py, with its own key on the second machine. | m48_watchdog_delivery | Repaired (merge 379bed707); its test passes on the commit named above. |
| D9 | A receiver that failed five times is no alert | core/guardian/receivers.py, deliver | Raise one alert for the receiver, and end it at its next success. | a test that failed before the repair | Repaired (0b03e7320); its test passes on the commit named above. |
| D10 | A schedule without a subject left stays active and says nothing | workflows/automation/store.py, _failure_bookkeeping (only failed runs count) | Pause it, or give it a reason, when all subjects are planned. | a test that failed before the repair | Repaired (fc5cb4391); its test passes on the commit named above. |
| D11 | A text that nobody approved reaches the writer as background (it cannot support a statement) | memory/category_knowledge.py, context_value; agents/central_brain/role_context.py, find | Done on the integration branch in 2586bbd5b: what content is made from asks for approved entries only. | found by lane core; read in the code of this commit; its test is test_m48_intake_path.py on the integration branch | Repaired (2586bbd5b); its test passes on the commit named above. |

## Scenarios

| ID | Condition | Status | Observed | Still needed |
|---|---|---|---|---|
| R1.1 | YouTube gives a permission without the upload scope | TESTED OFFLINE | The connection is refused and given back as a whole, so reading does not work either. That is stricter than the scenario asks. | The scopes of the real consent on the real channel (B-10). |
| R1.2 | A Telegram bot stands in a group and not in the wanted channel | TESTED OFFLINE | A group, a private chat, a wrong key or a bot without the right to post connects nothing. The account is bound to the number of the channel, not to its name. | A real bot and a real channel. |
| R1.3 | The Facebook token belongs to another Page | TESTED OFFLINE | The person chooses exactly one Page; its access is kept only when the platform confirms Page, app and right. A renewal cannot change the Page. | A real Page and the app at Meta. |
| R1.4 | A person posts the approved WhatsApp update to the wrong channel | TESTED OFFLINE | A link of another channel, another file, another person or a time outside the window is refused and the release stays open. | A real channel, and a person who looks at the post. |
| R1.5 | One platform takes another format or size only | TESTED OFFLINE | Each adapter has its own rules; the content of one platform is refused on the account of another. | The same for Telegram and Facebook once they exist; one real file of each format. |
| R1.6 | A client sends the number of a task or file of another client | TESTED OFFLINE | API, tables, workflow and media store refuse; nothing of the owner changed. | The same matrix against the server. |
| R1.7 | Many clients, and one of them is loud | NEEDS STAGING | The rule of the queue is fair on made-up runs. One open release by hand in the whole installation is a limit by design that all clients share. | A measured load on the server: how many clients and runs it carries. |
| R1.8 | The running program is not the one of the signed release | TESTED OFFLINE | Another build means no cleared place: nothing is sent and no release by hand opens. | The same on the server with the signed package. |
| R1.9 | The connection belongs to a test account or another channel than the one to post to | TESTED OFFLINE | The channel is asked again with the token right before the upload. | The real channel (B-10). |
| R1.10 | The token is good but the wanted action or format is not allowed | TESTED OFFLINE | The registered way out, the record of the connector and the permission are each asked. | The list of real permissions for each platform. |
| R1.11 | A Super Admin acts without a second factor | TESTED OFFLINE | Without the second factor the strong roles are taken away for that request. | A new sign-in on the server with a proven second factor (B-08). |
| R1.12 | Automatic collection is off, or nobody approved the source | TESTED OFFLINE | Switched off nothing is asked. Another person has to approve exactly this address. | The way out of the server for approved sources (B-16, lane ops). |
| R1.13 | No approved facts, or their source was withdrawn | TESTED OFFLINE | No media is ordered without an approved note on the subject, a withdrawn note is never found again, pieces made from it are held, and the writer gets approved entries only. | Approved facts of the real brand (B-01). |
| R1.14 | The property is a draft or the second administrator is missing | TESTED OFFLINE | The active property never answers for the draft. Work of the whole brand goes on under the active one. | The activation of the real property by two people (B-02). |
| R1.15 | No budget, a used-up one, or two reservations at once | TESTED OFFLINE | Refused before the call, also at the same moment from two sides. | The budgets of the real installation (B-03). |
| R1.16 | The same person under two accounts, or a needed role is empty | TESTED OFFLINE | Accounts are counted as people. | The named people (B-07, B-13). |
| R2.1 | YouTube took the upload and the answer was lost | TESTED OFFLINE | Looked up and found; one video. | The first private upload on the real channel (B-11). |
| R2.2 | The platform answers that there were too many requests (the scenario names Telegram) | TESTED OFFLINE | The pause a platform names is kept, at most a day; the number of tries is limited and other routes go on. | The real platforms. |
| R2.3 | Facebook refuses the text or the file | TESTED OFFLINE | The post has failed with its reason and is not sent again. A lost picture makes no post. Other routes go on. | A real Page. |
| R2.4 | One route published, one unknown, one failed, one waits for a person | TESTED OFFLINE | Four jobs, four states; repeating all of them made no further video; the unknown one was found by looking it up. Three YouTube channels stand in for YouTube, Telegram and Facebook. | The same with the adapters of Telegram and Facebook. |
| R2.5 | A person posted on WhatsApp, lost the confirmation and starts again | TESTED OFFLINE | The same file or text is refused for the same channel; a similar one waits for another person. | A real channel. |
| R2.6 | A receipt comes twice, late, false or from another client | TESTED OFFLINE | Refused and written down; nothing of another client moves. | Real callbacks of the providers. |
| R2.7 | File, route, words, rights, rule or build change after the GO | TESTED OFFLINE | Asked again before the start and before each part of the upload. | - |
| R2.8 | The permission is taken away between ready and sending | TESTED OFFLINE | Held; the client gets one alert until it is connected again. | A real permission taken away at Google. |
| R2.9 | A right of a source, voice or picture ends after the production | TESTED OFFLINE | The gate refuses also when no sweep ran. | The real end dates of voice and presenter (B-04, B-05). |
| R2.10 | A hidden order in a document or in the output of a tool | TESTED OFFLINE | Set apart, never found by a search, a person is told; inner addresses are refused; keys do not reach the log. | - |
| R2.11 | Two jobs reserve the last money at the same time | TESTED OFFLINE | 120 connections at once for 50 places: exactly 50 got one. | - |
| R2.12 | A paid request was accepted, the answer was lost, the figures come in parts or twice | TESTED OFFLINE | The money stays reserved; a late answer counts once. | A real bill of a provider. |
| R2.13 | The permission of YouTube ends, or the Google project is still in testing | NEEDS NATIVE PLATFORM | An ended permission is shown and holds the channel. Whether Google ends a permission after seven days cannot be shown here. | The Google project in production, and a connection that is older than seven days. |
| R2.14 | The upload was accepted and then processing stalls, fails, or it stays private | TESTED OFFLINE | Waiting, locked private and more visible than approved are told apart. | A real private upload; the audit of the Google project for public videos. |
| R2.15 | The WhatsApp channel is wrong or old, the post was removed, or a file of another client is used | TESTED OFFLINE | Another channel, file or client is refused. WhatsApp offers no way to ask whether a post is still there: a person looks and records it. | A real channel; who looks again after the post, and when. |
| R2.16 | The Telegram bot lost its rights, stands in a group, or the file is refused | TESTED OFFLINE | What was lost after the approval holds the post, a refused photo ends the job, and nothing goes to another target. | A real bot and channel. |
| R2.17 | Facebook: wrong Page, still a draft or planned, refused, or the file is still processed | TESTED OFFLINE | A reel counts only when the platform says that it is there. A post that differs from what was approved is no success. A lost answer is looked up and never sent again. | A real Page. |
| R2.18 | A permission ends exactly at the sending, or two clocks disagree, India and UTC | TESTED OFFLINE | A worker ten minutes behind or one hour ahead of the database sent nothing it must not send. | The clock service of the server. |
| R2.19 | A script names a live price without a licensed source and time | TESTED OFFLINE | Held and named; a lesson passes. No supplier is connected. | A licensed supplier (B-17). |
| R3.1 | A worker is up but reaches neither database nor provider; the queue grows old | TESTED OFFLINE | Old waiting work is one alert that gets worse and ends. Every worker that is switched on is watched. | The installed monitoring (B-21). |
| R3.2 | The worker dies after the sending and before its record | TESTED OFFLINE | Killed at each step: at most one video. | The same on the real channel (B-06). |
| R3.3 | A backup from before a real receipt is put back | TESTED OFFLINE | Everything that was open is held after a restore; nothing went out or was paid twice. | A restore on the server with its own backup. |
| R3.4 | A change of the tables fails, or program, worker and tables do not fit | TESTED OFFLINE | The update goes back by itself, also when the power goes at any command (stand-in server). A program on tables of another version is not ready and a worker does not start. | The rehearsal of the release and an update on the server (B-20). |
| R3.5 | The alert way and the application fail together, and nobody answers | NEEDS STAGING | The watchdog runs alone, tells the first person itself and, without an answer, the second. A receiver that is down stops nothing. | Two named people, the watchdog on a second machine, and one alert that is really answered (B-21). |
| R3.6 | A serious incident opens after the GO or during the trial | TESTED OFFLINE | Uploads of the application and posts by hand stop at review, GO and posting. A GO from before the incident is not enough afterwards. | The same with a real incident on the server. |
| R3.7 | A public post is corrected or deleted later | TESTED OFFLINE | A person records what they saw, with a proof and a time; both records stay. | A real correction on a real post. |
| R3.8 | A test fails and the program that runs it says success, or a proof is missing | TESTED OFFLINE | A planted failing test ends the runner with an error; a job that did not run counts as missing. | The run of the final commit on GitHub. |
| R3.9 | Old state brings an ended approval back after a new release | TESTED OFFLINE | Stays ended after a restore and after going back to an older release. | A restore on the server. |
| R3.10 | A client is deleted or loses rights while work, copies and search entries remain | TESTED OFFLINE | Every table named by the rules is counted before and after; the other client keeps all of its data. | A deletion with a copy on the server and with the outside media store. |
| R3.11 | Name, certificate or key changes while a worker uses the old way | TESTED OFFLINE | A withdrawn key closes the provider at once; a redirect is not followed. | A certificate that is renewed on the server. |
| R3.12 | Many faults of the platform, a refused sign-in, a full quota | TESTED OFFLINE | Each fault has its own end, for the paid providers and for YouTube, at the upload and at the check of the channel. | The real platforms. |
| R3.13 | Program, worker and tables come from different releases; a change of the tables stops halfway | TESTED OFFLINE | Another build cannot send for real. A program that meets tables of another version is not ready, and its worker does not start. | An update on the server (B-20). |
| R3.14 | The sign of life is fresh but nothing goes on; one client fills the queue | TESTED OFFLINE | Waiting work, missed times and runs without progress are reported, each to its own client, and the queue is fair. | A measured load on the server (B-21). |
| R3.15 | The first alert way fails, nobody answers, the second contact is old | TESTED OFFLINE | The second receiver gets each notice although the first is down, and a receiver that no longer works is an alert itself. | Two real receivers and one answered alert (B-21). |
| R3.16 | A fault with a broken pause, a late callback or callbacks in the wrong order | TESTED OFFLINE | Eight broken pauses and seven broken answers: one try each, a normal pause, no video. | - |
| R3.17 | The list of 20 subjects is used up and nothing fills it | TESTED OFFLINE | Each run is held with its reason, nothing is made, and the schedule itself says that it has no subject left. | Approved subjects of the real brand (B-18). |
| IE-01 | Retrieval across companies | TESTED OFFLINE | A person or question of another client finds nothing: pages, statements and answers are bound to the client and the brand by the tables themselves. | Two real clients. |
| IE-02 | Edges of a date range | TESTED OFFLINE | The first and the last second belong to the range, in the time zone of the reader. | None. |
| IE-03 | Unknown date of publication | TESTED OFFLINE | A page without a date is kept, marked as undated, and counted apart. No date is guessed. | None. |
| IE-04 | Orders hidden in documents | TESTED OFFLINE | The statement is held and a person has to give a reason to approve it. A page with a credential is not kept. | None. |
| IE-05 | Redirects that nobody approved | TESTED OFFLINE | The redirect is not followed and the page is named with the reason. | None. |
| IE-06 | The same thing collected twice | TESTED OFFLINE | The same address or the same text is kept once. Another first day reads only what is new. | None. |
| IE-07 | Content of a source that changed | TESTED OFFLINE | A changed page is a new version; a statement whose words are gone is out of use until a person decides. | None. |
| IE-08 | Rights of a source taken away | TESTED OFFLINE | What the source brought is out of use at once and stays in the history. | A real owner of rights who takes them back. |
| IE-09 | Money used up at the same moment | TESTED OFFLINE | The limit is reserved before a call. Two orders in one moment become one, and the money of the other is free again. | A paid run that people allowed. |
| IE-10 | A long backfill that is interrupted | TESTED OFFLINE | The parts that are done stay done; the work goes on with the next part. | A long history on the server. |
| IE-11 | Restart of a worker | TESTED OFFLINE | Another worker takes the part over and nothing is read twice. | A restart on the server. |
| IE-12 | A part of a document cannot be read | TESTED OFFLINE | The file is named with its reason; the others are read. Text in pictures is not read. | None. |
| IE-13 | Embedding fails | TESTED OFFLINE | The statement still waits and can be approved later. The index is made on this computer without a provider. | A real embedding provider, if one is chosen. |
| IE-14 | The search service limits requests | HELD | A website that says wait is left alone as long as it says. There is no search service: addresses come from people, site maps and feeds. | A search provider is a decision of the owner; then the same test for it. |
| IE-15 | Very large history | TESTED OFFLINE | 60,000 pages and 24,000 statements: every view answers and its numbers are whole. One client does not stop the others. | A measured load on the server. |
| IE-16 | Knowledge that is out of date | TESTED OFFLINE | A statement ends after its time and is not used any more. | None. |
| IE-17 | Facts that contradict each other | TESTED OFFLINE | Both stand side by side with their sources; a person decides. The comparison looks at statements about the same thing with different figures; contradictions in words alone are not found. | Statements of a real company. |
| IE-18 | Collection is cancelled | TESTED OFFLINE | The work ends and what was read stays. | None. |
| IE-19 | Deletion of the client | TESTED OFFLINE | Every table the rules name is empty afterwards, and a table without a rule stops the deletion. The client of this test had no company research of its own. | A deletion of a client with a history. |
| IE-20 | A subject approved without a person | TESTED OFFLINE | A subject from the research waits in the queue. Only another person approves it. | None. |
