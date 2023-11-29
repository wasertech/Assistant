.PHONY: todo

PYTHON_FILES := $(shell find assistant -name '*.py')

test:
	@python -m unittest discover -s tests -p 'test_*.py'
	@python -m pytest tests

release:
	@python -m build
	@python -m twine upload dist/*
	@rm dist/*



TODO.md: $(PYTHON_FILES)
	@npx leasot --reporter markdown $^ > $@ || true
