"""What each of the 65 roles is for, what it gets and what it hands over (Mission 45; the application's own words).

The locked snapshot holds the names, the owners, the authority, the tools and the tests of the roles. This list adds the three
things it does not hold. ``CentralRegistry`` reads both and refuses to start when a role misses one of them, so a role is never
only a name. A role is a definition, not a running program.
"""

from __future__ import annotations

from typing import NamedTuple

ADDED_FROM = 49  # A01 to A48 carry the approved names; the roles from A49 on were added to them


class Contract(NamedTuple):
    mission: str
    gets: tuple[str, ...]
    gives: tuple[str, ...]


def group(role_id: str) -> str:
    return "approved" if int(role_id[1:]) < ADDED_FROM else "added"


_TEXT = """
A01 | Keeps all brands working on what was approved, and brings what it may not decide to a person. | goals of the owner; advice of the council; results and free capacity of all brands | plan for all brands; who gets how much capacity; question for the owner
A02 | Turns an approved goal into a plan for the quarter, the week and the day. | approved goals; position of the brand; what the audience asks for; free capacity | plan with a version; ordered list of work; expected dates and what they rest on
A03 | Splits a decision into steps and gives each step to the right role. | approved plan; list of roles and abilities; free places; state of the runs | order of the steps; one task per role; start or stop of a step; record of each handover
A04 | Shows a person what speaks for and against a choice before they decide. | checked findings; unusual figures; suggestions; who may decide | choices side by side; entry in the list of decisions; date to look again
A05 | Finds out what was asked for and what worked in earlier years. | reports that may be used; the brand's own archive; approved outside data | figures to compare with; busy and quiet times of the year; list of what is missing
A06 | Notices what is new and says until when it matters. | permitted news and trend sources; calendar of events; earlier patterns | dated finding with its sources; time limit; list of subjects to watch
A07 | Finds subjects that others in the market leave open. | public pages of competitors; questions of the niche; the brand's own pieces | table of who covers what; open subjects to check; list of sources
A08 | Learns what groups of readers need, never what one person does. | permitted group figures; questions; feedback given freely | needs per group; collection of questions; assumptions still to be tested
A09 | Checks where a finding comes from and how old it is before anybody relies on it. | findings with source and date; statements to check; rights of use | result of the check; list of sources; contradictions; corrected finding
A10 | Decides where unpaid effort brings a brand the most. | checked chances; figures per channel; free capacity; goals | goals per channel; ranking of the chances; suggested tests
A11 | Puts checked chances in order by time, fit, effort and value. | checked findings; what the audience wants; earlier results; platforms in use | ordered cards; the reason for each place; person in charge and last day
A12 | Keeps the mix of subjects and formats of a brand in balance. | cards with chances; calendar; pieces in stock; results per format | table of the mix; what is made next and how often; subjects that repeat
A13 | Fits the common strategy to the niche and the character of one brand. | study of the niche; rules of the brand; audience; competitors | handbook for the niche; how the brand differs; first assumptions to test
A14 | Decides what a piece says and what makes it worth reading. | chosen chance; checked facts; audience; editorial rules of the brand | brief for the piece; list of statements; order for the production
A15 | Writes the article, script or caption for the platform it is meant for. | approved brief; checked statements; tone of the brand; length allowed | numbered drafts; cues for pictures; source of each statement; other wordings
A16 | Compares every statement of a piece with its source, apart from the writer. | draft; list of statements; checked sources; text of the finished video | result per statement; corrections; statements that stop the piece
A17 | Arranges approved knowledge so that it can be found again, each client apart. | checked findings; briefs; finished pieces; rights of the sources | entries of the knowledge library; outline of a subject; search words; origin
A18 | Gives the brief one look and one story. | approved brief; style and rights; preferred formats; what can be produced | idea in pictures; order of the scenes; look; list of the parts needed
A19 | Makes the video in the size and form of each platform. | scenes; approved script; pictures and sound; rights | finished video per format; record of how it was made; text of what is said; cover pictures
A20 | Makes pictures, covers and slides that can be read on a small screen. | idea in pictures; colours and type of the brand; text; size | finished pictures; other versions; file that can be edited; list of the exports
A21 | Makes voice, subtitles and other languages easy to understand and free of foreign rights. | approved script; chosen voice and music; list of terms; length | sound files; subtitles; translated script; record of rights and quality
A22 | Looks at the finished picture, sound and film with fresh eyes, apart from those who made it. | finished files; brief; list of parts; size; points of accessibility | report; list of faults; passed or stopped
A23 | Finds out what people search for and where a brand can be found. | permitted search tools; search figures of the own site; subjects | list of search words; what the searcher wants; what was seen in the results; gaps
A24 | Keeps the brand's own website readable for people and search engines. | access to the site; list of pages; report of the crawl | list of faults by weight; suggested change; proof that it helped
A25 | Builds groups of articles that stay useful and are found. | search words; draft; links between pages; earlier figures | outline for search; links and page details; pages to refresh; note on what was changed
A26 | Earns mentions by offering something worth mentioning. | approved material of the brand; niche; places that could mention it | plan; approved letters; list of mentions received
A27 | Decides in which order and where a finished piece goes out. | approved piece; limits of the platforms; calendar; results of the checks | plan for going out; queue per channel; changes of the calendar and why
A28 | Turns an approved piece into the form each platform expects. | approved piece; rules of the platform; title and call to action; tone | version per platform; title and details; checklist; link to the original
A29 | Puts out only what was approved, once, and checks that it arrived. | approved plan; fingerprint of the file; rights of the account; approval | proof with the address; state of the release; record of what went wrong
A30 | Says why a piece is found or not, from what was measured. | figures of the platform; title and details; proof of release; tests | finding; suggested change; versions ready for a test
A31 | Plans what makes people come back of their own accord. | what is known of the audience; approved rhythm; results; feedback | plan for the audience; ideas for a series; signs of growth and trust
A32 | Turns comments and feedback into questions and corrections for the editors. | feedback; permitted comments; rules for comments; knowledge library | summary of the questions; ideas for pieces; comments a person must see
A33 | Plans the way of a reader from one channel to the next, always by their own choice. | groups of readers; role of each channel; approved material; measured visits | map of the way; assumptions; suggested contact points; order for a test
A34 | Decides what a brand wants its readers to do and whether the page behind it is fit for that. | goals of the brand; what readers want; approved pages; rules | goal per subject; rules for the call to action; needs of the page; what counts as success
A35 | Finds the wording and place that invite to the next step. | rules for the call to action; piece; checked page; figures | wordings to choose from; checked links; plan for a test; advice
A36 | Follows from the piece to the result, only as far as consent allows. | numbers of the pieces; visits of the own site; consent; counters of the platforms | way from piece to result; list of proven results; how sure it is; gaps
A37 | Judges the results apart from those who planned and made the work. | agreed goals; list of the figures; tests; state of the sources | report on all brands; request to act; order of the unusual figures; warnings
A38 | Collects the permitted figures and says which are missing or old. | access to the figures of the platforms; own visits; definitions; period | dated figures; finding with its proof; list of missing figures
A39 | Tests one change at a time, with an end that was fixed before. | finding; approved versions; where they may be shown; earlier figures; rules | plan of the test and its approval; who saw what; result; advice for the decision
A40 | Turns what was proven into a better way of working, with a way back. | results of tests; reviews; faults and corrections; present rules | what was learnt; suggested improvement; when to adopt it and when to undo it
A41 | Watches over the rules, apart from those who make and publish. | rules in force; limits of law and brand; approvals; known risks | decision with its reason; warning; table of the rules; stop
A42 | Checks that each way of collecting and publishing is permitted by the platform. | rules of the platform; rights of the source; rights of the account; plan | result per platform; list of permitted ways; limit or stop
A43 | Checks that text, picture, voice and page may be used and say what they must. | statements; origin of the media; licences; use of voice and face; page | proof of rights and notices; corrections; stop until it is clear
A44 | Looks independently at runs, approvals and incidents. | record of the runs; rules; approvals; incidents; who had access | report; weight and what to correct; end of an incident; result of the second test
A45 | Keeps the services running and the queue moving. | state of the services; age of the queue; workers; connections | figures of the operation; advice on capacity; events; plan for maintenance
A46 | Gives everybody only the rights they need and keeps clients apart. | people and their rights; rights of the connections; scope of a task; record | allowed or refused; request to give or take a right; alarm; result of the check
A47 | Brings work back after a failure without doing anything twice. | state of the run; what was already done; error; backups; proofs from outside | plan and proof of the repair; work that a person must see; settled state; test of a backup
A48 | Keeps what was learnt, for the right brand and in the right version. | checked facts; approved decisions; records of tasks; proven results; rights | entries; what a task needs to know; contradictions; origin and time of keeping
A49 | Sets one way of writing instructions for all roles. | descriptions of the roles; rules; abilities of the models and tools; how is tested | standard for instructions; template; what fits together; result of the review
A50 | Looks for better ways to instruct a model. | approved examples; what a model can do; known faults; test results | description of a method; assumptions; cases to test
A51 | Writes a new version of an instruction that removes one known fault. | instruction in use; description of the role; faults; limits of the model; earlier test | new version; what changed and why; request for a test; version to go back to
A52 | Compares the old and the new instruction on the same cases, apart from the author. | both versions; fixed cases; cases nobody has seen; scale; limits | points per version; proof; what became worse; advice
A53 | Decides whether a new instruction may be used, or who must decide it. | change; test results; rights of the role; rules | decision with its reason; weight of the risk; go or stop; question for a person
A54 | Keeps every version of an instruction and knows which one is in use. | approved changes; test results; list of the versions; plan and way back | entry with a version; version in use; proof of the change; what depends on it
A55 | Fits the instructions of the research roles to their sources. | descriptions of these roles; sources; checked findings; faults | parts of an instruction; test cases; suggested new version
A56 | Fits the instructions of the writers and designers to their work. | descriptions of these roles; brief; sizes; faults; approved examples | parts of an instruction; form for the input; suggested test
A57 | Fits the instructions for search and platforms to honest ways of being found. | descriptions of these roles; rules of the platforms; search words; faults | parts of an instruction; test cases; suggested new version
A58 | Fits the instructions about readers and calls to action to consent and trust. | descriptions of these roles; consent; pages; feedback; test cases | parts of an instruction; test cases about trust; suggested new version
A59 | Fits the instructions about figures so that chance is not taken for a cause. | descriptions of these roles; list of the figures; plans of tests; unusual cases | parts of an instruction; scale for figures and tests; suggested new version
A60 | Fits the instructions of the checking and operating roles to safe limits. | descriptions of these roles; rules and rights; course of incidents; forms of the workflows | parts of an instruction; cases of failure and attack; request for a review
A61 | Finds out why something cannot be done yet and whether a new role is really needed. | list of roles and abilities; repeated failures; load; limits | description of the gap; use, split or add a role; draft of the role; what it needs
A62 | Builds a new or changed role that is not used before it was tested. | approved draft; description of the role; standard for instructions; tools and rights | package of the role; list of its rights; test case; difference to before
A63 | Sees when there is too much or too little work for the places there are. | how much comes in and is done; waiting; use of the machine; limits and failures | finding; suggested number of places; when to undo it
A64 | Tests a new or changed role on real tasks and failures, apart from its builder. | package of the role; role in use; unseen tasks; rights; scale of the risk | points; passed or not; proof of the faults; advice for a first small use
A65 | Leads a role from its first small use to its end, always with a way back. | draft; package; test results and approvals; limits; list of the versions | course of the role; proof of start, change or end; result of the first use; record of going back
"""

CONTRACTS: dict[str, Contract] = {}
for _line in _TEXT.strip().splitlines():
    _id, _m, _in, _out = (x.strip() for x in _line.split("|"))
    CONTRACTS[_id] = Contract(_m, tuple(x.strip() for x in _in.split(";")), tuple(x.strip() for x in _out.split(";")))


def problems(role_id: str, *, owner: str | None, authority: str, tests: tuple[str, ...]) -> list[str]:
    """What this role misses: somebody in charge, what it may do, its tests, what it is for, what it gets and gives."""
    c = CONTRACTS.get(role_id)
    found = {"owner": owner, "authority": authority, "tests": tests, "mission": c and c.mission, "input": c and all(c.gets),
             "output": c and all(c.gives)}
    return [f"{role_id}: no {k}" for k, v in found.items() if not v]


__all__ = ["ADDED_FROM", "CONTRACTS", "Contract", "group", "problems"]
