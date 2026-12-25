"""The questions of ``./dev.sh activate-benchmark --guided`` (Mission 44, operator OP-11/OP-13, beyond RC4).

The approval form is filled with proposals (``prefill``). What only the owner can say is asked here, one question after the
other, and never answered for them: the name, whether the proposed prices are accepted as the most to pay, how HeyGen counts
seconds, and the right to use the voices and the presenter. An empty answer or "no" ends the questions; nothing is recorded as
an approval before the one typed sentence that follows (``activate_benchmark.run_development``).
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

# The internal test client this repository creates (``demo_clients``). A proposal for the form, not a default of the product.
TEST_CLIENT = {"client_id": "demo-forex", "brand_id": "demo-forex-brand", "stage": "full",
               "decision_reference": "owner's written test budget of 2026-12-26"}
TEST_PERSON = "demo-forex-owner"
RIGHTS_READ = "the official terms named in the rights evidence of 2026-12-26"
RIGHTS_DAYS = 30
PER = {"elevenlabs_per_1000_characters": ("elevenlabs", 1000), "avatar_6_per_second": ("avatar_6", 1),
       "avatar_3_per_second": ("avatar_3", 1), "video_1_per_second": ("video_1", 1), "hyperframes_per_minute": ("hyperframes", 60)}
SHOWN = (("openai_most_per_picture", "OpenAI, one picture"),
         ("openai_script_input_per_million_tokens", "OpenAI, one million tokens in"),
         ("openai_script_output_per_million_tokens", "OpenAI, one million tokens out"),
         ("elevenlabs_per_1000_characters", "ElevenLabs, 1,000 characters"),
         ("avatar_6_per_second", "HeyGen Avatar 6, one second"), ("avatar_3_per_second", "HeyGen Avatar 3, one second"),
         ("video_1_per_second", "HeyGen Video 1, one second"), ("hyperframes_per_minute", "HeyGen HyperFrames, one minute"))
RIGHTS = (
    ("we_may_use_the_voices_commercially",
     "ElevenLabs: paid plans may use speech commercially; Voice Library voices carry a commercial licence.\n"
     "May we use the chosen voices for this test?"),
    ("we_may_use_the_voices_for_a_speaking_avatar",
     "ElevenLabs: files may be used outside its service; speech in another provider's avatar is not mentioned.\n"
     "May we use the voices for a speaking avatar?"),
    ("we_may_use_the_stock_avatar_commercially",
     "HeyGen: \"A stock avatar is licensed for commercial use on paid plans.\"\nMay we use the chosen stock presenter?"),
    ("heygen_api_credit_counts_as_a_paid_plan",
     "HeyGen's explanation of 2026-12-07 names the prepaid API balance as commercial use; its terms do not name it.\n"
     "Do you accept that your API balance counts as a paid plan?"))


def prefill(a: dict[str, Any], *, new: bool = True) -> dict[str, Any]:
    """The form with our proposals where nothing is written yet. Names, acceptance and rights stay empty."""
    from brain_nexus.media.benchmark.costs import PRICES

    a |= {k: v for k, v in TEST_CLIENT.items() if (new and k == "stage") or not a.get(k)}
    for role in ("owner", "operator"):
        a["people"][role]["actor_id"] = a["people"][role]["actor_id"] or TEST_PERSON
    for field, (engine, per) in PER.items():
        if a["prices"].get(field) is None:
            a["prices"][field] = float(Decimal(PRICES[engine]["upper"]) * per / 1_000_000)
    return a


def save(path: Path, a: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(a, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def ask_all(a: dict[str, Any], *, say: Callable[..., None], read: Callable[[str], str], today: date,
            keep: Callable[[dict[str, Any]], None]) -> str | None:
    """Ask what is still open and keep every answer at once. Returns why the questions ended early, or ``None``."""
    def yes(question: str) -> bool:
        say("\n" + question)
        return read('Type "yes" or "no": ').strip().lower() == "yes"

    people, p, r = a["people"], a["prices"], a["rights"]
    if not str(people["owner"].get("full_name") or "").strip():
        say("\nYou decide as the owner, and you may start the test yourself.")
        name = " ".join(read("Your first and last name: ").split())
        if len(name.split()) < 2:
            return "the first and last name of a person is needed"
        people["owner"]["full_name"] = name
        people["operator"]["full_name"] = people["operator"].get("full_name") or name
        keep(a)
    if p.get("accepted_by_owner") is not True or not p.get("checked_on"):
        say("\nThe prices we propose, in USD. Each is the MOST you would accept. HeyGen names only \"from\" prices: Avatar 6 from "
            "0.05 a second,\nVideo 1 from 0.02 a second, HyperFrames from 0.15 a minute. If HeyGen charges more than your figure, the "
            "test stops.")
        for field, label in SHOWN:
            say(f"   {label:<34} {p[field]}")
        if not yes("Did you compare them with your accounts today, and do you accept them as the most to pay?"):
            return "the prices are not accepted. Write your own figures into .local/benchmark_approval.json and start again"
        p["accepted_by_owner"], p["checked_on"] = True, today.isoformat()
        keep(a)
    if not p.get("heygen_billing_step_seconds"):
        p["heygen_billing_step_seconds"] = 1 if yes("Does your HeyGen price list count every second? (\"no\" = every started minute)") \
            else 60
        keep(a)
    if a["cloudinary"].get("free_plan") is not True:
        if not yes("The finished files are stored privately at Cloudinary. Is that account on the free plan?"):
            return "a paid Cloudinary plan has no price here yet"
        a["cloudinary"]["free_plan"] = True
        keep(a)
    for field, question in RIGHTS:
        if r.get(field) is not True:
            if not yes(question):
                return f"rights.{field} is not confirmed"
            r[field] = True
            keep(a)
    if not str(r.get("licence_reference") or "").strip():
        say(f"\nWhich terms do these answers rest on? Enter alone means: {RIGHTS_READ}")
        r["licence_reference"] = " ".join(read("Terms: ").split())[:200] or RIGHTS_READ
        keep(a)
    if not r.get("valid_until"):
        usual = (today + timedelta(days=RIGHTS_DAYS)).isoformat()
        r["valid_until"] = read(f"These answers hold until (YYYY-MM-DD, Enter alone means {usual}): ").strip() or usual
        keep(a)
    return None


__all__ = ["RIGHTS", "ask_all", "prefill", "save"]
