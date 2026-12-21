.PHONY: all check ci lint format format-check mypy test update-goldens clean

all: check

check: format-check lint mypy test

ci: check

lint:
	python3 -m ruff check src tests

format-check:
	python3 -m ruff format --check src tests

format:
	python3 -m ruff format src tests

mypy:
	python3 -m mypy src tests

test:
	python3 -m pytest -v

update-goldens:
	python3 -m pytest --update-goldens

clean:
	rm -R out