import json
import os
import secrets
import sys
from datetime import date, timedelta

import click
from dotenv import load_dotenv
from flask import Flask, jsonify, redirect, render_template, request, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

import auth
import planner
import sources

load_dotenv()  # ANTHROPIC_API_KEY, SECRET_KEY etc. from .env locally; Render sets them as env vars

app = Flask(__name__)

def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes")


ON_RENDER = bool(os.environ.get("RENDER"))
# PRODUCTION=1: the site is public over HTTPS (Render, or a laptop behind a tunnel).
PRODUCTION = ON_RENDER or _flag("PRODUCTION")
# BEHIND_PROXY=1: requests arrive through exactly one proxy or tunnel (Render, Cloudflare
# Tunnel, nginx, Caddy). Only set it when that's true: it makes the app trust the
# X-Forwarded-For header that proxy adds, to see visitors' real IPs.
# PROXY_HOPS: how many proxies sit in front (Orchard public mode 1, Orchard behind a
# Cloudflare Tunnel 2). Defaults to 1 when BEHIND_PROXY is set.
_hops = int(os.environ.get("PROXY_HOPS") or (1 if (ON_RENDER or _flag("BEHIND_PROXY")) else 0))
if _hops:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=_hops, x_proto=_hops, x_host=_hops)

secret = os.environ.get("SECRET_KEY")
if not secret:
    if PRODUCTION:
        sys.exit("SECRET_KEY is not set. Put a long random string in .env (or your host's settings).")
    secret = secrets.token_hex(32)
    print("SECRET_KEY not set: using a temporary one, so logins reset when the server restarts.",
          file=sys.stderr)

app.config.update(
    SECRET_KEY=secret,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=PRODUCTION,  # HTTPS-only cookie when public; local dev is plain http
    PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
)

PORTAL_NAME = "Shop Portal"

# The portal's tabs, in order. Add a tab: write its route with @auth.login_required
# and add (endpoint, label) here.
TABS = [
    {"endpoint": "busy_calendar", "label": "Busy calendar"},
]


@app.context_processor
def portal_context():
    business = json.loads((sources.DATA / "business.json").read_text())
    return {
        "portal_name": PORTAL_NAME,
        "business_name": business.get("name", ""),
        "tabs": TABS,
        "current_user": auth.current_user(),
        "csrf_token": auth.csrf_token,
    }


@app.before_request
def csrf_protect():
    if request.method == "POST":
        auth.check_csrf()


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    if auth.current_user():
        resp.headers.setdefault("Cache-Control", "no-store")  # no logged-in pages in shared caches
    return resp


# ---------- login ----------

@app.route("/login", methods=["GET", "POST"])
def login():
    next_url = auth.safe_next(request.args.get("next"))
    if auth.current_user():
        return redirect(next_url)

    ctx = {"next_url": next_url, "no_accounts": not auth.load_users()}
    if request.method == "GET":
        return render_template("login.html", **ctx)

    email = request.form.get("email", "").strip()
    password = request.form.get("password", "")
    if auth.too_many_failures(email):
        return render_template("login.html", email=email,
                               error="Too many attempts. Wait 10 minutes and try again.", **ctx), 429
    if not auth.verify(email, password):
        auth.record_failure(email)
        return render_template("login.html", email=email, error="Wrong email or password.", **ctx), 401

    auth.clear_failures()
    auth.log_in(email)
    return redirect(next_url)


@app.post("/logout")
def logout():
    auth.log_out()
    return redirect(url_for("login"))


# ---------- portal ----------

def _facts():
    start = request.args.get("start")
    days = request.args.get("days", "14")
    try:
        start_date = date.fromisoformat(start) if start else None
    except ValueError:
        start_date = None
    return sources.build_days(start_date, int(days) if days.isdigit() else 14)


@app.get("/")
@auth.login_required
def home():
    return redirect(url_for(TABS[0]["endpoint"]))


@app.get("/calendar")
@auth.login_required
def busy_calendar():
    # Renders straight away from the calendars; the plan is filled in by /api/plan.
    return render_template("calendar.html", facts=_facts())


@app.get("/api/plan")
@auth.login_required
def api_plan():
    facts = _facts()
    plan = planner.make_plan(facts, use_cache=request.args.get("refresh") != "1")
    return jsonify(plan)


@app.post("/api/ask")
@auth.login_required
def api_ask():
    question = (request.get_json(silent=True) or {}).get("question", "").strip()
    if not question:
        return jsonify({"flagged": True, "error": "Type a question first."}), 400
    facts = _facts()
    plan = planner.make_plan(facts)  # served from cache after the first load
    if plan.get("flagged"):
        return jsonify(plan)
    return jsonify(planner.ask(facts, plan, question))


@app.get("/healthz")
def healthz():
    return "ok"


# ---------- accounts (run on the server, never exposed on the web) ----------

@app.cli.command("add-user")
@click.argument("email")
@click.password_option()
def add_user(email, password):
    """Create or reset a portal account: flask --app app add-user owner@example.com"""
    if len(password) < 10:
        raise click.ClickException("Use a password of at least 10 characters.")
    auth.save_user(email, password)
    users = json.loads(auth.USERS_FILE.read_text())
    click.echo(f"Saved {email.strip().lower()} to {auth.USERS_FILE}.")
    click.echo("For Render (its disk resets on deploy), set this environment variable:")
    click.echo("PORTAL_USERS=" + json.dumps(users, separators=(",", ":")))


if __name__ == "__main__":
    # Development server only. Never expose it to the internet: its debugger runs code.
    # To host for real, use ./serve.sh (gunicorn).
    if PRODUCTION:
        sys.exit("PRODUCTION is set: start the site with ./serve.sh, not python app.py.")
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)), debug=True)
