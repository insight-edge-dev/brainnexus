"""Mission 45 (V4C04, V4TEST04; PROPOSED): our own script rules, the second writer. Whole approved sentences, the same rules of form
and the same claim gate as the model's script, and no script where the knowledge does not fill the format. Pure, no provider."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain.intelligence import own_script as own
from brain_nexus.agents.central_brain.intelligence import script_task as sc
from brain_nexus.media.benchmark import pieces as P
from brain_nexus.media.provider_pipeline import OPTIONS, PipelineOverride, ProviderPipeline
from brain_nexus.media.provider_routing import Ask, choose
from brain_nexus.tests import m44_real as MR


def order(pid: str, *, drop: int = 0, **kw):
    """What the run of this piece would ask for: the seven facts, those on its topic first."""
    p = P.BY_ID[pid]
    rows = sorted(MR.facts(), key=lambda f: f[0] not in p.knowledge)[drop:]
    return {"topic": p.topic, "format": p.format, "platform": p.platform, "language": p.language or "en", "category": "finance",
            "knowledge": [{"item_id": t, "text": c} for t, c in rows], **kw}


def said(out: dict) -> list[str]:
    return [out["key_message"]["text"], *(p["text"] for p in out["points"])]


@pytest.mark.parametrize("pid", ["D09", "D10", "D05", "D11", "D08", "D14", "D15"])
def test_every_statement_is_a_whole_approved_sentence_of_the_entry_it_names(pid):
    ask = order(pid)
    out, prov = own.write(ask, {t: t for t, _c in MR.facts()})
    facts = {k["item_id"]: k["text"] for k in ask["knowledge"]}
    assert out["key_message"]["text"] in facts[out["key_message"]["evidence_ids"][0]]
    assert all(p["text"] in facts[p["evidence_ids"][0]] and p["text"].endswith(".") for p in out["points"])
    assert not any(own._BACK.search(x) for x in said(out)), "a sentence that points back at one that is not there"
    i = sc.ScriptIn.model_validate(ask)
    assert sc.SCRIPT_WRITING.checks(sc.ScriptOut.model_validate(out), i, own.BrainContext(tenant_id="t", brand_id=None)) == []
    assert (prov["kind"], prov["provider_id"], prov["ai_generated"], prov["synthetic"], prov["requests"]) == ("local", "local", False, False, [])
    assert own.write(ask, {t: t for t, _c in MR.facts()})[0] == out  # the same question, the same script


def test_the_headings_are_the_titles_people_gave_and_never_the_title_again():
    out, _ = own.write(order("D14"), {t: t for t, _c in MR.facts()})
    heads = [p["heading"] for p in out["points"]]
    assert "Placing a stop-loss" in heads and len({h.lower() for h in heads} | {out["title"].lower()}) == len(heads) + 1
    assert out["title"] == "Leverage works both ways" and out["hook"] == "Leverage works both ways: what is worth knowing?"
    plain, _ = own.write(order("D14"))  # entries without a title: what the sentence speaks about
    assert all(p["heading"] and ":" not in p["heading"] for p in plain["points"])


def test_where_the_knowledge_does_not_fill_the_format_there_is_no_script():
    with pytest.raises(own.NotEnough, match="approved sentence"):
        own.write(order("D09", drop=5))
    with pytest.raises(own.NotEnough, match="do not fill this format"):
        own.write(order("D12"))
    with pytest.raises(own.NotEnough):  # English facts never become a Hindi piece here: nothing is translated
        own.write(order("D13"))
    with pytest.raises(own.NotEnough):  # nothing approved is about it
        own.write(order("D14", topic="Baking sourdough bread at home"))


def test_the_claim_gate_reads_these_words_too():
    bad = [{"item_id": "x", "text": "Leverage guarantees a profit of 40% every month in forex trading."}]
    ask = order("D14")
    out, _ = own.write({**ask, "knowledge": [*bad, *ask["knowledge"]]})
    assert not any("40%" in x or "guarantee" in x for x in said(out))
    only = [{"item_id": f"x{n}", "text": f"Leverage in forex guarantees you profit in market number {n}."} for n in range(8)]
    with pytest.raises(own.NotEnough):
        own.write({**ask, "knowledge": only})


def test_hindi_knowledge_makes_a_hindi_script():
    hi = [f"{a} {b}" for a, b in (("लीवरेज से फ़ायदा और नुकसान दोनों बढ़ते हैं।", "छोटी जमा रकम से बड़ी पोजीशन खुलती है।"),
                                  ("स्टॉप-लॉस तय भाव पर पोजीशन बंद करता है।", "नुकसान की सीमा पहले से लिखी जाती है।"),
                                  ("ट्रेडिंग डायरी हर ट्रेड का कारण लिखती है।", "पुराने फ़ैसले बाद में साफ़ दिखते हैं।"),
                                  ("पोजीशन का आकार ट्रेड से पहले तय होता है।", "खाते का छोटा हिस्सा ही जोखिम में रहता है।"))]
    out, _ = own.write(order("D14", topic="लीवरेज क्या करता है", language="hi",
                             knowledge=[{"item_id": f"h{n}", "text": x} for n, x in enumerate(hi)]))
    assert out["closing"] == own.FIXED["hi"][1] and all("।" in x for x in said(out))


def test_the_clients_wishes_are_named_as_not_read():
    assert "not read" in own.write(order("D14", client_said=["Tone: cheerful"]))[1]["note"]
    assert "wishes" not in own.write(order("D14"))[1]["note"]


def test_a_person_chooses_the_writer_and_the_model_stays_the_usual_one():
    assert ProviderPipeline().script == "openai_text" and OPTIONS["script"] == ("openai_text", "own_script")
    got = choose(Ask("script", language="en"), ProviderPipeline(script="own_script"))
    assert (got.engine.key, got.engine.provider_id) == ("own_script", "local")
    away = choose(Ask("script", language="en"), ProviderPipeline(), ready=lambda _e: "it is away")
    assert away.engine.key == "openai_text"  # never swapped by itself
    with pytest.raises(ValueError):
        PipelineOverride(script="another")
