# LivLocal

A local hub for a Livingston, NJ food business, behind its own login. Its first tab is the
**Busy calendar**: a 14-day demand planner. For each day it gives a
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

## Portal and login

The app is a small portal behind a login. Its tabs live in `TABS` in `app.py`; for now
there is one, **Busy calendar**. Every page and API route needs a logged-in session.

Create an account (passwords are stored only as hashes, in the gitignored `data/users.json`):

```bash
./venv/bin/flask --app app add-user owner@example.com
```

It also prints a `PORTAL_USERS=...` line. Paste that into Render's environment settings,
because Render's disk is wiped on every deploy. Sessions last 12 hours. Five wrong passwords
from one address, or ten for one account from anywhere, lock login for 10 minutes.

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
cp .env.example .env          # put your key after ANTHROPIC_API_KEY=, any long random SECRET_KEY
./venv/bin/flask --app app add-user you@example.com
./venv/bin/python app.py      # http://localhost:5000, log in with that account
```

Options: `?start=2026-12-18` to plan from another date, `?days=7` for a shorter window (max 16:
the weather forecast limit). Plans are cached per identical fact sheet; **Re-plan** forces a new one.

## Before the demo

- Replace the placeholder shop in `data/business.json` with the partner business (hours,
  Shabbat observance, delivery) and its sales totals.
- Confirm the hospital shift times in `data/hospital.json`.
- Load the page once beforehand: the first plan takes 30-60 s, then it's cached.

## Self-host (e.g. an old laptop)

1. Set up as in **Run locally**, and create an account with `add-user`.
2. In `.env`: `SECRET_KEY` (a long random string), `PRODUCTION=1` once the site is public
   over HTTPS, and `BEHIND_PROXY=1` only if traffic arrives through one tunnel or reverse
   proxy (Cloudflare Tunnel, Caddy, nginx). That lets the login throttle see real visitor IPs.
3. Start it with `./serve.sh` (gunicorn on 127.0.0.1:8000), not `python app.py`: the
   development server's debugger can run code and must never face the internet.
4. Point your tunnel or proxy at `http://127.0.0.1:8000`. For other devices on your home
   network only, use `HOST=0.0.0.0 ./serve.sh` instead.
5. Keep the laptop plugged in with sleep turned off, and open the site a minute before presenting.

## Deploy (Render, free plan)

1. Create your login locally and copy the `PORTAL_USERS=...` line it prints:
   `./venv/bin/flask --app app add-user you@example.com`
2. In the Render dashboard: **New > Blueprint**, connect this GitHub repo, keep the path `render.yaml`.
3. Render asks for the two secret values: `ANTHROPIC_API_KEY`, and `PORTAL_USERS` (paste
   everything after `PORTAL_USERS=`). `SECRET_KEY` is generated for you. Click **Deploy Blueprint**.
4. Every push to `main` redeploys.

Render only accepts those secret values when it first creates the service. To change
them later (e.g. to add an account), edit them under the service's **Environment** tab.

Free-plan behaviour to plan the demo around: the service sleeps after 15 minutes without
traffic and takes about a minute to wake, and its disk is wiped on every restart, so the
saved plan is rebuilt on the first visit after waking (another 30-60 s). **Open the site
about 3 minutes before presenting** and let the plan finish loading.
