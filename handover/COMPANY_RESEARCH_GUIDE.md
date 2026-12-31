# Company research guide

2026-12-31. For the people who switch it on, approve sources and read what comes back. **PROPOSED** (ADR-0089, beyond RC4), switched off as shipped, and tested on
made-up websites and with a stand-in for the model only. No real website was read for this release.

It reads websites that people approved, from a first day that you choose (for example 1 January 2018) until today, looks again at intervals, and keeps short statements
with their exact words and source. Nothing is used in content before a second person approved the statement.

## Before the first history

| Step | Where | Who |
|---|---|---|
| 1 `BN_RESEARCH_COLLECTION=1` in the form, then `install.sh switch FORM` | server | operator |
| 2 Record of the connector `company_research` | Guardian, Providers | two administrators |
| 3 Name, market, languages, first day, monthly page budget; money only if a model may read | Company intelligence, Configuration | editor or administrator of the client |
| 4 Addresses of the company, authorities, press and competitors | Source Discovery | editor |
| 5 Read the terms of each address, choose the right to read, say whether AI may use it, approve | Source Registry and Approvals | a **second** person |
| 6 Start the history | Historical Backfill | editor |

The page **Intelligence Overview** says at any time what is missing: switched off, no way out, no source approved, paused, or no budget left.

## What it does by itself

- Asks `robots.txt` first, keeps a pause for each site, waits as long as a site asks, and stops at the page budget. More budget goes on where it stopped.
- Keeps the day of an event, of publication, of a change, of discovery and of reading apart. A day that is not known stays unknown.
- Looks again at the interval of the profile. When a page changed, the statements whose words are gone are out of use until a person decides.
- Lets clients take turns, so one long history does not stop the others.

## What people do

- **Knowledge Review Queue**: approve or refuse each statement. Nobody approves their own. A statement from a page that speaks to a program is held and needs a reason.
- **Content Planning Integration**: choose subjects from approved statements. They wait in the topic queue for another person.
- **Ask Company Knowledge**: answers come from approved statements with their sources. Without evidence there is no answer; the question becomes a gap to fill.

## Reading by a model

The fixed rules cost nothing and are the default. A model reads chosen pages only on a person's order. It needs real AI content opened on the server, an amount in the profile,
the client's budget, and "AI may use it" on the source. The amount is reserved before the first call. A sentence that does not stand in the page word for word is dropped.

## What it does not do

- It has no search service, so it finds addresses only through people, site maps, feeds and links. Choosing a search service is a decision of the owner.
- It reads no text in pictures, nothing behind a sign-in or a payment, and no page that forbids it.
- Coverage counts the pages that approved sources list. It says nothing about the rest of the internet.
- It finds two different figures for the same thing. It does not find a contradiction that is only in the words.

## Switch it off

`BN_RESEARCH_COLLECTION=0` and `install.sh switch FORM`. What was read and approved stays. A single source is stopped by withdrawing it: its statements are out of use at once.
