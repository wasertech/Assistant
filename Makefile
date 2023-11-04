.PHONY: 

test:
	@python -m unittest discover -s tests -p 'test_*.py'
	@python -m pytest tests

release:
	@python -m build
	@python -m twine upload dist/*
	@rm dist/*