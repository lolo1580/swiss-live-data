.PHONY: up down logs test lint type fmt

up:      ## construit et démarre cache + api + poller
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f --tail=80

test:    ## suite de tests complète dans l'image tester
	docker compose run --rm tests pytest

lint:
	docker compose run --rm tests ruff check app tests

fmt:
	docker compose run --rm tests ruff format app tests

type:
	docker compose run --rm tests mypy app
