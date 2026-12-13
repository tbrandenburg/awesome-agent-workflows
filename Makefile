DAGU ?= dagu
DAGU_FLAGS ?=
PYTHON ?= python3
WORKFLOW ?= workflows/latest-issue-resolution.yml

.PHONY: run validate

run:
	$(DAGU) start $(DAGU_FLAGS) "$(WORKFLOW)"

validate:
	$(PYTHON) scripts/validate_workflows.py $(DAGU) validate $(DAGU_FLAGS)
