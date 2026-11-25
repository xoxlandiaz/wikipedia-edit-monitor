"""Fixed settings of the analysis. Change them only with a documented reason."""

# Final dataset, verified 2026-11-24.
DB_ENV = "WIKIMON_DB"
DB_SHA256 = "822e5eeefae4966bc392885878684c839562431f2cf4fceeca8795f5bf6497d1"
OUTPUT_DIR = "data/analysis"          # git-ignored

WIKIS = ("enwiki", "ruwiki")          # separate strata, never pooled

DAY_S = 86400
LABEL_CLOSE_S = 54 * 3600             # end of the label window

# Live features (approved scope, section 3).
HISTORY_SHORT_S = DAY_S
HISTORY_LONG_S = 7 * DAY_S
WINDOW_S = 15 * 60
CLOSED_WINDOWS = 4                    # most recently closed windows used live
NORM_WINDOWS = 96                     # "recent norm": median of the 96 windows (24 h) before those four

LATE_RECEIPT_S = 600                  # received this long after the edit: backfilled
