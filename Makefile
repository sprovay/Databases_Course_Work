.PHONY: run

run: .env
	docker compose up -d --build --wait

.env:
	python3 scripts/init_env.py
