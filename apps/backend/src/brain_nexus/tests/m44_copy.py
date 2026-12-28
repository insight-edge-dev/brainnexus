"""Hindi copy used by the Mission 44 tests (written for the tests; no client text)."""

from brain_nexus.media.creative.brief import CopyOverride

HINDI = CopyOverride(
    script_ref="fixture-hi", headline="SIP शुरू करने से पहले ये बातें समझें",
    hook="क्या हर महीने की छोटी बचत सच में मायने रखती है?",
    key_message="SIP एक आदत है: हर महीने एक तय रकम, बिना बाज़ार का समय पकड़ने की कोशिश के।",
    points=("तय रकम: हर महीने वही रकम अपने आप निवेश होती है, इसलिए आदत बनी रहती है।",
            "औसत लागत: दाम कम हों तो ज़्यादा यूनिट मिलती हैं, दाम ज़्यादा हों तो कम।",
            "लंबा समय: समय जितना ज़्यादा, उतार-चढ़ाव का असर उतना संतुलित हो सकता है।",
            "जोखिम: बाज़ार से जुड़े निवेश में मूल रकम भी घट सकती है।"),
    myth="SIP में नुकसान कभी नहीं होता।", fact="SIP भी बाज़ार से जुड़ी है और इसका मूल्य घट सकता है।",
    takeaway="पहले लक्ष्य और समय तय करें, फिर रकम।", exact=True)
