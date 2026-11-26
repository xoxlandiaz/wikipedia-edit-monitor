"""Settings of the live application. It never uses the assessed database or its key."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIVE_DB = ROOT / "data" / "live" / "live.sqlite"
KEY_FILE = ROOT / "data" / "live" / "hmac.key"          # created on first use, git-ignored
BUNDLE = Path(__file__).resolve().parent / "model_files" / "live_models.joblib"
HISTORY = Path(__file__).resolve().parent / "history_files" / "history.json"
DATASET = "smoke_test"                                  # the collector's name for a non-assessed database
CONTACT = "UDE5014CM student project (Wikipedia Edit Behaviour Monitor)"

METHODS = ("baseline", "iforest", "lof")                # the default is the best method on validation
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
TOTALS_S = 300                                          # all-time totals of the reloaded monitor part are recomputed at most this often
# Window features of a receipt window disturbed by collection (live only, added 2026-11-26 after the Q2 test):
DOWNTIME_TOLERANCE_S = 90                               # more recorded collector downtime than this in the window,
                                                        # or no edit received in it at all
CATCH_UP_SHARE = 0.5                                    # or more than this share of its edits received late (replay)
NORM_DISTURBED_SHARE = 0.1                              # the deviation is unknown above this share of disturbed norm windows
