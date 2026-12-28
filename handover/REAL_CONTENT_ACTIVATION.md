# Real AI content on the server

For three people: the **Super Admin** (the owner), a **reviewer** and the **operator** (who runs the server). Written on 28 December 2026.

At the end a person makes real pieces with OpenAI, ElevenLabs and HeyGen from the dashboard, and chosen automations do it on schedule, within amounts that people approved.
**Publishing stays off.** No key ceremony, no signing of files, and nothing to repeat after a normal update.

| Who | Does what | How often |
|---|---|---|
| Operator | two files and two switches on the server | once |
| Super Admin | approves the most that may be spent on this server, on the page **Spending Approvals** | once; again only when the price list, the rules about money or the amounts change, or when an end date was chosen |
| Reviewer | compares the prices and confirms, on the same page | after each approval |
| Super Admin | gives each client its own budget | when a client starts. Its day, week or month begins again by itself |

The reviewer is a real second person: not the Super Admin, not whoever wrote this program or its price list, not an AI. The program checks that account and name differ. The rest is
for the owner to answer for.

## 1. Operator: switch the worker on

The server runs as in [DEPLOYMENT_HANDOVER.md](../DEPLOYMENT_HANDOVER.md) and the existing provider keys are in the form (`install.sh keys`), or a Super Admin
enters them in the application once the worker runs: **Guardian, Providers, Keys**. A key entered there wins over the one in the form. For English and Hindi speech
the form also needs `ELEVENLABS_VOICE_ID_EN` and `ELEVENLABS_VOICE_ID_HI`. **Choose lasting voices:** ElevenLabs ends its default voices on 31 December 2026.

The owner sends two files from the project folder on their computer: `.local/providers.json` (models and prices) and `.local/provider_gateway.json` (which providers are used). They
hold no key. They are not for the public repository.

**A server that is already installed** is updated first, as in [DEPLOYMENT_HANDOVER.md](../DEPLOYMENT_HANDOVER.md) section 10; nothing is installed anew. A form from before this
update does not have the two switches yet: add both lines at its end.

```bash
sudo install -d -m 0700 /root/brain-nexus-setup/activation       # copy the two files into it. They stay there for every later update
sudo nano /root/brain-nexus-setup/server.env                     # BN_REAL_CONTENT_ENABLED=1 and BN_CLIENT_SPENDING_ENABLED=1. The two publishing switches stay 0
cd /srv/brain-nexus/release; I="sudo bash infra/deploy/host/install.example.sh"
$I files /root/brain-nexus-setup/server.env && $I check && $I start && $I health
```

`health` ends with `ok    worker generation takes work`. Nothing can be ordered yet.

## 2. Super Admin: invite the reviewer (once)

**Spending Approvals** (`https://<host>/spending`) → section **Real AI content on this server** → **Invite the reviewer**: first and last name, e-mail address → **Make the invitation**.
This also makes the reviewer's sign-in; without an e-mail service the page shows a password that works once. The link is shown once. Send it only to that person. The reviewer sets a password and an authenticator, then opens the link. Later sign-in: button **Platform administration** on the sign-in page.

## 3. Super Admin: approve

1. Same section → **Approve real AI content**.
2. The most in US dollars for OpenAI, ElevenLabs, HeyGen and for all together; if you want one, an end in days (empty: it counts until somebody ends it).
3. First and last name, tick the sentence, **Approve in my name**.

The section now says **Waiting for the reviewer**. Everything is still closed.

The amounts are for **the whole server, all clients together, counted from its first order on**. A new approval does not start the count again; to spend more, approve a higher amount. The program
allows at most USD 500 for one provider and USD 1,500 together. The development computer keeps its own limits (USD 10 and USD 40). Used there until 28 December 2026: OpenAI USD 1.47,
ElevenLabs USD 0.05, HeyGen USD 2.90. The server does not know about that.

## 4. Reviewer: check and confirm

1. Sign in, open `https://<host>/spending`. Only this section is there; no client is visible.
2. Open the price list. Each provider name opens its official price page. Compare every price, also with what the owner's account pays.
3. Tick the four points only if they are true: prices, amounts, budgets of the clients, how to stop.
4. First and last name, tick the sentence, **Confirm in my name**.

The section says **Open**. If a point is not true, confirm nothing and tell the Super Admin; the server stays closed.

## 5. By itself: the server reads the provider accounts

At its start and once a day the worker reads plan, credits, voices, presenters and balance. These requests are free and order nothing. The presenters and voices then stand in the
Avatar & Voice Studio. The first reading comes within five minutes and can take some more; the section shows when it was. While no reading is younger than 7 days, real voices and presenters are held.
By hand, a person at the server's terminal: `$I read-accounts`.

## 6. Super Admin: rights and money for each client

1. **Avatar & Voice Studio:** "Collections" → **New collection** with the presenter and the voice, open to the client. Then "Own avatars and rights" → **Record a right** for each: brands, languages,
   uses, end date, and where the permission is written down. The likeness or voice of a real person needs that person's signed consent and a second person's approval.
2. **Spending Approvals** → choose the client → **Allow a budget** for each provider: amount for each day, week or month, the most for one piece, an end date if you want one.
3. Only for automations: **Allow an automation to spend**: one automation, one total, an end date if you want one.

HeyGen takes API orders from the prepaid API balance, not from a subscription.

If you want tighter limits: page **Budgets** (Platform). Limits for everything, a provider, a client, a brand, a channel, an automation, a kind of
content or one piece; for a day, a week, a month or between two dates. A budget never allows more than what was approved above. When it is used up,
automations wait and go on by themselves in the next period. The page also shows what each provider costs and which prices are in use.

## 7. The first real piece

**Client Workspace** → choose the brand → "Create content": topic and what is made → **Continue** → "Make it for real" → **What does the real piece cost?** The page shows the highest price, or
everything that is missing and who can give it. Then **Make the real piece** and confirm exactly that amount. This needs an account of the client with the role editor or publisher; that person may be the
one who allowed the budget. Begin in English with one picture post, then a narrated piece, then one with a presenter. The finished piece waits for approval. It is not published.

**Scheduled:** the automation makes its next *scheduled* piece for real once it has its standing approval. A run that somebody starts by hand on the automation page is always a simulation.

## What ends it

| What | Then |
|---|---|
| **End real AI content now** (Super Admin or reviewer) | nothing more is ordered, also for pieces being made. Both decide again to open it |
| The end date, if one was chosen | both decide again |
| The price list changes (`providers.json`) | both decide again, and budgets are allowed again |
| A release that changes the rules about money | the page says so; both decide again. **Any other update changes nothing** |

**Stop in the application:** Super Admin, page **Budgets**, **Emergency stop**: everything, or one provider. It works at once and needs only a reason.
To end it, a Super Admin gives the own name and types RELEASE.

**Stop on the server:** `sudo bn stop worker-generation`. **Switch off:** both switches to `0`, then `$I files …`, `$I start`. Paid files stay. One client only: end its budget.

**On `production`** one more thing is needed: a release that passed both checks of the page Releases (T19 test server, T47 independent check) on this installation, once.

## Two additions, whenever you want them

- **Hindi pieces.** A server makes none until a named person has approved the Hindi wording of the notices that stand on them. The Super Admin, or
  a person of the platform's team with the role *Financial reviewer*, opens **Platform, Compliance Notices**, reads both languages side by side
  and approves or refuses with name, qualification and reason, once for each notice and language, never for each piece. The approval counts until it is
  withdrawn or replaced; an end date is possible. The application keeps the qualification
  as it was stated; nobody checks it there. It counts at once. "Withdraw the approval" also holds finished pieces that are not published yet.
- **Other words for a notice**, for every client or for one brand: "Write a new version" on the same page saves a draft. A second person
  approves it; then it replaces the one before. No update of the software is needed.
- **Finished media also at Cloudinary.** `BN_CLOUDINARY_ENABLED=1` in the form, the keys there or on **Guardian, Providers**, then "Connect" on the page **Media Storage**, once:
  [Cloudinary](PROVIDER_CONFIGURATION_GUIDE.md#cloudinary-private-media-storage).

## What this does not do yet

| Missing | Kind |
|---|---|
| Hindi pieces with a calculated example (a return over years): the note under the figures exists in English only. A server refuses such a piece before anything is ordered | development, then the approval of the wording |
| A filter that lets the worker reach only the three providers. Docker cannot do it | the owner's decision, then development |
| A second provider when one fails | the HeyGen voice exists, but its price is not confirmed |
| Role `billing_approver` at sign-in | development. Until then the Super Admin approves budgets |
| Publishing | see [PUBLISHING_ACTIVATION_GUIDE.md](PUBLISHING_ACTIVATION_GUIDE.md) |

Tried on a fresh machine with invented people and throwaway keys, with the way to the providers blocked: section 1 without the reviewer's account; the approval and the confirmation through the program's own code,
not through the page; the refusals, an update that keeps it open, ending it and switching off. The page was tried with prepared answers. A reviewer's real invitation and sign-in, and real orders from a server, were not tried yet.
**No real order has been made from a server yet.**
