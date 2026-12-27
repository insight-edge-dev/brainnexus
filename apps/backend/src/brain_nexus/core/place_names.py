"""Which places a sentence names, and whether a figure was taken from another place than its source (Mission 45, QA501-Q06-04).

"Inflation in India was 5%" is not supported by "Inflation in Japan was 5%", although every number is there. A city, its state and its
country are three places: a figure for Mumbai says nothing about India, and the other way round. Pure text rules without a model; a
place that is not in the list is not seen, so this check only ever holds something and never proves that a place is right.

Names are read with their capital letters ("US" is a country, "us" is not). A currency or a kind of option is no place: "the US dollar",
"a European option".
"""

from __future__ import annotations

import re
from collections.abc import Iterable

# name: other words for it, in English and Hindi
_COUNTRIES = """
Afghanistan:Afghan|Albania:Albanian|Algeria:Algerian|Angola:Angolan|Argentina:Argentine,Argentinian|Armenia:Armenian|Australia:Australian,ऑस्ट्रेलिया
Austria:Austrian|Azerbaijan|Bahamas|Bahrain:Bahraini|Bangladesh:Bangladeshi,बांग्लादेश|Barbados|Belarus:Belarusian|Belgium:Belgian|Benin|Bhutan:Bhutanese,भूटान
Bolivia:Bolivian|Bosnia and Herzegovina:Bosnia,Bosnian|Botswana|Brazil:Brazilian,ब्राज़ील|Brunei|Bulgaria:Bulgarian|Burkina Faso|Cambodia:Cambodian|Cameroon
Canada:Canadian,कनाडा|Chile:Chilean|China:Chinese,चीन|Colombia:Colombian|Congo|Costa Rica|Croatia:Croatian|Cuba:Cuban|Cyprus:Cypriot
Czechia:Czech Republic,Czech|Denmark:Danish|Dominican Republic|Ecuador:Ecuadorian|Egypt:Egyptian|El Salvador|Estonia:Estonian|Ethiopia:Ethiopian|Fiji|Finland:Finnish
France:French,फ्रांस|Gabon|Georgia:Georgian|Germany:German,जर्मनी|Ghana:Ghanaian|Greece:Greek|Guatemala|Haiti|Honduras|Hong Kong|Hungary:Hungarian|Iceland:Icelandic
India:Indian,Bharat,भारत,भारतीय|Indonesia:Indonesian|Iran:Iranian|Iraq:Iraqi|Ireland:Irish|Israel:Israeli|Italy:Italian|Ivory Coast|Jamaica:Jamaican|Japan:Japanese,जापान
Jordan:Jordanian|Kazakhstan:Kazakh|Kenya:Kenyan|Kuwait:Kuwaiti|Kyrgyzstan|Laos|Latvia:Latvian|Lebanon:Lebanese|Liberia|Libya:Libyan|Lithuania:Lithuanian|Luxembourg
Madagascar|Malawi|Malaysia:Malaysian|Maldives:Maldivian,मालदीव|Mali|Malta:Maltese|Mauritius:Mauritian|Mexico:Mexican|Moldova|Mongolia:Mongolian|Montenegro|Morocco:Moroccan
Mozambique|Myanmar:Burmese|Namibia:Namibian|Nepal:Nepali,Nepalese,नेपाल|Netherlands:Dutch,Holland|New Zealand|Nicaragua|Nigeria:Nigerian|North Korea:North Korean
North Macedonia|Norway:Norwegian|Oman:Omani|Pakistan:Pakistani,पाकिस्तान|Panama|Papua New Guinea|Paraguay|Peru:Peruvian|Philippines:Philippine,Filipino|Poland
Portugal:Portuguese|Qatar:Qatari|Romania:Romanian|Russia:Russian,Russian Federation,रूस|Rwanda|Saudi Arabia:Saudi,सऊदी अरब|Senegal|Serbia:Serbian|Singapore:Singaporean,सिंगापुर
Slovakia:Slovak|Slovenia:Slovenian|Somalia|South Africa:South African,दक्षिण अफ्रीका|South Korea:South Korean,Korea,Korean|Spain:Spanish|Sri Lanka:Sri Lankan,श्रीलंका
Sudan|Sweden:Swedish|Switzerland:Swiss|Syria:Syrian|Taiwan:Taiwanese|Tajikistan|Tanzania:Tanzanian|Thailand:Thai|Trinidad and Tobago|Tunisia:Tunisian|Turkey:Turkish,Türkiye
Turkmenistan|Uganda:Ugandan|Ukraine:Ukrainian,यूक्रेन|United Arab Emirates:UAE,U.A.E.,Emirati,यूएई|United Kingdom:UK,U.K.,Britain,Great Britain,British,Bank of England,ब्रिटेन
United States:US,U.S.,USA,U.S.A.,United States of America,America,American,Federal Reserve,अमेरिका,अमेरिकी|Uruguay|Uzbekistan:Uzbek|Venezuela:Venezuelan|Vietnam:Vietnamese|Yemen
Zambia:Zambian|Zimbabwe:Zimbabwean|England:English economy|Scotland:Scottish|Wales:Welsh|Northern Ireland
European Union:EU,E.U.,यूरोपीय संघ|Euro area:Eurozone,euro area,eurozone|Europe:European,यूरोप|Asia:Asian,एशिया|Africa:African|Latin America|North America|South America|Middle East
"""
# place: the country it lies in
_WITHIN = {
    "India": "Mumbai:Bombay,मुंबई|Delhi:New Delhi,दिल्ली|Bengaluru:Bangalore,बेंगलुरु|Chennai:चेन्नई|Kolkata:Calcutta,कोलकाता|Hyderabad:हैदराबाद|Pune:पुणे|Ahmedabad:अहमदाबाद|Jaipur:जयपुर|Lucknow:लखनऊ"
             "|Surat|Indore:इंदौर|Bhopal:भोपाल|Patna:पटना|Nagpur|Kochi:Cochin|Chandigarh|Gurugram:Gurgaon|Noida|Visakhapatnam|Coimbatore|Vadodara|Kanpur"
             "|Andhra Pradesh|Arunachal Pradesh|Assam|Bihar:बिहार|Chhattisgarh|Goa|Gujarat:गुजरात|Haryana:हरियाणा|Himachal Pradesh|Jharkhand|Karnataka:कर्नाटक|Kerala:केरल|Madhya Pradesh:मध्य प्रदेश"
             "|Maharashtra:महाराष्ट्र|Manipur|Meghalaya|Mizoram|Nagaland|Odisha:Orissa|Punjab:पंजाब|Rajasthan:राजस्थान|Sikkim|Tamil Nadu:तमिलनाडु|Telangana:तेलंगाना|Tripura|Uttar Pradesh:उत्तर प्रदेश"
             "|Uttarakhand|West Bengal:पश्चिम बंगाल|Ladakh|Puducherry",
    "United States": "New York|Los Angeles|San Francisco|Chicago|Houston|Boston|Seattle|Miami|Washington|California|Texas|Florida|Illinois|New Jersey|Massachusetts|Pennsylvania|Ohio|Michigan",
    "United Kingdom": "London|Manchester|Birmingham|Edinburgh|Glasgow", "France": "Paris|Lyon|Marseille", "Germany": "Berlin|Frankfurt|Munich|Hamburg",
    "Japan": "Tokyo|Osaka", "China": "Beijing|Shanghai|Shenzhen|Guangzhou", "United Arab Emirates": "Dubai:दुबई|Abu Dhabi|Sharjah", "Canada": "Toronto|Vancouver|Montreal|Ontario",
    "Australia": "Sydney|Melbourne|Brisbane|Perth", "Switzerland": "Zurich|Geneva", "Saudi Arabia": "Riyadh|Jeddah", "Pakistan": "Karachi|Lahore|Islamabad", "Bangladesh": "Dhaka",
    "Nepal": "Kathmandu", "Sri Lanka": "Colombo", "Thailand": "Bangkok", "South Korea": "Seoul", "Russia": "Moscow", "Spain": "Madrid|Barcelona", "Italy": "Rome|Milan",
    "Netherlands": "Amsterdam", "Brazil": "São Paulo|Rio de Janeiro", "South Africa": "Johannesburg|Cape Town", "Kenya": "Nairobi", "Nigeria": "Lagos", "Egypt": "Cairo", "Turkey": "Istanbul"}


def _read(rows: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for entry in re.split(r"[|\n]", rows.strip()):
        name, _, more = entry.partition(":")
        out |= {w: name for w in (name, *more.split(",")) if w}
    return out


_OF = _read(_COUNTRIES)
_COUNTRY_OF: dict[str, str] = {}
for _country, _rows in _WITHIN.items():
    _names = _read(_rows)
    _OF |= _names
    _COUNTRY_OF |= dict.fromkeys(_names.values(), _country)
# the longest name first: "South Korea" before "Korea", "New Delhi" before "Delhi"
_NAME = re.compile(r"(?<![\w.])(?:" + "|".join(re.escape(w) for w in sorted(_OF, key=len, reverse=True)) + r")(?![\w\u0900-\u097F])")
_NO_PLACE = re.compile(r"\b(?:US|U\.S\.|American|Canadian|Australian|New Zealand|Hong Kong|Singapore|British|Japanese|Swiss|Indian|Chinese|European|Asian|Russian|Turkish|Mexican|South African)"
                       r"[ -](?:dollars?|pounds?(?: sterling)?|yen|francs?|rupees?|yuan|renminbi|roubles?|rubles?|liras?|pesos?|rand|currency|options?)\b|\bIndian Ocean\b")


def places(said: str) -> set[str]:
    return {_OF[m.group()] for m in _NAME.finditer(_NO_PLACE.sub(" ", said))}


def other_place(said: str, sources: Iterable[str]) -> tuple[list[str], list[str]] | None:
    """``(places only the statement names, places of the sources)`` when the sources speak about other places; else ``None``.
    Sources that name no place at all are no reason: whether they fit, a person reads."""
    mine, theirs = places(said), set().union(*(places(s) for s in sources), set())
    # "in Mumbai, India": the city is in the source, its country only says where the city lies
    lost = mine - theirs - {_COUNTRY_OF[p] for p in mine & theirs if p in _COUNTRY_OF}
    return (sorted(lost), sorted(theirs)) if lost and theirs else None


__all__ = ["other_place", "places"]
