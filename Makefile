PY ?= .venv/bin/python
export HF_HUB_OFFLINE ?= 1

.PHONY: setup zk test quick reproduce formal report docker docker-quick clean-results lock-v2 e11 e12 paper2-test paper2-checks paper2-run paper2-reproduce lock-p2

setup:
	python3.12 -m venv .venv
	$(PY) -m pip install --upgrade pip
	$(PY) -m pip install -r requirements.lock
	$(PY) -m pip install --no-deps -e .
	cd zk/js && npm ci --no-audit --no-fund

zk:
	bash zk/setup.sh

test:
	$(PY) -m pytest -q tests

quick:
	MERIDIAN_QUICK=1 $(PY) -m experiments.run_all

reproduce:
	$(PY) -m experiments.run_all

lock-v2:
	$(PY) -m experiments.prereg lock-v2

e11:
	$(PY) -m experiments.run_all --only e11

e12:
	$(PY) -m experiments.e12_author_written run

# Paper 2 (After Authorization, ACM TOPS)
paper2-test:
	$(PY) -m pytest -q tests/test_bounds.py tests/test_certify.py tests/test_escrow.py tests/test_joint.py \
		tests/test_routeplan.py tests/test_scheduler2.py tests/test_certificate.py tests/test_measure_guards.py \
		tests/test_paper2_pipeline.py

paper2-checks:
	$(PY) docs/paper2/theory_checks.py

paper2-run:
	$(PY) -m experiments.paper2.run

# everything a reviewer runs: tests, theory checks, all tables and figures from archived inputs
paper2-reproduce:
	$(PY) -m pytest -q tests
	$(PY) docs/paper2/theory_checks.py
	$(PY) -m experiments.paper2.run

lock-p2:
	$(PY) -m experiments.prereg lock-p2

formal:
	$(PY) -m experiments.formal_check

report:
	$(PY) -m experiments.figures && $(PY) -m experiments.report

docker:
	docker compose run --rm meridian

docker-quick:
	docker compose run --rm meridian-quick

clean-results:
	rm -rf results/raw results/tables results/figures results/REPORT.md results/MANIFEST.sha256.json results/run_status.json
