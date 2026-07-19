# HealOps — Clinical AIOps (Detect → Decide → Verify)
.PHONY: up down build demo eval logs ps clean

up:
	cp -n .env.example .env 2>/dev/null || true
	docker compose up -d --build

down:
	docker compose down

build:
	docker compose build

demo: up
	bash scripts/wait_for_stack.sh
	python scripts/demo_one_shot.py

eval:
	python evaluation/evaluate.py
	@echo "See evaluation/results/quality_latest.json"

logs:
	docker compose logs -f pulse-detector case-board heal-brain actuator verifier error-vault

ps:
	docker compose ps

clean:
	docker compose down -v --remove-orphans
