"""Sandbox educational copy playbook (Mission 41 Lane C, operator-approved beyond RC4; sandbox, pre-T00).

Deterministic copy for the briefs when no approved script is supplied. Status: SANDBOX TEXT, PENDING compliance-owner
review; every statement here is general financial education (no product, no recommendation, no return promise, no
market data). Numbers never appear in this text: a figure on screen comes only from a ``finance`` calculation, and
``{n}`` in a checklist hook is the count of items actually shown; a number-led hook is built from the verified figures
when the topic has a calculation. In the
claim ledger these statements are supported by ``knowledge:sandbox_playbook:<topic>`` (brand knowledge only, so they
still need human review; nothing here is a verified claim). A caller can replace any of it with an approved script
(``CopyOverride``), which is checked by the same compliance rules.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

STATUS = "SANDBOX_TEXT_PENDING_COMPLIANCE_REVIEW"


@dataclass(frozen=True)
class Point:
    title: str
    text: str
    narration: str


@dataclass(frozen=True)
class Topic:
    key: str
    label: str
    match: tuple[str, ...]
    kicker: str
    objective: str
    audience_label: str
    audience_description: str
    audience_level: str
    questions: tuple[str, ...]
    angles: tuple[str, ...]
    hooks: dict[str, str]
    headline: str
    highlight: str
    key_message: str
    points: tuple[Point, ...]
    myth: str
    fact: str
    fact_why: str
    checklist: tuple[str, ...]
    takeaway: str
    cta: str
    calc: tuple[str, dict[str, float]] | None = None
    alt_calc: tuple[str, dict[str, float]] | None = None
    sides: tuple[tuple[str, tuple[str, ...]], ...] = field(default_factory=tuple)  # qualitative comparison
    concept: str = ""
    shorts: tuple[str, ...] = ()  # thumbnail lines: read at a glance in a feed


TOPICS: dict[str, Topic] = {t.key: t for t in (
    Topic(
        key="sip_compounding", label="SIP and compounding", match=("sip", "compound", "systematic investment"),
        kicker="SIP basics", objective="explain_concept",
        audience_label="First-time investors with a regular income",
        audience_description="Salaried readers who want to invest a fixed amount every month and wonder why early "
                             "growth looks slow.", audience_level="new",
        questions=("How much do I need to start a SIP?", "Why does a SIP look slow at first?"),
        angles=("Time, not the starting amount, does most of the work in a SIP.",
                "Growth in a SIP is back-loaded: the later years add the most.",
                "The cost of waiting is larger than most people expect."),
        hooks={"question": "Why does a SIP feel slow in the first few years?",
               "contrast": "The first years feel slow. The later years do the heavy lifting.",
               "number_led": "One habit, a long horizon and three phases of growth.",
               "myth": "Myth: you need a big amount to start a SIP.",
               "scenario": "Two friends start the same SIP, years apart.",
               "checklist": "{n} checks before you start a SIP."},
        headline="Time does more of the work than the amount you start with", highlight="Time does more",
        key_message="Starting early and staying consistent matters more than the size of the first instalment.",
        points=(Point("Start with what you can sustain", "A smaller amount paid every month beats a larger one you stop.",
                      "Pick an amount you can keep paying through a tight month: consistency matters more than size."),
                Point("Let compounding run", "Growth earns growth, so the later years add the most.",
                      "Each instalment keeps compounding, which is why the curve bends upward in the later years."),
                Point("Step up with your income", "Raise the instalment when your income rises.",
                      "A small yearly step-up keeps the plan in line with your income without straining the budget."),
                Point("Review, do not react", "Check once a year instead of after every market move.",
                      "Markets move every day. A yearly review keeps decisions tied to your goals, not to headlines.")),
        myth="You need a large amount to start investing.",
        fact="A modest monthly amount, started early and kept going, can build a meaningful corpus.",
        fact_why="Time in the plan matters more than the size of the first instalment.",
        checklist=("Emergency fund set aside first", "An amount you can sustain every month",
                   "A goal and a time horizon", "A yearly review date in the calendar", "Scheme costs understood"),
        takeaway="Start with an amount you can keep paying, then give it time.",
        cta="Save this explainer for your next review.",
        calc=("sip_growth", {"monthly_amount": 5000, "annual_rate_pct": 10, "years": 20}),
        alt_calc=("cost_of_delay", {"monthly_amount": 5000, "annual_rate_pct": 10, "years": 25, "delay_years": 5}),
        concept="a slow, steady climb that steepens over time",
        shorts=("Small start. Long runway.", "Why SIPs feel slow at first", "Time beats amount")),
    Topic(
        key="inflation", label="Inflation and savings", match=("inflation", "purchasing power", "buying power", "cash"),
        kicker="Money basics", objective="correct_misconception",
        audience_label="Savers who keep most of their money in cash",
        audience_description="Careful savers who see a stable balance as safe and have not priced in rising costs.",
        audience_level="new",
        questions=("Is money in a savings account safe from inflation?",),
        angles=("Inflation quietly shrinks what idle cash can buy.",
                "The real question is what your money can buy later, not how much it is.",
                "Rising prices are a cost of holding cash."),
        hooks={"question": "What does inflation do to money that sits idle?",
               "contrast": "The number stays the same. What it buys does not.",
               "number_led": "Years of rising prices, one quiet cost.",
               "myth": "Myth: money in the bank keeps its value.",
               "scenario": "Same balance, years apart: what changes is what it buys.",
               "checklist": "{n} checks to keep inflation in view."},
        headline="The number stays the same. What it buys shrinks.", highlight="What it buys shrinks",
        key_message="Plan in real terms: what money can buy matters more than the balance.",
        points=(Point("Prices compound too", "Inflation grows on itself, just like returns.",
                      "A steady rise in prices compounds year after year, so its effect grows over long periods."),
                Point("Idle cash loses ground", "Money earning less than inflation buys less each year.",
                      "When savings earn less than the rate at which prices rise, their buying power falls even "
                      "though the balance does not."),
                Point("Plan in real terms", "Set goals in today's money, then adjust for inflation.",
                      "Writing a goal in today's money and adjusting it for inflation gives a more honest target."),
                Point("Match money to time", "Short-term needs and long-term goals need different homes.",
                      "Money needed soon and money for distant goals do different jobs, so they are usually kept "
                      "differently.")),
        myth="Money kept in a bank account keeps its value.",
        fact="A balance can stay the same while what it buys falls every year.",
        fact_why="Rising prices reduce the buying power of money that earns less than inflation.",
        checklist=("Know the inflation rate you plan with", "Goals written in today's money",
                   "Emergency fund in cash, not all savings", "A yearly review of the plan"),
        takeaway="Plan for what your money needs to buy, not just how much it is.",
        cta="Save this explainer for your next review.",
        calc=("inflation_erosion", {"amount": 100000, "inflation_pct": 6, "years": 20}),
        concept="the same object getting smaller while its label stays the same",
        shorts=("Same money. Buys less.", "What inflation takes", "Is idle cash safe?")),
    Topic(
        key="emergency_fund", label="Emergency fund", match=("emergency", "safety net", "buffer", "contingency"),
        kicker="Money basics", objective="build_habit",
        audience_label="Earners building their first financial safety net",
        audience_description="Young earners with new investments and no cash buffer for surprises.",
        audience_level="new",
        questions=("How big should an emergency fund be?",),
        angles=("An emergency fund protects your investments from your emergencies.",
                "Liquidity first, returns second.", "Size the fund from expenses, not income."),
        hooks={"question": "What happens to your plan when an expense arrives without warning?",
               "contrast": "Investments are for goals. Emergencies need cash you can reach.",
               "number_led": "Months of expenses, one quiet safety net.",
               "myth": "Myth: an emergency fund is money doing nothing.",
               "scenario": "A sudden bill arrives. Where does the money come from?",
               "checklist": "{n} steps to build an emergency fund."},
        headline="Your emergency fund protects your investments from your emergencies",
        highlight="protects your investments",
        key_message="A cash buffer sized from essential expenses keeps long-term plans from being interrupted.",
        points=(Point("Size it from expenses", "Count months of essential spending, not income.",
                      "Start from essential monthly expenses: rent, food, bills and loan payments."),
                Point("Keep it reachable", "The money should be available within a day or two.",
                      "An emergency fund is useful only if you can reach it quickly and without penalties."),
                Point("Build it in steps", "Start with one month, then grow it month by month.",
                      "A fund built in steps is easier to keep going than one large transfer."),
                Point("Refill after use", "Top it up again before restarting other goals.",
                      "After an emergency, rebuilding the fund comes before new investments.")),
        myth="An emergency fund is money doing nothing.",
        fact="It is insurance for your plan: it keeps you from selling investments at a bad time.",
        fact_why="Without a buffer, an urgent expense can force a sale at the worst moment.",
        checklist=("Essential monthly expenses listed", "A target of three to six months",
                   "Kept where you can reach it quickly", "Separate from spending money", "Refilled after every use"),
        takeaway="Build the buffer first: it keeps the rest of the plan on track.",
        cta="Save this checklist for later.",
        calc=("emergency_fund", {"monthly_expenses": 40000, "months": 6}),
        concept="a sturdy base layer under everything else",
        shorts=("Build this fund first", "Ready for a surprise bill?", "Your plan's safety net")),
    Topic(
        key="expense_ratio", label="Costs and returns", match=("expense ratio", "cost", "fees", "ter"),
        kicker="Costs matter", objective="compare_options",
        audience_label="Investors comparing funds for the first time",
        audience_description="Readers choosing between similar funds who look at past returns before costs.",
        audience_level="building",
        questions=("Does a small difference in fund costs matter?",),
        angles=("Small yearly costs compound into large differences.",
                "Cost is one of the few things an investor controls.",
                "Compare costs before comparing past returns."),
        hooks={"question": "How much can a small yearly cost take over the long run?",
               "contrast": "The cost looks small each year. Over decades, it does not.",
               "number_led": "Two cost levels, one long horizon, one gap.",
               "myth": "Myth: a one-point cost difference is too small to matter.",
               "scenario": "Two identical portfolios, one difference: the yearly cost.",
               "checklist": "{n} questions to ask about costs."},
        headline="Small yearly costs grow into large differences", highlight="large differences",
        key_message="Costs are charged every year, so they compound against the investor; compare them first.",
        points=(Point("Costs compound", "A yearly cost is taken every year, so it compounds against you.",
                      "A cost taken every year also reduces the base for next year's growth."),
                Point("Compare like with like", "Check the total expense ratio of similar funds side by side.",
                      "Comparing the total expense ratio of similar funds shows what each one charges."),
                Point("Plans can differ", "Plans of the same fund can carry different costs.",
                      "The same fund can offer plans with different expense ratios, so check which plan you hold."),
                Point("Read the documents", "Costs and exit loads are disclosed in the scheme documents.",
                      "The scheme documents list costs and exit loads: read them before you invest.")),
        myth="A small cost difference is too small to matter.",
        fact="Over long periods, a gap of one percentage point a year compounds into a large difference.",
        fact_why="Every year's cost reduces the base on which the next year grows.",
        checklist=("Total expense ratio checked", "Plan type compared", "Exit load understood",
                   "Costs compared with similar funds"),
        takeaway="Check what a fund costs before you check what it returned.",
        cta="Save this explainer for your next review.",
        calc=("expense_ratio_drag", {"amount": 500000, "gross_rate_pct": 10, "cost_a_pct": 0.5, "cost_b_pct": 1.5,
                                     "years": 20}),
        concept="two paths that start together and slowly drift apart",
        shorts=("Small cost. Big gap.", "The cost that compounds", "Check costs first")),
    Topic(
        key="diversification", label="Diversification", match=("diversif", "asset allocation", "spread", "risk"),
        kicker="Risk basics", objective="explain_concept",
        audience_label="Investors holding most of their money in one asset",
        audience_description="Readers whose savings sit in one asset type or in several funds that overlap.",
        audience_level="building",
        questions=("Is owning many funds the same as being diversified?",),
        angles=("Diversification manages risk; it does not remove it.",
                "Spreading money across assets reduces dependence on any single outcome.",
                "Balance is a plan, not a prediction."),
        hooks={"question": "What happens to a portfolio when one investment has a bad year?",
               "contrast": "Concentration feels confident. Diversification feels calm.",
               "number_led": "Three asset types, one steadier ride.",
               "myth": "Myth: owning more funds means you are diversified.",
               "scenario": "Two portfolios face the same bad year.",
               "checklist": "{n} checks for a balanced portfolio."},
        headline="Diversification spreads risk; it does not remove it", highlight="spreads risk",
        key_message="Spreading money across different kinds of assets reduces dependence on any one outcome.",
        points=(Point("Spread across asset types", "Equity, debt and cash behave differently.",
                      "Different asset types respond differently to the same events, which can soften the swings."),
                Point("Avoid overlap", "Several funds holding the same stocks add little.",
                      "Funds that hold the same stocks move together, so owning many of them adds little balance."),
                Point("Rebalance on a schedule", "Bring the mix back to plan once a year.",
                      "A yearly rebalance brings the mix back to the plan instead of letting it drift."),
                Point("Match the mix to the goal", "The time horizon shapes how much risk a goal can carry.",
                      "Goals that are years away can usually carry more ups and downs than goals that are close.")),
        myth="Owning more funds means you are diversified.",
        fact="Funds that hold the same stocks move together; real diversification means different kinds of assets.",
        fact_why="Overlap concentrates risk even across many funds.",
        checklist=("Mix across asset types", "Overlap between funds checked", "A rebalancing date set",
                   "Mix matched to each goal's horizon"),
        takeaway="Spread risk on purpose, then rebalance on a schedule.",
        cta="Save this checklist for later.",
        sides=(("Concentrated", ("One outcome decides the result", "Bigger swings in a bad year")),
               ("Diversified", ("Different assets can offset each other", "Smaller swings, steadier progress"))),
        concept="several different shapes balancing each other",
        shorts=("More than one basket", "One bad year. Two outcomes.", "Spread the risk")),
    Topic(
        key="goal_planning", label="Goal-based planning", match=("goal", "planning", "target", "retire", "education"),
        kicker="Goal planning", objective="plan_goal",
        audience_label="Families planning for a goal five or more years away",
        audience_description="Households with a clear future expense and no written plan for it.",
        audience_level="building",
        questions=("How much should I set aside each month for a goal?",),
        angles=("A goal with a date and an amount is a plan; without them it is a wish.",
                "Work backwards from the goal to the monthly amount.",
                "Different goals need different time horizons."),
        hooks={"question": "How much do you need to set aside each month for a goal?",
               "contrast": "A wish has no date. A goal does.",
               "number_led": "One goal, one date, one monthly number.",
               "myth": "Myth: planning only matters for large goals.",
               "scenario": "Two goals, two horizons, two different plans.",
               "checklist": "{n} steps to turn a wish into a goal."},
        headline="Give every goal a date and an amount", highlight="a date and an amount",
        key_message="Writing down the goal, its date and its cost turns it into a monthly step you can take.",
        points=(Point("Name the goal", "Write down what it is for and when you need it.",
                      "A goal becomes real when it has a purpose and a date written next to it."),
                Point("Price it in today's money", "Then adjust it for inflation over the horizon.",
                      "Estimate the cost in today's money first, then adjust it for rising prices."),
                Point("Work back to a monthly amount", "Spread the target over the months you have.",
                      "Working back from the target gives the monthly amount the goal needs."),
                Point("Review every year", "Update the plan when income or the goal changes.",
                      "A yearly review keeps the plan in step with your income and the goal itself.")),
        myth="Planning only matters for large goals.",
        fact="Any goal with a date benefits from a monthly amount set aside for it.",
        fact_why="Small regular amounts make goals reachable without strain.",
        checklist=("Goal written with a date", "Target in today's money", "Adjusted for inflation",
                   "Monthly amount set", "Yearly review planned"),
        takeaway="Turn each wish into a goal with a date, an amount and a monthly step.",
        cta="Save this plan template for later.",
        calc=("sip_growth", {"monthly_amount": 10000, "annual_rate_pct": 8, "years": 10}),
        concept="a path of steps leading to a clear destination",
        shorts=("Give your goal a date", "A wish or a plan?", "From goal to monthly step")),
    Topic(
        key="candlesticks", label="Reading a price candle", match=("candlestick", "price candle"),
        kicker="Chart basics", objective="explain_concept",
        audience_label="People reading their first price chart",
        audience_description="New readers of charts who see coloured bars and do not know what each part stands for.",
        audience_level="new", questions=("What does one candle show?", "Why do candles have thin lines?"),
        angles=("One candle summarises a whole period in four prices.",
                "The thin lines show how far the price travelled and came back."),
        hooks={"question": "What does one candle really tell you?",
               "contrast": "Four prices. One shape.",
               "myth": "Myth: one candle tells you what comes next.",
               "scenario": "Two candles, the same range, a very different story.",
               "checklist": "{n} things to read in a candle."},
        headline="One candle, four prices", highlight="four prices",
        key_message="A candle shows where the price opened, closed and how far it travelled in between.",
        points=(Point("Read the body", "It runs from the opening price to the closing price.",
                      "The thick body runs from the opening price to the closing price of the period."),
                Point("Read the thin lines", "They mark the highest and the lowest price.",
                      "The thin lines above and below mark the highest and the lowest price reached."),
                Point("Check the colour", "It shows whether the close was above or below the open.",
                      "The colour only says whether the period closed above or below its opening price."),
                Point("Mind the period", "The same shape means less on a short period.",
                      "A candle covers a chosen period, and a short period carries more noise.")),
        myth="One candle tells you what the price does next.",
        fact="A candle describes a period that is over. It carries no forecast.",
        fact_why="It is a record of four prices, nothing more.",
        checklist=("Which period does it cover?", "Where did it open?", "Where did it close?",
                   "How long are the thin lines?", "What did the candles before it show?"),
        takeaway="Read a candle as a summary of the past, not as a forecast.",
        cta="Save this for your next chart.", concept="two price candles with their parts laid out side by side",
        shorts=("One candle, four prices", "How to read a candle")),
    Topic(
        key="support_resistance", label="Support and resistance", match=("support and resistance", "support level", "resistance"),
        kicker="Chart basics", objective="explain_concept",
        audience_label="Learners who can already read a price chart",
        audience_description="Learners who draw lines on charts and expect the price to stop exactly there.",
        audience_level="building", questions=("Why do prices often turn in the same area?", "Are these levels exact?"),
        angles=("Think in areas, not in exact lines.", "An area matters because many people remember it."),
        hooks={"question": "Why does the price turn in the same area again?",
               "contrast": "Not a wall. An area.",
               "myth": "Myth: a support level never breaks.",
               "scenario": "The price has turned here before. What does that tell you?",
               "checklist": "{n} checks before you trust a level."},
        headline="Support and resistance are areas, not lines", highlight="areas, not lines",
        key_message="Support is an area where falls have paused before; resistance is where rises have paused.",
        points=(Point("Support", "An area where earlier falls slowed down or turned.",
                      "Support is an area where earlier falls slowed down or turned around."),
                Point("Resistance", "An area where earlier rises slowed down or turned.",
                      "Resistance is an area where earlier rises slowed down or turned around."),
                Point("Areas can fail", "A level that held before can break at any time.",
                      "A level that held before can break at any time, so it is never a promise."),
                Point("Look for repeats", "Several separate turns say more than one.",
                      "An area with several separate turns says more than a single touch.")),
        myth="A support level never breaks.",
        fact="Levels describe past turns. They break without notice.",
        fact_why="They mark where people acted before, not where they must act again.",
        checklist=("Several separate turns in the area", "Drawn as an area, not a line", "Visible on a longer period too",
                   "A plan for the case that it breaks"),
        takeaway="Mark areas, expect them to fail sometimes, and plan for that.",
        cta="Save this for your next chart.", concept="a price line moving between two areas",
        shorts=("Areas, not lines", "Do levels really hold?")),
    Topic(
        key="moving_average", label="Moving averages", match=("moving average",),
        kicker="Chart basics", objective="explain_concept",
        audience_label="Learners adding their first line to a chart",
        audience_description="Learners who add an average line and expect it to call the turning points.",
        audience_level="building", questions=("What does the average line show?", "Why does it react late?"),
        angles=("An average trades speed for calm.", "The line follows the price; it never leads it."),
        hooks={"question": "What does the smooth line on a chart mean?",
               "contrast": "The price jumps. The average follows.",
               "myth": "Myth: a moving average shows what comes next.",
               "scenario": "Same chart, two average lines, two different stories.",
               "checklist": "{n} checks before you read an average line."},
        headline="A moving average shows direction, late", highlight="direction, late",
        key_message="A moving average smooths past prices so the direction is easier to see, but with a delay.",
        points=(Point("It smooths", "Each point is the average of the latest prices.",
                      "Each point on the line is the average of the latest prices."),
                Point("It lags", "A turn shows up after it has happened.",
                      "Because it uses past prices, a turn shows up after it has already happened."),
                Point("Length changes it", "A longer average is calmer and later.",
                      "A longer average is calmer and reacts later. A shorter one is faster and noisier."),
                Point("Sideways markets confuse it", "Crossings without direction mean little.",
                      "In a sideways market the price crosses the line again and again without a direction.")),
        myth="A moving average predicts the next move.",
        fact="It is made only of past prices, so it can only follow.",
        fact_why="Smoothing makes the past easier to read. It adds no new information.",
        checklist=("Which length is used?", "Is the market moving or sideways?", "What do the prices themselves show?",
                   "What would prove the idea wrong?"),
        takeaway="Use an average to see direction, never as a forecast.",
        cta="Save this for your next chart.", concept="price candles above a smoothed average line",
        shorts=("The line that follows", "Why averages react late")),
    Topic(
        key="risk_reward", label="Risk and reward", match=("risk and reward", "risk-reward", "risk to reward", "risk reward"),
        kicker="Risk basics", objective="explain_concept",
        audience_label="Learners who plan trades on paper",
        audience_description="Learners who look at the possible gain first and at the possible loss last.",
        audience_level="building", questions=("What do I lose if I am wrong?", "How often does the plan have to work?"),
        angles=("Write down the loss before the gain.", "The ratio says nothing about how likely each side is."),
        hooks={"question": "What do you lose if the idea is wrong?",
               "contrast": "Everyone plans the gain. Plan the loss first.",
               "myth": "Myth: a good ratio makes a good plan.",
               "scenario": "Two plans with the same gain and very different losses.",
               "checklist": "{n} things to write down first."},
        headline="Plan the loss before you look at the gain", highlight="Plan the loss",
        key_message="Risk and reward compares what a plan could lose with what it could gain, before it starts.",
        points=(Point("Start with the loss", "Decide what being wrong may cost.",
                      "Start with the loss: decide what being wrong may cost before anything else."),
                Point("Then the gain", "Name a realistic outcome, not a hope.",
                      "Then name a realistic gain. A hope is not a plan."),
                Point("Compare the two", "The gain should justify the loss you accept.",
                      "Compare the two sides. The gain should justify the loss you accept."),
                Point("Remember the odds", "A large gain that rarely happens may still lose.",
                      "A ratio says nothing about the odds. A large gain that rarely happens may still lose.")),
        myth="A good ratio makes any plan a good plan.",
        fact="The ratio compares amounts. It does not tell you how likely each one is.",
        fact_why="Size and likelihood are two separate questions.",
        checklist=("The loss you accept, in writing", "The point where the idea is wrong", "A realistic gain",
                   "How often it has to work", "Costs included"),
        takeaway="Write the loss first. If it is too large, there is no plan.",
        cta="Save this for your planning.", concept="a planned gain area above a smaller planned loss area",
        shorts=("Plan the loss first", "What if you are wrong?")),
    Topic(
        key="position_sizing", label="Position sizing", match=("position siz", "position-siz"),
        kicker="Risk basics", objective="explain_concept",
        audience_label="Learners who choose an amount by feeling",
        audience_description="Learners who pick the size of a position first and think about the loss later.",
        audience_level="building", questions=("How large should one position be?", "Why keep most of it aside?"),
        angles=("Size decides how much one mistake costs.", "Small positions keep you able to learn."),
        hooks={"question": "How much can one wrong idea cost you?",
               "contrast": "The idea gets the attention. The size decides the damage.",
               "myth": "Myth: a strong idea deserves a large position.",
               "scenario": "The same mistake, two sizes, two very different days.",
               "checklist": "{n} steps to a sensible size."},
        headline="Size decides what one mistake costs", highlight="Size decides",
        key_message="Position sizing limits how much of the whole one wrong idea can cost.",
        points=(Point("Set a limit", "Decide the small part one idea may lose.",
                      "Decide first how small a part of the whole one idea may lose."),
                Point("Find the exit", "Know where the idea is proven wrong.",
                      "Know the point where the idea is proven wrong, before you begin."),
                Point("Work back to the size", "A wider distance means a smaller position.",
                      "Work back from there. A wider distance means a smaller position."),
                Point("Keep it the same", "Do not change the limit after a win or a loss.",
                      "Keep the limit the same after a win and after a loss.")),
        myth="A strong idea deserves a large position.",
        fact="Strong ideas are wrong too. The size decides what that costs.",
        fact_why="Confidence does not change the outcome. Size does.",
        checklist=("A fixed limit for one idea", "The point where it is wrong", "A size worked out from both",
                   "The same limit next time"),
        takeaway="Choose the loss you can live with, then work out the size.",
        cta="Save this for your planning.", concept="a circle with one small part moved out",
        shorts=("Size decides the damage", "How much can one idea cost?")),
)}

SCRIPT_FIRST = frozenset({"candlesticks", "support_resistance", "moving_average", "risk_reward", "position_sizing"})
# topics whose built-in copy is a stand-in: an approved script on the same subject is used as it is written


def match_topic(topic: str, topic_key: str | None = None) -> Topic | None:
    if topic_key:
        return TOPICS.get(topic_key)
    low = topic.lower()
    best, score = None, (0, 0)
    for t in TOPICS.values():
        # from the start of a word on ("ter" is no part of "interest"); an abbreviation only as the whole word
        hits = [m for m in t.match if re.search(rf"(?<!\w){re.escape(m)}" + (r"s?(?!\w)" if len(m) <= 3 else ""), low)]
        s = (len(hits), max(map(len, hits), default=0))  # on a tie the more specific phrase wins
        if s > score:
            best, score = t, s
    return best


__all__ = ["Point", "SCRIPT_FIRST", "STATUS", "TOPICS", "Topic", "match_topic"]
