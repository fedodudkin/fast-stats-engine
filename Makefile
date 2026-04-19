COMPOSE = docker compose
BACKEND_CONTAINER = faststats-backend
FRONTEND_CONTAINER = faststats-frontend
DATA_DIR = data

.PHONY: build up down logs logs-backend backend-shell frontend-shell test seed stats clean

build:
	$(COMPOSE) build

up:
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f

logs-backend:
	$(COMPOSE) logs -f $(BACKEND_CONTAINER)

backend-shell:
	$(COMPOSE) exec $(BACKEND_CONTAINER) bash

frontend-shell:
	$(COMPOSE) exec $(FRONTEND_CONTAINER) sh

test:
	docker exec $(BACKEND_CONTAINER) pytest app/tests -vv

seed:
	docker exec $(BACKEND_CONTAINER) python3 -m app.seed

stats:
	@echo "=== Data Directory Status ==="
	@ls -lh $(DATA_DIR)/ 2>/dev/null || echo "Data directory is empty or does not exist"
	@echo ""
	@echo "=== SQLite Database ==="
	@ls -lh $(DATA_DIR)/*.db 2>/dev/null || echo "No database files found"
	@echo ""
	@echo "=== Container Status ==="
	@docker ps --filter "name=faststats" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}" 2>/dev/null || echo "No running containers"

clean:
	@echo "=== Stopping containers and removing volumes ==="
	$(COMPOSE) down -v
	@echo "=== Cleaning database files ==="
	rm -f $(DATA_DIR)/*.db
	@echo "=== Cleaning uploaded files ==="
	rm -rf $(DATA_DIR)/uploads/*
	@echo "=== Cleaning pytest cache ==="
	rm -rf backend/.pytest_cache
	@echo "=== Cleaning Mojo cache ==="
	rm -rf backend/.mojo_cache
	@echo "=== Cleanup complete ==="
