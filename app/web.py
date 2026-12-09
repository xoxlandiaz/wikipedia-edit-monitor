"""Flask application: review queue, edit page with judgement form, collection monitor and a small JSON API."""
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from flask import Flask, abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.exceptions import HTTPException, SecurityError

from . import charts, config, history, live_charts, live_db, login, queries, scoring, supervised_check, supervised_results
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


def queue_args(methods=config.METHODS):
    return (choice(request.args.get("wiki", "enwiki"), config.WIKIS, "wiki"),
            choice(request.args.get("method", "baseline"), methods, "method"), hours_arg())


def diff_url(row):
    old = f"&oldid={int(row['old_rev_id'])}" if row["old_rev_id"] else ""
    return f"https://{row['wiki'][:2]}.wikipedia.org/w/index.php?diff={int(row['rev_id'])}{old}"


def create_app(bundle, db_path=None, state=None, secret_key=None, clock=time.time, past=None, supervised=None,
               guard=None, hosts=(), secure=False):
    """`guard` (a login.Guard) makes every page except the sign-in need the account; `hosts` are the network
    addresses the page also answers to; `secure` marks the session cookie for HTTPS only."""
    app = Flask(__name__)
    app.config.update(SECRET_KEY=secret_key or secrets.token_hex(32), SESSION_COOKIE_SAMESITE="Lax",
                      SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SECURE=secure, MAX_CONTENT_LENGTH=16 * 1024,
                      PERMANENT_SESSION_LIFETIME=timedelta(days=config.SESSION_DAYS),
                      SESSION_REFRESH_EACH_REQUEST=False,       # a sign-in ends SESSION_DAYS after it was made
                      SESSION_COOKIE_NAME="__Host-wikimon" if secure else "session",
                      TRUSTED_HOSTS=["127.0.0.1", "localhost", *hosts])
    app.jinja_env.globals.update(sign_in=guard is not None)
    app.jinja_env.globals.update(diff_url=diff_url, wikis=config.WIKIS, methods=config.METHODS, names=charts.NAMES,
                                 live_methods=bundle.methods)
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

    def signed_in():
        try:
            account = guard.current()
        except login.LoginError as exc:
            app.logger.error("%s", exc)
            return False
        return account is not None and session.get("user") == account["user"] \
            and session.get("version") == login.version(account) \
            and session.get("at", 0) > account["signed_out"]

    @app.before_request
    def require_sign_in():
        if guard is None or request.routing_exception is not None:     # foreign Host, unknown page: its error
            return None
        if request.endpoint in ("sign_in", "static") or signed_in():
            return None
        if request.path.startswith("/api/"):
            return jsonify(error="sign in first"), 401
        target = request.full_path if request.query_string else request.path
        return redirect(url_for("sign_in", next=target))

    def form_token_ok():
        return secrets.compare_digest(request.form.get("csrf", "").encode(), session["csrf"].encode())

    @app.route("/login", methods=["GET", "POST"])
    def sign_in():
        if guard is None:
            return redirect(url_for("home"))
        target = login.safe_next(request.values.get("next")) or url_for("home")
        error, code = None, 200
        if request.method == "POST":
            address = request.remote_addr or "?"
            if not form_token_ok():
                error, code = "The form has expired; try again.", 400
            else:
                try:
                    result = guard.attempt(address, request.form.get("user", ""), request.form.get("password", ""))
                except login.LoginError as exc:
                    app.logger.error("%s", exc)
                    result = "wrong"
                if result == "ok":
                    account = guard.current()
                    session.clear()                         # a new session: nothing from before the sign-in
                    session.permanent = True
                    session.update(user=account["user"], version=login.version(account), at=guard.signed_in_at(),
                                   who=secrets.token_hex(8), csrf=secrets.token_hex(16))
                    app.logger.warning("signed in from %s", address)
                    return redirect(target)
                if result == "locked":
                    app.logger.warning("sign-in locked for %s", address)
                    error, code = f"Too many wrong passwords; try again in {login.LOCK_S // 60} minutes.", 429
                else:
                    app.logger.warning("wrong user or password from %s", address)
                    error, code = "Wrong user name or password.", 401
        elif signed_in():
            return redirect(target)
        return render_template("login.html", error=error, next=target), code

    @app.post("/logout")
    def sign_out():
        if not form_token_ok():
            abort(400, "the form has expired; reload the page and try again")
        if guard is not None:
            guard.sign_out_everywhere()                 # a copied cookie must not stay valid
            app.logger.warning("signed out from %s", request.remote_addr)
        session.clear()
        return redirect(url_for("sign_in"))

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
        wiki, method, hours = queue_args(bundle.methods)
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
            sign_texts=[text for text, _ in SIGNS], timeline=charts.timeline(past), sup=supervised,
            sc=supervised and charts.lines(supervised, wiki, supervised_results.METHODS),
            sup_methods=supervised_results.METHODS)

    check = supervised_check.Check(bundle, db_path)
    app.extensions["supervised_check"] = check           # warmed up in the background by `serve`

    @app.get("/check")
    def model_check():
        """Recent closed days of the running database, ranked by every method's stored receipt-time scores."""
        wiki = choice(request.args.get("wiki", config.WIKIS[0]), config.WIKIS, "wiki")
        method = choice(request.args.get("method", bundle.methods[-1]), bundle.methods, "method")
        r = check.build(conn(), wiki, clock())
        page = dict(wiki=wiki, method=method, r=r, iso=charts.iso, day_name=lambda d: charts.day_name(d, year=True))
        if not r["days"]:
            return render_template("check.html", **page)
        days = {charts.iso(d["day"]): d for d in r["days"]}
        now = days[choice(request.args.get("day", charts.iso(r["days"][0]["day"])), days, "day")]
        own = now["methods"].get(method)
        return render_template(
            "check.html", **page, now=now, own=own,
            rows=supervised_check.rows(conn(), wiki, own["top"], now["methods"].get("baseline", {}).get("top", ()))
            if own else [],
            c=charts.lines(supervised_check.Series(wiki, r["days"], r["methods"]), wiki, r["methods"]))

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
        wiki, method, hours = queue_args(bundle.methods)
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
