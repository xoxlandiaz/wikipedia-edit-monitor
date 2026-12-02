"""Settings of the live application. It never uses the assessed database or its key."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIVE_DB = ROOT / "data" / "live" / "live.sqlite"
KEY_FILE = ROOT / "data" / "live" / "hmac.key"          # created on first use, git-ignored
# Sign-in, needed when the page listens on a network address (python -m app set-password; deploy/setup_lan.sh)
LOGIN_FILE = ROOT / "data" / "live" / "login.json"     # the account: user name and password hash
SESSION_KEY_FILE = ROOT / "data" / "live" / "session.key"
TLS_CERT = ROOT / "data" / "live" / "tls.crt"
TLS_KEY = ROOT / "data" / "live" / "tls.key"
SESSION_DAYS = 14                                       # a sign-in lasts this long
BUNDLE = Path(__file__).resolve().parent / "model_files" / "live_models.joblib"
# Supervised models (issue #25), frozen 2026-12-01; optional: without the file the application uses the Q2 models only
SUPERVISED_BUNDLE = Path(__file__).resolve().parent / "model_files" / "supervised_models.joblib"
HISTORY = Path(__file__).resolve().parent / "history_files" / "history.json"
DATASET = "smoke_test"                                  # the collector's name for a non-assessed database
CONTACT = "UDE5014CM student project (Wikipedia Edit Behaviour Monitor)"

METHODS = ("baseline", "iforest", "lof")                # the frozen Q2 methods; the default is the baseline
SUPERVISED = ("logistic", "boosting")                   # scored too when the supervised file is present
WIKIS = ("enwiki", "ruwiki")
JUDGEMENTS = ("harmful", "not_harmful", "unsure")
MAX_HOURS = 168
QUEUE_SIZE = 100                                        # the review budget of the plan
STREAM_TIMEOUT_S = 20                                   # the stream is never silent this long: reconnect, and stop
SCORE_EVERY_S = 5
SCORE_BATCH = 500
PENDING_HOURS = 24                                      # the running scorer looks back this far
BURST_RATIO = 2.0                                       # edits in the closed hour against the recent norm
HISTORY_HOURS = 168                                     # longest history a feature uses
MIN_COVERAGE = 0.95                                     # share of a period the collector must have been running
STALE_S = 300                                           # no heartbeat for this long: collector looks stopped
RECENT_S = 600                                          # the home page asks for edits of at most the last 10 minutes
RECENT_LIMIT = 300                                      # and at most this many per request
HOME_POLL_S = 3                                         # the home page asks for new edits this often
HOME_CHARTS_S = 15                                      # and for the charts of edits per minute this often
HOME_START_S = 60                                       # on opening, it shows the edits of the last minute
PULSE_MINUTES = 60                                      # closed minutes in the home page charts
TOTALS_S = 300                                          # all-time totals of the reloaded monitor part are recomputed at most this often
# Window features of a receipt window disturbed by collection (live only, added 2026-11-26 after the Q2 test):
DOWNTIME_TOLERANCE_S = 90                               # more recorded collector downtime than this in the window,
                                                        # or no edit received in it at all
CATCH_UP_SHARE = 0.5                                    # or more than this share of its edits received late (replay)
NORM_DISTURBED_SHARE = 0.1                              # the deviation is unknown above this share of disturbed norm windows
