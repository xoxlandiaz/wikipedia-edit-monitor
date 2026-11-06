"""Fixed settings of the assessed collector (approved scope, revision 2)."""

CODE_VERSION = "0.1.0"

# Studied wikis: English and Russian Wikipedia, collected in full, separate strata.
WIKIS = {
    "enwiki": {"language": "en", "api": "https://en.wikipedia.org/w/api.php"},
    "ruwiki": {"language": "ru", "api": "https://ru.wikipedia.org/w/api.php"},
}
NAMESPACE = 0                     # article namespace only
EDIT_TYPES = ("edit", "new")      # same event types as the feasibility pilot

STREAM_URL = "https://stream.wikimedia.org/v2/stream/recentchange"
READ_TIMEOUT_S = 90               # no bytes for this long -> reconnect
RECONNECT_MIN_S = 1
RECONNECT_MAX_S = 60
GAP_THRESHOLD_S = 120             # jump in stream time that counts as missing data
COMMIT_EVERY_S = 1.0
COMMIT_EVERY_EVENTS = 500

# Revert label: tag observed at the first successful check between 48 and 54 hours.
LABEL_TAG = "mw-reverted"
LABEL_OPEN_S = 48 * 3600
LABEL_CLOSE_S = 54 * 3600
LABEL_RETRY_BACKOFF_S = (15 * 60, 45 * 60, 90 * 60)   # up to three retries
LABEL_BATCH = 50                  # revision IDs per API request
LABEL_POLL_S = 30
NETWORK_WAIT_S = 60               # network down: wait this long, no retry is spent

USER_BATCH = 50                   # user names per API request
USER_FLUSH_S = 5
USER_MAX_ATTEMPTS = 3

API_DELAY_S = 1.0                 # serial requests with a pause, per API etiquette
API_MAXLAG_S = 5
API_MAXLAG_RETRIES = 5
API_TIMEOUT_S = 30
API_THROTTLE_RETRIES = 3        # HTTP 429: wait Retry-After, then retry
API_THROTTLE_WAIT_S = 60


def user_agent(contact: str) -> str:
    """Descriptive User-Agent with contact details (Wikimedia User-Agent policy)."""
    return (f"WikipediaEditBehaviourMonitor/{CODE_VERSION} "
            f"(university data science project; contact: {contact})")
