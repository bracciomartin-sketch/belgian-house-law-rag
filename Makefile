.PHONY: up down logs ps test test-unit lint migrate health load index search

up:            ## build and start the whole stack
	docker compose up -d --build --wait

down:          ## stop the stack (keeps data volumes)
	docker compose down

logs:
	docker compose logs -f backend

ps:
	docker compose ps -a

test:          ## all tests, inside the backend container, against the live stack
	docker compose exec -T backend pytest -v -p no:cacheprovider

test-unit:     ## unit tests only, no services needed
	docker compose exec -T backend pytest -v -p no:cacheprovider tests/unit

lint:
	docker compose exec -T backend sh -c "ruff check --no-cache . && ruff format --no-cache --check ."

migrate:       ## re-run migrations, source registry and Qdrant setup
	docker compose run --rm init

health:
	curl -s localhost:8000/health && echo && curl -s localhost:8000/health/ready && echo

load:          ## parse corpus/ into PostgreSQL (dated article versions)
	docker compose exec -T backend python -m app.ingestion.loader

index: load    ## then chunk + embed into Qdrant (first run downloads BGE-M3, ~2.3 GB)
	docker compose exec -T backend python -m app.rag.indexer

search:        ## quick test: make search Q="huurwaarborg" J=flanders
	docker compose exec -T backend python -m app.rag.cli "$(Q)" $(if $(J),--jurisdiction $(J)) $(if $(D),--date $(D))
