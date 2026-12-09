# One command rebuilds the analysis from the committed snapshot (plan, section 11):
#
#   make setup        # virtual environment with the pinned stack (analysis and application)
#   make reproduce    # restore the snapshot, rebuild everything into $(OUT), then compare (about 15 minutes)
#   make compare      # compare an existing $(OUT) again
#
# Everything is written to $(OUT), which must not exist or be empty: the one-time steps (freeze, final test) refuse
# to run twice, and the original outputs in data/analysis are never written to. The database is opened read-only.
# Before the test outcomes are read, the reproduced freeze is checked against docs/freeze_record.md.

PYTHON ?= python3
PY ?= .venv/bin/python
DB ?= data/snapshot/wikimon.sqlite
OUT ?= data/reproduce
JOBS ?= -1
RUN = "$(PY)" -m
ON = --db "$(DB)" --out "$(OUT)"

.PHONY: setup snapshot reproduce fresh rebuild compare test verify-live-test

setup:
	$(PYTHON) -m venv .venv
	"$(PY)" -m pip install -r app/requirements.txt

snapshot: $(DB)

$(DB):
	$(PYTHON) snapshot/restore.py --out "$(DB)"

reproduce: fresh $(DB)
	$(MAKE) rebuild
	$(MAKE) compare

fresh:
	@if [ -e "$(OUT)" ] && [ ! -d "$(OUT)" ]; then echo "$(OUT) is not a folder"; exit 1; fi
	@if [ -d "$(OUT)" ] && [ -n "$$(ls -A "$(OUT)")" ]; then \
		echo "$(OUT) is not empty: choose another OUT=... or remove it"; exit 1; fi
	@if [ -d data/analysis ] && [ -d "$(OUT)" ] && [ "$$(cd "$(OUT)" && pwd -P)" = "$$(cd data/analysis && pwd -P)" ]; then \
		echo "$(OUT) holds the original outputs"; exit 1; fi

rebuild: fresh
	$(RUN) analysis audit $(ON)
	$(RUN) analysis.q1 $(ON) --jobs $(JOBS)
	$(RUN) analysis lagged $(ON)
	$(RUN) analysis features $(ON)
	$(RUN) analysis check-features $(ON) --sample 500
	$(RUN) analysis.q2 $(ON)
	$(RUN) analysis.q2 --freeze --out "$(OUT)"
	$(RUN) analysis.reproduce --out "$(OUT)" --check-freeze
	$(RUN) analysis features $(ON) --through test
	$(RUN) analysis.q2 $(ON) --final-test
	$(RUN) analysis.q1 $(ON) --final-test
	$(RUN) analysis.unseen $(ON) --features
	$(RUN) analysis.unseen $(ON) --run
	$(RUN) analysis.q3 $(ON)
	$(RUN) analysis.explore $(ON)
	$(RUN) analysis.bots $(ON)
	$(RUN) analysis.robustness --out "$(OUT)"
	$(RUN) analysis.figures --out "$(OUT)" --target "$(OUT)/figures"
	$(RUN) app build-models --analysis "$(OUT)" --target "$(OUT)/live_models.joblib"
	$(RUN) app build-history --db "$(DB)" --analysis "$(OUT)" --target "$(OUT)/history.json"

compare:
	$(RUN) analysis.reproduce --out "$(OUT)"

test:
	"$(PY)" -m pytest wikimon/tests analysis app snapshot -q -p no:cacheprovider

# The main test of the supervised models (3-6 December 2026) from its committed data and stored rankings, about 30 s
verify-live-test:
	"$(PY)" -m analysis.verify_supervised_live
