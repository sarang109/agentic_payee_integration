PY ?= .venv/bin/python
export HF_HUB_OFFLINE ?= 1

.PHONY: setup zk test quick reproduce formal report docker docker-quick clean-results lock-v2 e11 e12 paper2-test paper2-checks paper2-run paper2-reproduce lock-p2 paper2-atlas paper2-closed-loop paper2-spec-vectors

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
		tests/test_paper2_pipeline.py tests/test_manifest.py tests/test_actions.py tests/test_atlas.py \
		tests/test_er12.py tests/test_anytime.py tests/test_er11.py tests/test_certificate_v2.py \
		tests/test_spec_vectors.py tests/test_protocol_reversibility.py tests/test_observers.py \
		tests/test_respond.py tests/test_stripe_adapter.py tests/test_evm_escrow.py \
		tests/test_planner_manifest.py tests/test_profiles_pooling.py tests/test_domains.py tests/test_cli.py \
		tests/test_mcp_server.py tests/test_tools.py tests/test_er13.py

paper2-checks:
	$(PY) docs/paper2/theory_checks.py

paper2-run:
	$(PY) -m experiments.paper2.run

# the Reversibility Atlas (E-R12): table and full dataset from config/atlas.yaml and the archived results
paper2-atlas:
	$(PY) -m experiments.paper2.run --only er12_atlas

# closed-loop undo trials (E-R8): only the er8_closed_loop step of the runner
paper2-closed-loop:
	$(PY) -m experiments.paper2.run --only er8_closed_loop

# certificate spec v2: regenerate the test vectors, then check them and the certificate code against them
paper2-spec-vectors:
	$(PY) scripts/gen_spec_vectors.py
	$(PY) -m pytest -q tests/test_spec_vectors.py tests/test_certificate_v2.py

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
