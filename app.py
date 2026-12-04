import os
from datetime import date

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

import planner
import sources

load_dotenv()  # ANTHROPIC_API_KEY from .env locally; Render sets it as an env var

app = Flask(__name__)


def _facts():
    start = request.args.get("start")
    days = int(request.args.get("days", 14))
    try:
        start_date = date.fromisoformat(start) if start else None
    except ValueError:
        start_date = None
    return sources.build_days(start_date, days)


@app.get("/")
def index():
    # Renders straight away from the calendars; the plan is filled in by /api/plan.
    return render_template("index.html", facts=_facts())


@app.get("/api/plan")
def api_plan():
    facts = _facts()
    plan = planner.make_plan(facts, use_cache=request.args.get("refresh") != "1")
    return jsonify(plan)


@app.post("/api/ask")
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


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=True)
