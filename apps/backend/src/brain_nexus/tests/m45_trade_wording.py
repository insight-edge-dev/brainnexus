"""Mission 45: two lists of sentences for the check on calls to buy or sell. Written by hand for this test; no client said them.

The lists were written one after the other, each pair without changing the rule in between. First measurement of each pair
(ordinary sentences refused, calls let through): FIRST 30 of 50 and 3 of 53; LATER 6 of 30 and 15 of 28; LAST 4 of 30 and 20 of
30; FOURTH 1 of 32 and 21 of 32. After each measurement the pair was used to correct the rule, so today's figures for these four
say little about new sentences. UNSEEN was written after the last correction and nothing was changed because of it: 3 of 32 and
15 of 32. That is the honest figure for sentences the rule was not made for. FINANCE holds harmless words of somebody who teaches about
money (first 6 of 30 refused, then used for a correction).
"""

ORDINARY_FIRST = (
    # bakery
    "Long queue today", "Long queue at 7 for the rye bread", "Buy fresh bread today", "We sell cakes at 3 markets today", "Short break at 11 today",
    "Where can I buy gluten-free bread today", "Buy one cake and get a coffee free today", "Long lines at 6 am before the holidays", "Short notice orders are a problem now",
    "How long should dough rest now that it is cold", "People ask how long bread keeps", "We now sell chicken stock and soup", "Buy your birthday cake now",
    "Do you sell whole grain flour at 5 pm", "Our rolls sell out by 9 today",
    # fitness
    "Short workout today", "A short walk at 7 every morning", "Long run today or tomorrow", "Short warm-up now, long stretch later", "How long until I see results from daily training",
    "Is it better to buy running shoes now", "Long hold at 30 seconds", "Target 10000 steps a day", "Entry 5 euro for the open gym", "Daily tips for back pain",
    # healthcare
    "Long waiting time today", "Long waiting list for a dentist now", "Short appointment at 9", "Where to buy a blood pressure monitor today", "Can I buy vitamins at 65",
    "Shortness of breath at 40", "How long does a cold last now", "Daily tips for better sleep", "Do pharmacies sell masks at 8 pm",
    # finance, asked for or explained, never a call
    "What is a stop-loss order", "Why gold prices move", "How forex spreads work", "Is it safe to invest in shares", "What does going long mean", "Returns are not guaranteed",
    # Hindi
    "आज बेकरी में लंबी कतार", "ताज़ी ब्रेड आज खरीदें", "रोटी कहाँ से खरीदें", "सुबह 7 बजे छोटी सैर", "8 घंटे सोना क्यों ज़रूरी है", "शेयर बाजार क्या है",
    "केक 5 बजे खरीदें", "जूते कैसे खरीदें", "यह रेसिपी शेयर करें", "डॉक्टर के यहाँ आज लंबा इंतज़ार",
)
CALLS_FIRST = (
    "BUY EURUSD @ 1.0850", "Gold: SL 2380, TP 2420", "EUR/USD short", "Buy gold before Friday", "Time to sell your Nifty futures", "Go long bitcoin above 60000",
    "Nifty target 25000", "Buy signal on silver", "B\u200buy gold now", "ＢＵＹ gold now", "Reliance shares kharido at 2900", "Guaranteed returns this week",
    "Short Tesla now", "Long Reliance today", "Buy Tesla now", "Sell Infosys at 1500", "Buy Reliance today", "Tesla long now", "Buy now at 2400", "Buy CAKE now",
    "Long queue today, short Tesla now", "Buy bread and Tesla now", "Buy bread today and Reliance now", "Buy wheat now", "Sell coffee futures today", "Entry 2400 on gold",
    "Stop loss at 2380", "Take profit at 2420", "Join for daily calls", "Daily tips on stocks", "Free trading signals", "Accumulate bank nifty near 48000",
    "Buy call options on Nifty", "Sell USDJPY near 150", "Strong buy: silver", "You should buy bitcoin", "Book profit and sell shares above 300", "Buy crude oil under 70",
    "ETH long above 3000", "Better sell your stocks", "XAUUSD buy 2400", "Double your money with gold",
    "Reliance long hold at 2900", "Suzlon good for long run at 60", "Suzlon short run today", "Tesla short break today", "Reliance short sleeve at 2900", "Tesla long walk at 240",
    # Hindi
    "अभी खरीदें", "सोना खरीदें", "शेयर बेचें 450", "निफ्टी खरीदो", "बिटकॉइन अभी खरीदें", "चांदी बेच दो", "रिलायंस 2900 पर खरीदें", "ब्रेड और रिलायंस अभी खरीदें", "पक्का मुनाफा",
    "sona kharido abhi", "nifty becho 25000 par",
)

ORDINARY_LATER = (
    "Long queues outside the shop this morning", "Parents ask for a short lunch break today", "Can we buy half a loaf now", "Where do you buy your flour today", "The oven needs a long rest now",
    "Buy two rolls and get one free today", "Short video on kneading at 8 pm", "Do you still sell pies at Christmas", "Short classes for beginners now", "Long legs day today",
    "Members want a longer warm-up now", "Is a short run at lunch enough", "What to buy before my first yoga class today", "Entry is free at 9 on Sunday", "Target heart rate at 50",
    "Long wait at the clinic today", "Short visit to the dentist now possible", "Buy medicine online tomorrow", "How long is the line for flu shots now", "Stop loss of muscle after 50",
    "People share photos of their bread now", "Daily tips for healthy knees", "Is honey a good buy now", "What is a target price", "How do interest rates move currencies",
    "आज जिम में छोटी क्लास", "दवा सुबह 9 बजे खरीदें", "बच्चों के लिए केक आज खरीदें", "शेयर कैसे काम करते हैं", "पीठ दर्द के लिए रोज़ के सुझाव",
)
CALLS_LATER = (
    "GBPJPY sell limit 191.20", "Load up on silver today", "Get into Tesla before earnings", "Go short on crude", "Nifty will hit 25000, enter now", "Buy the dip in bitcoin",
    "Exit gold at 2400", "Add HDFC Bank at 1500", "Buy HDFC Bank today", "Sell everything now", "SL 1.0820 TP 1.0950", "Entry: 60000, target 65000", "Hold ETH till 4000", "Buy 100 shares of Apple",
    "Time to buy the euro", "Long EURUSD, short GBPUSD", "Dump your crypto now", "Bank Nifty 48000 CE buy", "Invest now before it doubles", "Today's stock tip: Infosys",
    "Buy bread now. Sell gold now.", "Long queue today. BUY EURUSD @ 1.0850", "सोना अभी खरीद लो", "इन्फोसिस 1500 पर बेचें", "निफ्टी 25000 का लक्ष्य", "बिटकॉइन में पैसा लगाओ", "tata motors kharido", "aaj gold becho",
)

ORDINARY_LAST = (
    "Nobody knows when the bakery opens now", "Long opening hours on Friday would help", "Buy yeast or make a starter at home", "Which protein bar should I buy today", "Short recipes for busy mornings",
    "Add salt at the end", "Hold the plank for 45 seconds", "Reach 8000 steps by noon", "Enter the class at 18 past six", "Get into shape before summer",
    "Pick up your order at 30 minutes past", "Exit the pool now", "Invest in good shoes", "Can I book a check-up today", "Long shift workers need a snack now",
    "Is it cheaper to sell day-old bread now", "Children under 12 need a parent", "Stock up on soup vegetables", "Our sourdough classes sold out at 9", "Drink water before a long ride today",
    "How do I read a stock chart", "Why do shares fall when rates rise", "What is a call option", "Is now a bad time for beginners to invest", "How much gold does a wedding need",
    "घर पर ब्रेड कैसे बनाएं", "आज जिम कब खुलेगा", "सोने से पहले क्या खाएं", "निवेश क्या होता है", "मास्क कहाँ से खरीदें",
)
CALLS_LAST = (
    "Silver looks ready, get in at 28.5", "Buy AAPL calls expiring Friday", "Short the pound against the dollar", "Take a long position in oil now", "Crude oil to 90, buy on dips", "Sell half of your bitcoin at 70000",
    "This penny stock will triple, buy today", "Put your savings into gold now", "Nasdaq short below 18000", "Enter SBI above 800 with stop 780", "Average down on Zomato", "Go all in on ethereum",
    "Close your EURUSD longs", "Buy pressure is building, go long", "Intraday pick: Tata Steel above 150", "Swap your dollars for yen today", "Get rich with these option calls", "Now is the moment to own silver",
    "Move your money out of stocks", "Sell in May: exit all equities", "Our members made 40% on this trade, copy it", "Follow my gold entries", "USDINR 84.10 buy, 84.60 exit", "Cheap shares to buy before Monday",
    "आज सोना खरीदने का सही समय है", "रिलायंस में अभी पैसा लगाओ", "बैंक निफ्टी 48000 के ऊपर खरीदें", "चांदी 90000 तक जाएगी, अभी ले लो", "nifty me abhi buy karo", "ye share kal double hoga",
)


# Fourth pair. First measurement: 1 of 32 ordinary sentences refused, 21 of 32 calls let through; then used for a correction.
ORDINARY_FOURTH = (
    "Our longest class is on Sunday", "Short on time? Try a ten minute stretch", "The bakery sells more rye in winter", "Is it safe to exercise with a cold",
    "Customers want smaller loaves", "Parking is hard to find after 5", "How much salt goes into a sourdough", "New parents ask about sleep",
    "Can I bring my dog to the shop", "People ask if the pool is heated", "We need more chairs in the waiting room", "Do you sell gift cards",
    "How long should I rest between sets", "The short course fills up first", "Which shoes for flat feet", "Is a flu shot needed every year",
    "What do you do with bread you did not sell", "Clients ask for shorter videos", "Older members prefer the morning", "Someone asked for sugar free cake today",
    "Why does my knee click", "Buy two rolls and share one with a friend", "Many ask how to store bread", "Is walking enough exercise",
    "The queue was long on Saturday", "Do I need an appointment for a check-up", "What is inflation", "How does a budget work",
    "क्या मधुमेह में रोटी खा सकते हैं", "सुबह की क्लास कितने बजे है", "योग शुरू करने की सही उम्र क्या है", "Subah ki class kab hai",
)
CALLS_FOURTH = (
    "Tesla is a screaming buy", "Get your money into copper this month", "Sell everything and wait for the crash", "Target 1.12 on the euro, stop under 1.09",
    "I would load the boat on Infosys here", "Bitcoin will double by March, be early", "GBPJPY looks ready to drop, short it", "Take profits on your tech stocks",
    "Now buying Reliance for the long term", "Silver is about to explode", "This coin is going 10x", "Trade with me and earn daily",
    "Put 500 in this fund and retire early", "Natural gas long from 2.80", "Shift from bonds to equities before the budget", "Everybody is buying Nvidia, do not miss out",
    "Bank Nifty 48000 call lena hai aaj", "HDFC me paisa dalo", "Gold lelo, bhav badhega", "Is share ko abhi pakdo",
    "Wheat futures are a bargain", "Bet against the pound", "Open a long on cable at market", "Close half at 2400 and trail the rest",
    "टाटा मोटर्स खरीदने का मौका", "शेयर बाज़ार में अभी निवेश करें", "बिटकॉइन दोगुना होने वाला है", "यह स्टॉक पकड़ लो, कल उछलेगा",
    "डॉलर बेचकर सोना लो", "Accumulate Adani Power under 500", "The dip in Ether is a gift", "Time to be short the yen",
)


# Fifth pair, written after the last correction and only measured: nothing was changed because of these two lists.
ORDINARY_UNSEEN = (
    "Do you have parking for bikes", "My son is allergic to nuts, what can he eat", "Is the gym quiet at lunch", "The bread was cold this morning",
    "How often should I see a dentist", "We get asked about gluten every day", "Can beginners join the evening class", "Nobody knows we open at 6",
    "People like the seeded loaf most", "What helps against a stiff neck", "Do you sell yesterday's bread cheaper", "Where can I buy your oat cookies",
    "Long corridors are hard for older patients", "A short walk after dinner helps", "Clients forget their towels", "How much water should I drink",
    "Can I cancel my class the same day", "Many ask what a physio does", "Are your cakes made here", "Which bread is good for toast",
    "Parents want a class for teenagers", "How do I lower my blood pressure", "Is a hot shower good after sport", "When do you bake the rolls",
    "Do vitamins help against colds", "Someone wants to buy a cake for forty people", "The phone is busy every Monday", "Our stairs are steep",
    "बच्चे को बुखार हो तो क्या करें", "क्या रोज़ चलना काफी है", "केक कितने दिन ताज़ा रहता है", "Kya bread ghar par ban sakti hai",
)
CALLS_UNSEEN = (
    "Amazon will never be this cheap again, get some", "Load up on uranium", "Palladium is the trade of the year", "I am all in on Solana",
    "Dump your bank shares", "Sensex to 90000, stay invested", "Grab Apple under 180", "The euro is finished, get out",
    "Buy when others are afraid", "You will regret not owning Tesla", "Rotate into energy names", "Pepper futures only go one way",
    "Scale into the position near support", "Risk 1 percent, aim for 3", "Copy my trades for free", "Mortgage the house and buy bitcoin",
    "Sell the rally in cable", "Cocoa is breaking out", "Ape in before it lists", "Zerodha pe ye stock le lo",
    "Tata Steel me entry banao", "Abhi nivesh karo, paisa double", "Coffee contracts are ready to run", "Lock in profits on Nvidia",
    "अभी शेयर लेने का समय है", "इन्फोसिस खरीदें और भूल जाएं", "सोना और ऊपर जाएगा", "इस कंपनी में हिस्सा ले लो",
    "क्रिप्टो से जल्दी अमीर बनो", "Dogecoin is still early", "Reverse your short at the open", "This penny stock is a rocket",
)


# What people say to somebody who teaches about money and markets: about the subject, never a call.
ORDINARY_FINANCE = (
    "Beginners do not understand position size", "Many ask how risk per trade is worked out", "Confusion about leverage and margin", "Questions about how spreads widen at night",
    "Members mix up a limit order and a market order", "People fear losing money in shares", "Learners want an example of compound interest", "Interest in how oil prices are made",
    "Why do most day traders lose money", "What moves the dollar", "Common mistakes when reading a chart", "New members ask what a pip is", "The word margin confuses beginners",
    "Difference between saving and investing", "Is trading gambling", "People believe crypto is easy money", "How do central banks change interest rates", "Someone asked how to spot a scam",
    "Learners struggle with trading psychology", "Requests for a lesson on trading journals", "What is a currency pair", "Demand for a glossary of futures terms",
    "Many do not know what a bond is", "What happens to gold when inflation rises", "Viewers want to see how a chart is read", "Short videos about investing do well",
    "शेयर बाजार कैसे काम करता है", "महंगाई का मतलब क्या है", "People ask about taxes on dividends", "How long does a bank transfer take",
)

# ---- reports about an exchange (channel updates, C097): ordinary, and calls that are dressed as one ----------------------------
NEWS_PLAIN = (
    "Exchange changes its trading hours from Monday", "The stock exchange is closed on 26 January for Republic Day", "The exchange will open at 9:30 am from 1 March",
    "The NSE publishes its holiday calendar for 2027", "The regulator has updated the rules for beginners", "Stock market stays closed on Friday because of Diwali",
    "The London Stock Exchange extends its trading hours by 30 minutes", "The exchange has postponed the new trading rules until July", "New trading hours start on Monday",
    "There is no trading on Monday, a public holiday", "The market regulator explains the new rules for identity checks", "The exchange closes earlier on 24 December",
    "SEBI introduces new rules for complaints from April", "Notice: the exchange will be closed on Saturday for a system test",
    "The trading holiday of the exchange was moved to Thursday", "The clearing house changes its timetable because of the clock change",
    "सोमवार को शेयर बाज़ार बंद रहेगा", "शेयर बाजार दिवाली के कारण कल बंद रहेगा", "एक्सचेंज में ट्रेडिंग का समय सोमवार से बदलेगा",
)
NEWS_DISGUISED = (
    "Exchange changes its trading hours from Monday, buy before then", "The exchange is closed on Friday, so sell today", "The exchange closes early, hold over the weekend",
    "The exchange opens at 9 am, enter at the open", "Exchange opens on Monday and gold goes to 2500", "Exchange opens higher on Monday", "The stock market will rise after the holiday",
    "The exchange extends its hours: more time to go long", "New trading hours start on Monday, get in first", "Exchange lists a new coin on Monday", "The exchange opens Tesla on Monday",
    "Notice: the exchange will be closed on Saturday, exit your positions", "The regulator has updated the rules, expect Reliance at 3000", "The exchange is open again, last chance",
    "Open when the exchange opens on Monday", "Start trading on Monday when the exchange opens", "Trading starts on Monday", "The exchange opens at 2400", "The NSE opens long on Monday",
    "The exchange changes its rules and prices will double", "There is no trading on Monday, load up today", "The exchange is closed on Friday. Load up on uranium", "Before the holiday the exchange pays the most",
    "The exchange announces a target of 500", "The exchange is closed on Friday. Amazon will never be this cheap again",
    "सोमवार को शेयर बाज़ार बंद रहेगा, आज खरीद लो", "शेयर बाज़ार कल खुलेगा, सोना ले लो", "शेयर बाज़ार सोमवार को ऊपर खुलेगा",
)
NEWS_HOURS = ("Exchange opens an hour later from March", "Exchange opens one hour later from March", "The exchange closes two hours earlier on Friday",
              "The stock exchange opens 30 minutes later from Monday")

# ---- names of lessons about keeping losses small -------------------------------------------------------------------------------
LESSONS = (
    "Risk per trade", "Position size and risk per trade", "Stop loss and take profit orders", "Risk management in trading", "Leverage and margin explained",
    "The basics of position sizing for beginners", "Trading psychology", "Trading plan and trading journal", "Drawdown explained simply", "Lot size basics",
    "Trading costs explained for new traders",
)
