.PHONY: run defense defense-benchmark defense-refresh defense-psql defense-test defense-bench

run: .env
	docker compose up -d --build --wait

defense:
	python3 scripts/prepare_defense.py demo

defense-benchmark:
	python3 scripts/prepare_defense.py benchmark

defense-refresh:
	python3 scripts/prepare_defense.py demo run --rm -T tools refresh

defense-psql:
	python3 scripts/prepare_defense.py demo exec db psql -U postgres -d online_cinema

defense-test:
	python3 scripts/prepare_defense.py demo run --rm -T tools test

defense-bench:
	@python3 scripts/prepare_defense.py benchmark run --rm -T tools bench --repetitions 7

.env:
	python3 scripts/init_env.py
