.PHONY: TODO.md todo todos test tests shell RELEASE.md release

SCRIPT_FILES := $(shell find assistant xontrib -name '*.py')

# Prefer the project virtualenv so `make test` resolves to the same
# interpreter/deps as the project (tomli_w, etc.) regardless of the active
# shell environment. Falls back to `python` if no venv is present.
ifneq ($(wildcard .venv/bin/python),)
PYTHON := .venv/bin/python
else
PYTHON := python
endif

test:
	$(PYTHON) -m pytest tests

tests:
	$(PYTHON) -m pytest tests

release:
	@python -m build || echo "Build failed: install build tools with 'pip install build'"
	@python -m twine upload dist/* || echo "Upload failed: install twine with 'pip install twine'"
	@rm dist/* || echo "Failed to remove dist files"

TODO.md: $(SCRIPT_FILES)
	@npx leasot --reporter markdown $^ > $@ || true

RELEASE.md:
	@$(PYTHON) -m assistant ./.assistant/scripts/release

shell:
	@$(PYTHON) -m assistant || true

quick-shell:
	@$(PYTHON) -m assistant -n || true