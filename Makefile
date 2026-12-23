DAGU ?= dagu
DAGU_FLAGS ?=
PYTHON ?= python3
WORKFLOW ?= workflows/latest-issue-resolution.yml

.PHONY: run validate test

run:
	$(DAGU) start $(DAGU_FLAGS) "$(WORKFLOW)"

validate:
	$(PYTHON) scripts/validate_workflows.py $(DAGU) validate $(DAGU_FLAGS)

test:
	$(DAGU) test $(DAGU_FLAGS) tests
	$(PYTHON) -m unittest discover -s tests
