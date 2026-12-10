# Sagashi justfile

default: fmt lint isort test

# Format code with ruff (replaces black)
fmt:
    uv run ruff format .

# Lint and auto-fix issues
lint:
    uv run ruff check --fix .

# Sort imports (ruff's isort implementation)
isort:
    uv run ruff check --select I --fix .

# Verify everything passes without changing files (for CI)
check:
    uv run ty check .
    uv run ruff format --check .
    uv run ruff check --extend-ignore I .
    uv run ruff check --select I .

# Run tests
test:
    uv run pytest tests -q

# Build the browser frontend (Zola) into frontend/public
frontend:
    cd frontend && zola build

# Frontend dev loop: live-reload build server on http://localhost:1111
frontend-serve:
    cd frontend && zola serve

# Start the server locally (uses .env); serves the built frontend at /
run: frontend
    uv run sagashi

# Live smoke test against a running server (start it first with `just run`)
# Optionally override the target URL: `just smoke http://host:port/mcp`
smoke URL='http://localhost:8000/mcp':
    bash scripts/smoke_test.sh {{URL}}

# Crawler verification
crawl-check:
    uv run crawl4ai-doctor
    curl -s https://www.example.com | grep -q "Example Domain"

# Sync dependencies
sync:
    uv sync --dev

# Build Docker image
docker-build:
    docker build -t sagashi:latest .

# Run Sagashi in Docker
docker-run:
    docker run -p 3000:3000 --env-file .env sagashi:latest

# Run tests in Docker
docker-test:
    docker run --rm --env-file .env sagashi:latest uv run pytest tests -q
