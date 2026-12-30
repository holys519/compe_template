# Prefer the active environment, falling back to a versioned Python when needed.
PYTHON ?= $(shell for py in python3 python3.14 python3.13 python3.12 python3.11; do \
	$$py -B -c 'import tomllib, datetime; datetime.UTC' 2>/dev/null && { echo $$py; break; }; \
	done)
ifeq ($(strip $(PYTHON)),)
$(error Python 3.11+ required. Set PYTHON to a working interpreter)
endif

.PHONY: status propose test report init draft daily preview prepare eda demo incident

status:
	$(PYTHON) scripts/status.py

propose:
	@$(PYTHON) scripts/submission_review.py

test:
	$(PYTHON) -m unittest discover -s tests -v

report:
	$(PYTHON) scripts/report.py

init:
	$(PYTHON) scripts/harness.py init

draft:
	@$(PYTHON) scripts/harness.py draft

daily:
	$(PYTHON) scripts/harness.py daily

preview:
	$(PYTHON) scripts/harness.py daily --today

prepare:
	$(PYTHON) scripts/prepare_data.py

eda:
	$(PYTHON) scripts/prepare_data.py --eda

demo:
	$(PYTHON) scripts/demo_harness.py

incident:
	$(PYTHON) scripts/harness.py incident
