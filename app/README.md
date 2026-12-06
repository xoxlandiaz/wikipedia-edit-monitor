# Live application

Collects new article edits of English and Russian Wikipedia, scores each one as it arrives and shows patrollers
which edits to look at first.

**Value.** This component enables *Wikipedia patrollers* to *decide which new edits to review first* by *scoring
every new non-bot edit within seconds of receipt and ranking the queue per wiki*, resulting in *a limited review
budget (100 edits) being spent on the edits with the most warning signs*.

```
Wikimedia EventStreams -> wikimon collector -> live.sqlite -> features.as_of + Q2 models -> edit_scores -> web page / JSON
                                                   ^------------- judgements (kept apart from labels) --------'
```

## Start

Python 3.15 and the pinned versions (the stored models need the same scikit-learn and numpy).

```
python3 -m venv .venv && .venv/bin/pip install -r app/requirements.txt
.venv/bin/python -m app run            # collector + scorer + page at http://127.0.0.1:8765, Ctrl+C stops all
```

On a server it runs as the systemd service `wikimon-app` (`deploy/wikimon-app.service`, installed by
`deploy/setup_app.sh`) from the files of `deploy/server_files.txt` only, with its own live database and key under
`/srv/wikimon/app/data/live` and no access to the assessed data; the page stays on 127.0.0.1 and is opened through
an SSH tunnel, or, after `deploy/setup_lan.sh`, also on the server's private network address with sign-in and
HTTPS (`--host`). `run` ends with an error when its collector stops by itself, so that the service starts everything
again rather than show a page without collection. Steps, in Russian: `deploy/APP_MIGRATION.md`.

The models are in `app/model_files/` (file and its record with SHA256; checked before loading, because opening a
pickle runs code). The first run creates `data/live/live.sqlite` and its own pseudonymisation key next to it (both
git-ignored; the database cannot be continued without its key). No account, key or password is needed; only public Wikimedia services are used. Single steps:

| command | does |
|---|---|
| `python -m app init` | create the live database |
| `python -m app collect --minutes 2` | collect new edits for some minutes |
| `python -m app score` | score everything without a score that was received after the models became available |
| `python -m app serve` | page and scorer without the collector |
| `python -m app build-models` | make `app/model_files/live_models.joblib` from `data/analysis` |
| `python -m app build-supervised` | make `app/model_files/supervised_models.joblib` from the frozen supervised models in `data/analysis` |
| `python -m app build-supervised-results` | make `app/history_files/supervised.json` (daily numbers of the supervised tests) from `data/analysis` |
| `python -m app set-password` | set the one account that the page asks for (password stored as a hash in `data/live/login.json`) |
| `python -m app build-history` | make `app/history_files/history.json` from `data/analysis` and the assessed database (read-only, hash checked) |

Pages: `/` live edits (titles of the edits of the last seconds around a globe drawn for this project, edits per minute of
the last hour per wiki; the page asks `/api/recent` every 3 s and `/api/pulse` every 15 s), `/queue` review queue, `/edit/<wiki>/<rev_id>` one edit with its warning signs and the judgement form, `/monitor`
collection monitor with live charts (its part `/monitor/live` is reloaded by the page every minute), `/results` model check on historical days (works without any live data). JSON: `/api/queue?wiki=ruwiki&method=baseline&hours=24`, `/api/status`, `/api/recent?since=<unix seconds>` (at most the
last 10 minutes and 300 edits: wiki, revision, title, receipt time, size change, new page, bot; no account),
`/api/pulse` (human and bot edits per closed minute of the last 60, per wiki, and whether the collector runs),
`/api/history?wiki=enwiki&method=baseline&day=2026-11-09`.

## Supervised models in the live application

The frozen supervised models of issue #25 (`docs/supervised_protocol.md`, `docs/supervised_freeze_record.md`) are
shipped as `app/model_files/supervised_models.joblib`, with their record. If the file is there, the application loads
it next to the Q2 bundle and scores every new edit with logistic regression and gradient boosting too; the review queue
offers them as two more orders. Without the file it runs with the Q2 methods only.

- The file holds exactly the frozen models: `build-supervised` refuses a models file whose SHA256 is not the one in the
  freeze record, and loading refuses a file compared against other Q2 models than the bundle holds.
- Each has its own model version (`live-<wiki>-<method>-<first 12 hex digits of its file>`) and row in `models`, with
  its own `available_at`: the later of the freeze record's availability and the making of the file. Edits received
  before it are never scored with these methods, so no stored score uses a model that did not exist at receipt.
- The default order of the queue stays the threshold baseline.
- The supervised main test (live days 3-6 December 2026) replays its scores on a copy of the database with the frozen
  code, so the scores stored here are not its evidence; it reports their agreement per model version.
- `/results` has a part "Models trained on the outcome" with the daily shares and the summaries of the supervised
  tests, from `app/history_files/supervised.json` (counts and shares only, no edit): 15-18 November, marked as a second
  use, and the live days 3-6 December once read. Until then the page says the live test is not read yet. Without the
  file, or with a damaged one, the part is left out and the rest of the page works. The same file draws
  `docs/figures/supervised_daily.png` (`python -m analysis.supervised_figure`, on the Mac; not part of `make reproduce`).
- After the live test: `python -m app build-supervised-results`, `python -m analysis.supervised_figure`, commit both
  files, then deploy as in `deploy/APP_MIGRATION.md`.

## Test specification

| | |
|---|---|
| Purpose | a new edit is collected, stored once, scored at receipt and appears in the review queue |
| Input | the live EventStreams feed (manual test); synthetic events (automated tests, no network) |
| Automated | `python -m pytest app wikimon analysis` |
| Manual | 1. `python -m app run`; 2. open `/`: titles appear around the globe and the charts fill; 3. `/queue` after a minute: new edits appear, reload adds more; 4. open one, store a judgement; 5. `/monitor` shows the counts, the delay and the session |
| Accepted if | the edit count and the queue grow between two reloads; every stored non-bot edit gets one score per method; the judgement is shown in the queue; nothing is written to `edit_labels` by a judgement |
| Failure cases | repeated event, invalid event, lost connection, bad edit in a batch, second collector, missing or wrong key, missing, wrong or closed database, missing, damaged or mismatched models, busy port, invalid query or form, interrupted initialisation, scorer or collector failure |

Result on 2026-11-25 (Mac, live feed): after 75 s 158 edits (150 enwiki, 8 ruwiki) were stored, the queues held 71 and
7 scored edits; 30 s later 97 and 9. The mean delay from receipt to score was 2.8 s (enwiki) and 4.0 s (ruwiki), at
most 7.1 s. A second collector on the same database was refused. `kill` closed the collector session (`stopped`) in
about 2 s and left no process running; 106 of 110 non-bot edits had all three scores, the last four had arrived in the
seconds before the stop and are scored at the next start. Automated tests: 68 of the application pass.
Volume test on synthetic data (400,000 edits of one wiki in 3 days): 30 ms per edit at 1.2 arriving edits/s.

## Choices

* **Default score is the baseline.** On the test days its mean precision@100 was 0.557 (enwiki) and 0.233 (ruwiki),
  Isolation Forest 0.492 and 0.131, LOF 0.149 and 0.048 (`docs/test_results.md`, also for the verdict rule and the
  seeds). On the validation days neither Isolation Forest nor LOF was better than it
  (precision@100, baseline / Isolation Forest / LOF: enwiki 0.612 / 0.390 / 0.191, ruwiki 0.291 / 0.127 / 0.038;
  validation, not a test result); both can be selected for comparison. The baseline has only six values, so edits with equal
  scores are ordered newest first.
* **No future information.** Features come from `analysis.features.as_of`. A stored score is never changed.
* **Disturbed windows are unknown** (live only, added on 26 November 2026, after the Q2 test). Window features count
  edits by receipt time, so a collector outage leaves empty windows and its replay puts hours of edits into a few
  minutes: values the models never saw, which filled both anomaly queues with the edits around one restart. A 15-minute
  window counts as disturbed when, as known at receipt, recorded collector downtime covers more than 90 s of it, no
  edit of any wiki was received in it (an outage within a session, such as sleep, leaves no downtime record), or more
  than half of its edits without the bot flag were received over 10 minutes late. If one of the four closed windows is
  disturbed, all window features are unknown; if more than 10 % of the 96 windows of the norm are, the deviation alone
  is. The anomaly detectors use the training median for an unknown value, as for windows before the collection start;
  the baseline uses no window feature (`app/scoring.py`, `live_features`). Stored scores are not recomputed: the edit
  page says when an edit was scored before the rule (`collection_meta` key `disturbed_window_rule_since`), and the
  edits around the 26 November restart keep their old scores until they leave the 24-hour queue. A catch-up with
  delays under 10 minutes is not detected; such stream lags also occurred in the training data. The frozen Q2
  features and test results do not change.
* **Wikis are separate**: own models, own queue.
* **Bots** known at receipt are stored but not scored.
* **Judgements** go to `patroller_judgements` only; they are not labels and never reach the models.
* **Model availability.** `models.available_at` is the later of the last validation label used to choose the settings
  and the moment the file was made. Edits received before it are never scored, so a replacement file does not rescore
  the past. The queue shows the scores of the current file only. `models.fitted_at` is the time of the Q2 draft. The file was
  made from the draft of 2026-11-25; the freeze kept the identical models (`q2_models_file_sha256`), so only its record
  changed to `frozen`.
* **Deviation from the plan:** the plan says `scored_at = t_r`. Here `scored_at` is the real time, a few seconds later;
  the features are still those dated before `t_r`.
* **Judgement before outcome.** The tag outcome of an edit is shown only after this session has judged it. Only edits
  of the queue can be judged.
* **One collector per database**, guarded by a lock that ends with the process. It covers `app run` and
  `app collect`; do not start `python -m wikimon` on the live database.
* **The assessed database is never used.** The application accepts only an open database whose dataset is
  `smoke_test` (the collector's name for a non-assessed one); others are refused after a read-only look.

* **Live monitor charts** (`app/live_charts.py`), recomputed from the live database at every request, each wiki apart:
  human and bot edits per closed 15-minute window of the last 24 h (bot: the event's flag or the bot group; the open
  window is left out; ▼ marks the last hour when the burst check fires); edits of each method's current queue by hour
  of receipt against the same 100 spread like all scored edits; delay from receipt to the baseline score per hour; the
  account categories of human edits of the last 24 h; label states by UTC day of receipt over 14 days, with `unknown`
  and "not checked yet" kept apart. They describe the collection and the queue, not model quality: the frozen results
  are only on `/results` and never recomputed. On the real data volume (one day of enwiki, 14 days of labels) the
  slowest query takes about 1 s.
* **Model check.** `/results` shows how the frozen models ranked days they had never seen: 9-14 November (additional
  check, decided after the test was read) and 15-18 November (test), never combined. The file is made only from rankings
  and outcomes that equal the recorded ones; building refuses otherwise. It opens on the first unseen day and the baseline,
  fixed in `docs/unseen_days_protocol.md`. It holds no editor name, identifier or comment; titles of edits with an unknown
  outcome (mostly deleted pages) are left out. It is not anonymous: a revision number leads to its editor on Wikipedia, and
  a page deleted after the label check keeps its title. The assessed database is opened read-only, and only to build the file.
* **Pages** use one stylesheet and two small scripts from `app/static` (no external resource). `tips.js` shows
  tooltips; their content is also in the page (table, labels for screen readers) and everything works without it.
  `live.js` reloads the live part of the monitor every 60 s while the tab is visible, can be paused, and inserts the
  returned HTML as nodes without running scripts; without it the page is reloaded by hand. A missing
  or damaged history file switches this page off, not the application. Light and dark follow the system.

## Limitations

* The models were frozen on 2026-11-25 and tested once on 15-18 November; they are not updated (`docs/test_results.md`).
* Cold start: a new database has no history. Window features need 1 h (deviation 25 h), editor history 7 days, earlier
  tag shares 48 h. Until then most editors look new and scores are less reliable; the queue shows a warning.
* They were trained on 23 Oct - 1 Nov 2026.
* A score is stored a few seconds after receipt. An account check or label dated before receipt but committed after
  scoring is not seen by the score. This can only concern an editor's later edits within those seconds. The edit page
  recomputes the features and could then differ from the stored score.
* An edit without a new length (allowed by the stream) makes the editor's next-day summary undefined; those later edits
  stay unscored and are counted on the monitor. None was seen in live runs.
* The editor category in the queue is today's, and an account that turns out to be a bot after receipt stays in the
  queue: eligibility is decided at receipt.
* A replay also outruns the account checks: on 26 November 43 % (English) and 54 % (Russian) of the replayed human
  edits were received while their account was still `pending`, against 11-13 % of the edits received on time that
  day, often with
  several earlier edits of the same account in the last 24 h. That combination is rare in normal running, so the anomaly
  detectors still rank replayed edits of new accounts high (Russian LOF: 73 of its 100 after the window fix). The
  category cannot be filled in from a later check without using information from after receipt, so this is left as it
  is. Separately, LOF can fill its queue with one very active account (English, 26 November: all 100 from one account
  with about 2,200 edits in 24 h); this is the model, not the collection.
* After the collector was off, replayed edits arrive together and would look like a burst. Bursts are therefore shown
  only if the collector ran for at least 95 % of the last 25 h and at least 95 % of the windows hold edits; a shorter
  outage can still show a false one. The history warning counts session time, so sleep of the computer within a session
  is counted as collected.
* If the stream stalls right after an edit was stored, the collector may hold the database for up to 20 s; a judgement
  then waits or is refused with an error and can be repeated.
* Stopping waits for the next stream event (at most 20 s on a silent stream) and for the collector's last API answers,
  up to about two minutes when Wikimedia asks it to slow down. Further Ctrl+C are ignored meanwhile.
* The queue shows the latest judgement of any session, so that nobody reviews an edit twice; it may influence others.
* With `run`, edits older than 24 h that were never scored stay unscored; `python -m app score` does them.
* Flask's development server, bound to 127.0.0.1, and with `--host ADDRESS` also to one private network address. A
  network address needs the account (`set-password`) and HTTPS (`data/live/tls.crt`, `tls.key`; made by
  `deploy/setup_lan.sh`, self-signed); once an account is set, every page except the sign-in needs it, also on
  127.0.0.1. One account only. A wrong attempt is counted before the password hash is computed, and at most two
  hashes run at once: five wrong passwords from one address lock it out for 15 minutes, twenty from all network
  addresses close the sign-in to the network for 15 minutes (not to 127.0.0.1, the SSH tunnel; collection goes on). A sign-in lasts 14 days from signing in and survives a
  restart (`data/live/session.key`); signing out ends every sign-in made before it, also copied cookies. TLS
  handshakes happen in the connection's thread and every read times out after 30 s, so a silent connection cannot
  stop the page. Only 127.0.0.1 must be bound at start; a network address that cannot be bound is tried again every
  30 s. Still Werkzeug's development server: meant for one person on a local network behind the firewall; the SSH
  tunnel stays the safest way in. A judgement still carries a random session identifier, not the account.
* Page titles and account categories are public Wikipedia data; user names are stored only as HMAC pseudonyms.
