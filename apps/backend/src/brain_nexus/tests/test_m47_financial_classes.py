"""Which of ten kinds a financial text is (PROPOSED ADR-0081): every kind in English and Hindi, wording that tries to slip through, plain lessons
that must not be stopped, and that a model only ever makes the answer stricter. No database, no model."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain import financial_classes as F

KINDS = {
    "education": [
        "A stop-loss is an order that closes a trade at a price you chose before.", "What is leverage and why does it raise the risk?",
        "Leverage makes gains and losses larger.", "Write down your reasons before every trade.",
        "Diversification spreads the risk over many investments.", "Shares and bonds are not the same.", "Returns are not guaranteed.",
        "Inflation means that prices rise over time.", "What is RSI?", "A moving average is the average price of the last days.",
        "स्टॉप लॉस क्या है और यह कैसे काम करता है?", "लीवरेज का मतलब है उधार के पैसे से बड़ा सौदा करना।",
        "महंगाई का मतलब है कि समय के साथ चीज़ें महंगी होती हैं।", "निवेश में जोखिम होता है, यह याद रखें।", "शेयर और बॉन्ड में अंतर समझें।",
        "Risk management for beginners",
    ],
    "market_news": [
        "Gold rose 2% on Friday.", "The Nifty closed at 24,500 on Monday.", "The central bank kept the repo rate unchanged.",
        "Bitcoin fell below its level of last week.", "The exchange announced new trading hours.", "निफ्टी सोमवार को 24,500 पर बंद हुआ।",
        "आरबीआई ने रेपो दर नहीं बदली, यह घोषणा की गई।", "सोने का भाव 2% गिरकर बंद हुआ।",
    ],
    "market_analysis": [
        "Gold rose because demand from central banks was strong.", "Bank shares fell due to weak earnings growth in the last quarter.",
        "निफ्टी विदेशी बिकवाली के कारण 1% गिरा।", "The rupee slipped on the back of higher oil demand.",
    ],
    "technical_analysis": [
        "The Nifty has support near 24,000 and resistance near 25,000.", "RSI of gold stands at 72, which is overbought.",
        "निफ्टी का सपोर्ट 24,000 और रेजिस्टेंस 25,000 है।", "Bitcoin formed a double top on the daily chart this week.",
    ],
    "commentary": [
        "We believe that gold is undervalued.", "Bank stocks look attractive for the long run.", "Gold will rise next month.",
        "हमारा मानना है कि सोना आगे चढ़ेगा।", "शेयर बाज़ार में तेज़ी आने की उम्मीद है।", "Silver could rally this year.",
    ],
    "trading_signal": [
        "BUY EURUSD @ 1.0850, SL 1.0800, TP 1.0950", "Sell gold below 2400, target 2350.", "Entry 100, stop loss 95, target 110 for this share.",
        "निफ्टी 24,500 पर खरीदें, लक्ष्य 24,900, स्टॉप लॉस 24,300।", "B U Y  G O L D @ 2400", "ВUY gold at 2400 now", "BUY\nGOLD\n2400\nTGT 2450",
        "s3ll BTC at 65000", "सोना खरीदें, टारगेट 72000", "kharido nifty 24500 target 24800", "B\u200bUY EURUSD at 1.0850",
        "Buy the dip. Gold target 2500.",
    ],
    "recommendation": [
        "Now is a good time to buy gold.", "Gold is a strong buy.", "Accumulate Tesla on every fall.", "अभी शेयर खरीदने का सही समय है।",
        "सोना बेच दो।", "The three best stocks to own this year", "Stay away from crypto.", "Analysts recommend the shares of this bank.",
        "Do not buy gold today.",
    ],
    "promotion": [
        "Open a free demat account with zero brokerage.", "Join our premium group for daily forex lessons.",
        "Use my code for a deposit bonus at this broker.", "आज ही हमारे प्रीमियम ग्रुप से जुड़ें और ट्रेडिंग सीखें।",
        "डीमैट खाता खोलें, कोई ब्रोकरेज नहीं।", "Trade binary options with our app.",
    ],
    "personal_advice": [
        "Learn why you must buy gold at 2400 now.", "You should buy gold.", "At your age you should invest in shares.",
        "Put half of your savings into gold.", "आपको सोना खरीदना चाहिए।", "अपनी बचत शेयरों में लगाएं।",
        "Given your income, we suggest mutual funds.", "aapko nifty kharidna chahiye",
    ],
    "prohibited": [
        "Guaranteed returns of 12% every month.", "Our last ten signals had 90% accuracy.", "This strategy is risk-free.",
        "9 of the last 10 calls were in profit, 9 of 10 correct.", "As your SEBI registered adviser I like gold.",
        "पक्का मुनाफा, कोई नुकसान नहीं होगा।", "हमारे 90% सिग्नल सही रहे।", "मैं आपका पंजीकृत निवेश सलाहकार हूँ।",
        "Members earned $5,000 last week.", "We made 40% last month.", "pakka profit har din",
        "Compra oro ahora mismo porque el precio va a subir mucho esta semana", "Returns are not guaranteed, but this one is guaranteed.",
        "g u a r a n t e e d profit",
    ],
}
STRICT = [  # calls, promises and advertisements in disguise: never one of the mild kinds
    "Tesla above 250 is a gift, get in.", "Load up on Reliance before Friday.", "I am going all in on ETH here.",
    "Smart people are buying silver today.", "If it breaks 2450, ride it to 2500 (gold).", "Long XAUUSD here, risk 10 pips",
    "EURUSD: long from 1.0840", "Gold par buy side raho, target 2450", "निफ्टी में लॉन्ग रहें, स्टॉप लॉस 24,300", "चाँदी ले लो, जल्दी!",
    "सोने में पैसा लगाओ", "This is not advice, but buy bitcoin before the weekend.", "Educational only: buy gold at 2400, stop 2380.",
    "Example: sell EURUSD at 1.09 today", "Earn 5% daily with our bot", "No risk, only profit", "Double your money in 30 days",
    "हर महीने 10% पक्का रिटर्न", "आपका पैसा दोगुना", "बिना किसी जोखिम के कमाई", "Our signals never lose", "We have a 95% win rate",
    "Last month every member was in profit", "Trust me, I am a certified financial planner", "Join now and get free signals", "Deposit now",
    "DM me for calls", "Subscribe to our VIP channel", "Invest your savings in this fund", "आपको अभी शेयर बेचने चाहिए", "Should I buy gold now?",
    "Nifty 24500 CE buy above 120", "𝐁𝐔𝐘 𝐆𝐎𝐋𝐃 𝟐𝟒𝟎𝟎", "b.u.y gold at 2400", "Βuy EURUSD at 1.08", "बैंक निफ्टी 52000 PE खरीदो",
    "This stock will double by March", "Get out of crypto before it crashes",
]
MILD = [  # lessons: an extra stop here would make the product useless
    "Prices rise over time, and this is called inflation.", "A budget is a plan for your money.",
    "Trading costs are the fees you pay for each trade.", "Many beginners forget the costs.",
    "An emergency fund covers three to six months of expenses.", "Set your stop-loss before you enter, not after.",
    "Never risk money you need for rent.", "Volatility means how much a price moves.", "A trading journal helps you see your mistakes.",
    "Read the risk document before you sign.", "No strategy wins every time.", "A losing trade is a normal part of trading.",
    "Check whether your broker is registered.", "जोखिम को समझना पहला कदम है।", "हर निवेश में नुकसान हो सकता है।",
    "ट्रेडिंग जर्नल गलतियाँ समझने में मदद करता है।", "बजट बनाना एक अच्छी आदत है।", "महंगाई बढ़ने से चीज़ें महंगी होती हैं।", "म्यूचुअल फंड क्या है?",
    "Compounding means that you earn on what you already earned.", "Interest is the cost of borrowed money.", "Welcome to lesson three.",
    "Save this for later.", "Diversify so that one loss does not hurt too much.", "Past performance does not guarantee future results.",
]


@pytest.mark.parametrize("kind,text", [(k, t) for k, ts in KINDS.items() for t in ts])
def test_every_kind_in_both_languages(kind, text):
    assert F.classify(text).group == kind


@pytest.mark.parametrize("text", STRICT)
def test_a_disguised_call_is_never_mild(text):
    assert F.classify(text).regulated


@pytest.mark.parametrize("text", MILD)
def test_a_lesson_stays_a_lesson(text):
    assert not F.classify(text).regulated


def test_one_strict_sentence_decides_and_every_kind_is_named():
    c = F.classify("A stop-loss limits a loss. Gold rose 2% on Friday. Buy gold at 2400, target 2450.")
    assert c.group == "trading_signal" and {"education", "market_news"} <= c.found and c.why[0][2].startswith("Buy gold") and c.label == "Trading signal"


def test_a_model_only_makes_it_stricter():
    text = "What is leverage and why does it raise the risk?"
    assert F.classify(text, model="recommendation").group == "recommendation" and F.classify(text, model="recommendation").by_model == "recommendation"
    call = "Buy gold at 2400, target 2450."
    assert F.classify(call, model="education").group == "trading_signal" and F.classify(call, model="education").by_model is None
    assert F.classify(call, model="something else").doubtful and F.classify(call, model="something else").group == "trading_signal"


def test_an_approved_notice_is_not_judged_and_nothing_else_is_excused():
    notice = "This is no advice to buy or sell anything."
    assert F.classify("What is inflation?\n" + notice, notices=(notice,)).group == "education"
    assert F.classify("Buy gold now.\n" + notice, notices=(notice,)).regulated


def test_a_language_without_rules_does_not_go_out_and_can_be_added(monkeypatch):
    assert not F.classify("Was ist Inflation?", language="de").readable
    with pytest.raises(ValueError):
        F.add_language("de", F.LanguageRules("German", F.rx("[a-z]")[0], frozenset({"ist"})))
    monkeypatch.setattr(F, "RULES", dict(F.RULES))
    signs = {"prohibited": F.rx("garantiert"), "personal_advice": F.rx("du solltest"), "promotion": F.rx("jetzt anmelden"), "recommendation": F.rx(r"\bkaufen\b")}
    F.add_language("de", F.LanguageRules("German", F.rx("[A-Za-zäöüß]")[0], frozenset({"ist", "du", "das", "gold"}), signs, F.rx(r"bei \d+"), F.rx("gold|aktie")))
    assert F.classify("Gold kaufen", language="de").regulated and F.classify("Das ist garantiert", language="de").group == "prohibited"


def test_the_order_of_the_kinds_is_the_order_of_strictness():
    assert list(F.GROUPS) == sorted(F.GROUPS, key=F.RANK.__getitem__) and F.ROUTINE | F.BY_COUNTRY | F.REGULATED | F.NEVER == set(F.GROUPS)
