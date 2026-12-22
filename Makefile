.PHONY: ci lock replay setup run test dashboard api docs lint
setup:
	python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/pip install --no-deps -e .
run:
	.venv/bin/python -m procure.pipeline
test:
	.venv/bin/pytest -q
lint:
	.venv/bin/ruff check . && .venv/bin/ruff format --check .
dashboard:
	.venv/bin/streamlit run dashboard/app.py
api:
	.venv/bin/uvicorn procure.api:app --reload
docs:
	cd warehouse && ../.venv/bin/dbt docs generate --profiles-dir . && ../.venv/bin/dbt docs serve --profiles-dir .
replay:
	.venv/bin/python -m procure.replay
lock:
	uv pip compile pyproject.toml --universal --python-version 3.12 -o requirements.txt
	uv pip compile pyproject.toml --extra dev -c requirements.txt --universal --python-version 3.12 -o requirements-dev.txt
# The same checks GitHub Actions runs, apart from the Docker image
ci: lint run test replay
