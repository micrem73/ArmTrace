# One command for "done": lint, then the full suite. test-fast is for the edit loop.
# The golden tests need the sources in In/ (bash In/download_185.sh In In/manifest.tsv).
.PHONY: check lint test-fast test regress eval eval-questions eval-licences

check: lint test

lint:
	python3 -m ruff check .

test-fast:
	python3 -m pytest -q tests/test_traps.py tests/test_recheck.py tests/test_table_list.py

test:
	python3 -m pytest -q tests/

# Every imported year re-extracted and compared with its dump in git, table by
# table. Slow: run it once, at the end of an import, in the background.
regress:
	python3 tools/regress.py

# The table checker against cuts whose answer is known (tests/evals/). Costs
# tokens: run it after changing the checker, the check-year skill or a
# convention, after a model change, before a new year. Not part of check.
YEAR ?= 2025
eval:
	python3 tools/eval_checker.py $(YEAR)

# Claude answering tests/evals/questions-<year>.tsv through the MCP server. Costs
# tokens: run it after changing the server, its descriptions or the model.
eval-questions:
	python3 tools/build_site.py
	python3 tools/eval_questions.py $(YEAR)

eval-licences:
	python3 tools/eval_licences.py
