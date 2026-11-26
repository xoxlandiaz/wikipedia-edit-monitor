"""Flask application: review queue, edit page with judgement form, collection monitor and a small JSON API."""
import secrets
import sqlite3
import time
from datetime import datetime, timezone

from flask import Flask, abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.exceptions import HTTPException, SecurityError

from . import charts, config, history, live_charts, live_db, queries, scoring
from .signs import SIGNS, signs


def choice(value, allowed, name):
    if value not in allowed:
        abort(400, f"{name} must be one of: {', '.join(allowed)}")
    return value


def hours_arg():
    raw = request.args.get("hours", "24")
    if not (raw.isascii() and raw.isdigit() and len(raw) <= 3 and 1 <= int(raw) <= config.MAX_HOURS):
        abort(400, f"hours must be a whole number from 1 to {config.MAX_HOURS}")
    return int(raw)


def queue_args():
    return (choice(request.args.get("wiki", "enwiki"), config.WIKIS, "wiki"),
            choice(request.args.get("method", "baseline"), config.METHODS, "method"), hours_arg())


def diff_url(row):
    old = f"&oldid={int(row['old_rev_id'])}" if row["old_rev_id"] else ""
    return f"https://{row['wiki'][:2]}.wikipedia.org/w/index.php?diff={int(row['rev_id'])}{old}"


def create_app(bundle, db_path=None, state=None, secret_key=None, clock=time.time, past=None):
    app = Flask(__name__)
    app.config.update(SECRET_KEY=secret_key or secrets.token_hex(32), SESSION_COOKIE_SAMESITE="Lax",
                      SESSION_COOKIE_HTTPONLY=True, MAX_CONTENT_LENGTH=16 * 1024,
                      TRUSTED_HOSTS=["127.0.0.1", "localhost"])
    app.jinja_env.globals.update(diff_url=diff_url, wikis=config.WIKIS, methods=config.METHODS, names=charts.NAMES)
    app.jinja_env.filters["utc"] = lambda ts: "-" if ts is None else \
        datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    def conn():
        if "conn" not in g:
            try:
                g.conn = live_db.open_live(db_path)
            except live_db.LiveDbError as exc:
                abort(503, str(exc))
        return g.conn

    def find(wiki, rev_id):
        choice(wiki, config.WIKIS, "wiki")
        row = queries.detail(conn(), wiki, rev_id) if rev_id < 2 ** 63 else None
        return row or abort(404, "this edit is not in the live database")

    @app.teardown_appcontext
    def close(_):
        if "conn" in g:
            g.conn.close()

    @app.before_request
    def identity():
        session.setdefault("who", secrets.token_hex(8))         # random, not linked to a person
        session.setdefault("csrf", secrets.token_hex(16))

    @app.after_request
    def headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'; "
            "base-uri 'none'")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(HTTPException)
    def http_error(exc):
        if request.path.startswith("/api/"):
            return jsonify(error=exc.description), exc.code
        if isinstance(exc, SecurityError):      # foreign Host: no page can be built for it
            return "this address is not allowed", exc.code
        return render_template("error.html", code=exc.code, message=exc.description), exc.code

    @app.errorhandler(sqlite3.Error)
    def db_error(exc):
        app.logger.exception("database error")
        message = "the live database could not be read or written; see the application log"
        if request.path.startswith("/api/"):
            return jsonify(error=message), 503
        return render_template("error.html", code=503, message=message), 503

    @app.get("/")
    def home():
        return render_template("home.html", status=queries.health(conn(), clock(), state),
                               every=config.HOME_POLL_S, charts_every=config.HOME_CHARTS_S,
                               minutes=config.PULSE_MINUTES)

    @app.get("/queue")
    def index():
        wiki, method, hours = queue_args()
        found = queries.queue(conn(), bundle, wiki, method, hours, now=clock())
        return render_template("queue.html", rows=found, wiki=wiki, method=method, hours=hours,
                               status=queries.health(conn(), clock(), state), info=bundle.info)

    @app.get("/edit/<wiki>/<int:rev_id>")
    def edit(wiki, rev_id):
        row = find(wiki, rev_id)
        f = scoring.live_features(conn(), wiki, rev_id, bundle.lagged)
        return render_template("edit.html", row=row, features=f, scores=queries.scores(conn(), bundle, wiki, rev_id),
                               raw_windows=queries.scored_before(conn(), wiki, rev_id, scoring.rule_since(conn())),
                               signs=signs(f, bundle.info["chosen"][wiki]["baseline"]),
                               judgements=queries.rows(conn(), queries.JUDGED, (wiki, rev_id)),
                               # shown only after the judgement, which it would influence
                               judged=any(j["session_pseudonym"] == session["who"]
                                          for j in queries.rows(conn(), queries.JUDGED, (wiki, rev_id))),
                               options=config.JUDGEMENTS, csrf=session["csrf"])

    @app.post("/edit/<wiki>/<int:rev_id>/judgement")
    def judge(wiki, rev_id):
        find(wiki, rev_id)
        if not secrets.compare_digest(request.form.get("csrf", "").encode(), session["csrf"].encode()):
            abort(400, "the form has expired; reload the page and try again")
        value = choice(request.form.get("judgement"), config.JUDGEMENTS, "judgement")
        if conn().execute("SELECT 1 FROM edit_scores WHERE wiki = ? AND rev_id = ?", (wiki, rev_id)).fetchone() is None:
            abort(400, "this edit is not in the review queue (a bot edit, or not scored yet)")
        with conn() as c:
            c.execute("INSERT INTO patroller_judgements (wiki, rev_id, judgement, judged_at, session_pseudonym) "
                      "VALUES (?, ?, ?, ?, ?)", (wiki, rev_id, value, clock(), session["who"]))
        flash("Judgement stored.")
        return redirect(url_for("edit", wiki=wiki, rev_id=rev_id))

    totals = {}                              # all-time totals of the reloaded part, see queries.status

    @app.get("/monitor")
    def monitor():
        now = clock()
        return render_template("monitor.html", s=queries.status(conn(), bundle, state, now),
                               c=live_charts.build(conn(), bundle, now), totals_minutes=config.TOTALS_S // 60, info=bundle.info)

    @app.get("/monitor/live")
    def monitor_live():
        """The part of the monitor that the page reloads every minute."""
        now = clock()
        return render_template("monitor_live.html", s=queries.status(conn(), bundle, state, now, totals),
                               c=live_charts.build(conn(), bundle, now), totals_minutes=config.TOTALS_S // 60)

    def history_args():
        """Wiki, method and day of the results page; a day is written as 2026-11-09."""
        wiki = choice(request.args.get("wiki", history.FIRST_VIEW[0]), config.WIKIS, "wiki")
        method = choice(request.args.get("method", history.FIRST_VIEW[1]), config.METHODS, "method")
        days = {charts.iso(d): d for d in past.days}
        return wiki, method, days[choice(request.args.get("day", min(days)), days, "day")]

    @app.get("/results")
    def results():
        if past is None:
            return render_template("results.html", past=None)
        wiki, method, day = history_args()
        now = past.by[wiki, day]
        return render_template(
            "results.html", past=past, wiki=wiki, method=method, day=day, day_text=charts.iso(day), now=now,
            own=now["methods"][method], rows=past.top(wiki, day, method), iso=charts.iso,
            day_name=charts.day_name(day, year=True), c=charts.lines(past, wiki, config.METHODS),
            sign_texts=[text for text, _ in SIGNS], timeline=charts.timeline(past))

    @app.get("/api/history")
    def api_history():
        if past is None:
            abort(404, "the file with the historical days is missing")
        wiki, method, day = history_args()
        now = past.by[wiki, day]
        return jsonify(wiki=wiki, method=method, day=charts.iso(day), part=now["period"], base_rate=now["base_rate"],
                       summary=past.summary[now["period"]]["wikis"][wiki]["methods"][method],
                       edits=past.top(wiki, day, method))

    @app.get("/api/queue")
    def api_queue():
        wiki, method, hours = queue_args()
        return jsonify(wiki=wiki, method=method, hours=hours, model_status=bundle.info["status"],
                       edits=queries.queue(conn(), bundle, wiki, method, hours, now=clock()))

    @app.get("/api/recent")
    def api_recent():
        """Edits received in the last seconds, for the home page; `since` is a receipt time (Unix seconds)."""
        now = clock()
        raw = request.args.get("since", "")
        try:
            since = float(raw) if raw else now - config.HOME_START_S
        except ValueError:
            abort(400, "since must be a time in Unix seconds")
        if since != since or since in (float("inf"), float("-inf")):
            abort(400, "since must be a time in Unix seconds")
        return jsonify(now=now, edits=queries.recent(conn(), since, now))

    @app.get("/api/pulse")
    def api_pulse():
        now = clock()
        return jsonify(now=now, minutes=queries.pulse(conn(), now),
                       collector_running=queries.health(conn(), now, state)["collector_running"])

    @app.get("/api/status")
    def api_status():
        return jsonify(queries.status(conn(), bundle, state, clock()))

    return app
