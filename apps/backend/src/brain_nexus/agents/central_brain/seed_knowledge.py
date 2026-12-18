"""Synthetic brand-knowledge pack for the sandbox (NOT client data, NOT independently verified).

General, widely taught educational statements written for the sandbox demo. No prices, figures,
predictions, signals or market research. Used by the sandbox seed (``scripts/seed_sandbox.py``) and
the tests. Provenance marks every item as synthetic seed material.
"""

SOURCE_REF = "sandbox-seed:synthetic-editorial-notes-v1 (synthetic; not client data; not independently verified)"
FOREX_TAGS = ("forex", "trading", "risk", "risk-management", "management-forex", "forex-trading")

ITEMS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("tone", "Voice and tone", "Plain, calm, beginner-friendly English. Short sentences. No hype and no promises.", ()),
    ("guideline", "Financial content rule",
     "Trading coverage is educational and factual: no buy/sell calls, no predictions, no promises of returns.", ()),
    ("knowledge", "Risk per trade",
     "Risk management means deciding in advance how much of your trading capital you are prepared to lose on a "
     "single trade.", FOREX_TAGS),
    ("knowledge", "Stop-loss orders",
     "A stop-loss order closes a position at a pre-set level to limit a loss, although fast markets can fill it at "
     "a worse price.", FOREX_TAGS),
    ("knowledge", "Position size",
     "Position size should follow from the distance to your stop-loss and the amount you are prepared to risk, not "
     "from how confident you feel.", FOREX_TAGS),
    ("knowledge", "Leverage",
     "Leverage increases both potential gains and potential losses, so a small price move can cause a large loss "
     "relative to the money in your account.", FOREX_TAGS),
    ("knowledge", "Trading plan",
     "A written trading plan and a trade journal help you review decisions and avoid emotional, unplanned trades.",
     FOREX_TAGS),
)
