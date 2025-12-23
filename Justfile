# Default command
default: up

# Start services
up:
    docker compose up -d --build

# Stop services
down:
    docker compose down

# View logs
logs:
    docker compose logs -f app

# Rebuild and restart
restart:
    docker compose down
    docker compose up -d --build

# Shell into app container
shell:
    docker compose exec app bash

# View postgres logs
db-logs:
    docker compose logs -f postgres
