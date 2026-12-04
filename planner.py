"""The judgment step: Claude reads the four calendars for each day and decides
how they interact, then writes the level, the reason, prep and staffing.

Failures never raise into the page: they come back as {"flagged": True, "error": ...}.
"""

import hashlib
import json
import os
from pathlib import Path

import anthropic

MODEL = "claude-opus-5-5"
CACHE = Path(os.environ["STATE_DIR"]) / "cache" if os.environ.get("STATE_DIR") else Path(__file__).parent / "cache"

LEVELS = ["closed", "very low", "low", "normal", "high", "very high"]
SIDE = ["low", "normal", "high"]

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "biggest_spike_date": {"type": "string"},
        "biggest_spike_why": {"type": "string"},
        "days": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "date": {"type": "string"},
                    "level": {"type": "string", "enum": LEVELS},
                    "vs_typical": {"type": "string"},
                    "walk_in": {"type": "string", "enum": SIDE},
                    "delivery": {"type": "string", "enum": SIDE},
                    "drivers": {"type": "array", "items": {"type": "string"}},
                    "reason": {"type": "string"},
                    "prep": {"type": "string"},
                    "staffing": {"type": "string"},
                },
                "required": ["date", "level", "vs_typical", "walk_in", "delivery",
                             "drivers", "reason", "prep", "staffing"],
                "additionalProperties": False,
            },
        },
        "caveats": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["headline", "biggest_spike_date", "biggest_spike_why", "days", "caveats"],
    "additionalProperties": False,
}

SYSTEM = """You are the planning assistant for one food business in Livingston, New Jersey.
You turn a fact sheet of four local calendars into a day-by-day demand plan the owner can act on.

Livingston context you can rely on:
- Cooperman Barnabas Medical Center, one of New Jersey's largest hospitals, is in town. Its staff
  rotate at fixed shift changes, and patients' families stay in town for days and eat out.
- Livingston has a large Jewish community. Friday afternoons before Shabbat candle lighting bring a
  takeout and baked-goods rush and an early drop-off; observant customers don't shop Friday evening
  through Saturday havdalah. Holiday eves behave like Fridays. Chanukah lifts demand for fried
  foods, doughnuts (sufganiyot), latkes and gatherings, mostly in the evenings and on weekends.
- It is a school-centred, high-income suburb: early dismissals and closed school days move lunch
  and midday family traffic; breaks thin out weekday regulars when families travel.
- Weather: rain and snow cut walk-in and push delivery and order-ahead up; cold boosts hot drinks.

How to work:
- Use only the facts given for each day. Do not invent events, attendance figures or sales numbers.
- The hospital shift times are an assumed typical pattern, not confirmed. Treat them as background.
- The baseline index is a weekday shape (1.0 = average day). It is a heuristic unless the fact
  sheet says it was calibrated from owner totals. Do not present output as a statistical forecast.
- The interactions are the point: say when two drivers stack (a rainy Friday before Shabbat during
  Chanukah) or cancel out, and which one wins.
- If the business is closed that day, level is "closed".
- vs_typical: a rough directional range against a normal day of that weekday, e.g. "+20-30%",
  "about normal", "-15-25%". Use a range, never a single precise number.
- reason: one or two plain sentences an owner reads in five seconds.
- prep and staffing: specific and doable: which hours, what to pre-bake or pre-make, how many
  extra hands, when to stage delivery orders. Respect the business's opening hours.
- drivers: 1-4 short tags, e.g. "Shabbat eve", "Chanukah night 5", "heavy rain", "early dismissal".
- caveats: 2-3 honest limits of this plan (e.g. no owner sales data yet, hospital times assumed,
  weather beyond about 7 days is uncertain).
- biggest_spike_date is the busiest day; biggest_spike_why explains it in two sentences for a demo."""

ASK_SYSTEM = SYSTEM + """

Now answer the owner's question about the plan. Ground every claim in the fact sheet and the plan.
Be direct and short (under 120 words). If they ask about a date outside the fact sheet, say you
only have data for the dates shown."""

_client = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic()
    return _client


def _flag(error: str) -> dict:
    return {"flagged": True, "error": error}


def _call(system: str, user: str, effort: str, schema: dict | None, max_tokens: int) -> dict:
    """One streamed request. Returns {"text": ...} or a flagged error dict."""
    output_config: dict = {"effort": effort}
    if schema:
        output_config["format"] = {"type": "json_schema", "schema": schema}
    try:
        with _get_client().beta.messages.stream(
            model=MODEL,
            max_tokens=max_tokens,
            output_config=output_config,
            # If a safety classifier declines, the API retries on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=system,
            messages=[{"role": "user", "content": user}],
        ) as stream:
            response = stream.get_final_message()
    except anthropic.AuthenticationError:
        return _flag("API key missing or invalid. Set ANTHROPIC_API_KEY in .env.")
    except anthropic.RateLimitError:
        return _flag("Rate limited by the API. Wait a few seconds and try again.")
    except anthropic.APIStatusError as e:
        return _flag(f"API error {e.status_code}: {e.message}")
    except anthropic.APIConnectionError:
        return _flag("Could not reach the API. Check the network connection.")
    except anthropic.AnthropicError as e:
        return _flag(f"API client error: {e}")
    except TypeError as e:
        # The SDK raises a plain TypeError when it finds no credentials at all.
        if "authentication" in str(e):
            return _flag("No API key found. Set ANTHROPIC_API_KEY in .env.")
        raise

    if response.stop_reason == "refusal":
        return _flag("The model declined this request.")
    text = "".join(b.text for b in response.content if b.type == "text")
    if response.stop_reason == "max_tokens":
        return _flag("The model's reply was cut off before finishing.")
    return {"text": text}


def _facts_text(facts: dict) -> str:
    return "FACT SHEET (JSON):\n" + json.dumps(facts, indent=1)


def _cache_key(facts: dict) -> str:
    blob = json.dumps(facts, sort_keys=True) + SYSTEM + MODEL
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def make_plan(facts: dict, use_cache: bool = True) -> dict:
    """Fact sheet -> plan dict. Cached on disk per identical fact sheet, so reloads are instant."""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"plan-{facts['start']}-{_cache_key(facts)}.json"
    if use_cache and path.exists():
        return json.loads(path.read_text())

    result = _call(
        SYSTEM,
        _facts_text(facts) + f"\n\nWrite the plan for all {len(facts['days'])} days, in date order.",
        effort="medium",
        schema=PLAN_SCHEMA,
        max_tokens=32000,
    )
    if result.get("flagged"):
        return result
    try:
        plan = json.loads(result["text"])
    except json.JSONDecodeError:
        return _flag("The model's plan was not valid JSON.")

    plan["flagged"] = False
    path.write_text(json.dumps(plan))
    return plan


def ask(facts: dict, plan: dict, question: str) -> dict:
    """Free-text question about the plan, e.g. 'Why is Friday so high?'"""
    user = (_facts_text(facts) + "\n\nPLAN (JSON):\n" + json.dumps(plan, indent=1)
            + "\n\nOWNER'S QUESTION: " + question.strip()[:500])
    result = _call(ASK_SYSTEM, user, effort="low", schema=None, max_tokens=4000)
    if result.get("flagged"):
        return result
    return {"flagged": False, "answer": result["text"].strip()}
