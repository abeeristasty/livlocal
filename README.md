# Livingston Demand Calendar

A 14-day demand planner for a food business in Livingston, NJ. For each day it gives a
volume level, the reason in plain language, and what to prep and how to staff.

The swings in this town aren't random. Four local calendars drive them, and they interact:

| Calendar | Source | Format |
|---|---|---|
| School district | Livingston Public Schools 2026-27 academic calendar (PDF, transcribed to `data/school_calendar_2026_27.json`) | PDF |
| Jewish calendar | [Hebcal](https://www.hebcal.com) API: holidays, Shabbat candle lighting and havdalah for 07039 | live JSON |
| Hospital | Cooperman Barnabas Medical Center shift pattern (`data/hospital.json`) | **assumed**, confirm |
| Weather | [Open-Meteo](https://open-meteo.com) forecast for Livingston | live JSON |

`sources.py` does the lookups (no model). `planner.py` hands Claude the per-day fact sheet,
and Claude works out how the calendars interact on each day: a rainy Friday before Shabbat
during Chanukah is not the sum of three lookups. The plan comes back as schema-enforced JSON.
You can also ask questions about any day.

## What this is not

It's a **directional planner, not a statistical forecast.** Without the shop's sales history,
the weekday baseline is a heuristic. Put 2-3 weeks of the owner's rough daily totals in
`data/business.json` → `sales_history` and the baseline recalibrates to them (7+ days needed).
The page always says which baseline it's using.

## Run locally

Needs Python 3.10+ and an Anthropic API key.

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
cp .env.example .env          # put your key after ANTHROPIC_API_KEY=
./venv/bin/python app.py      # http://localhost:5000
```

Options: `?start=2026-12-18` to plan from another date, `?days=7` for a shorter window (max 16:
the weather forecast limit). Plans are cached per identical fact sheet; **Re-plan** forces a new one.

## Before the demo

- Replace the placeholder shop in `data/business.json` with the partner business (hours,
  Shabbat observance, delivery) and its sales totals.
- Confirm the hospital shift times in `data/hospital.json`.
- Load the page once beforehand: the first plan takes 30-60 s, then it's cached.

## Deploy (Render)

Connect the repo; `render.yaml` sets build and start commands. Add `ANTHROPIC_API_KEY`
in the service's Environment settings.
