PY ?= python

.PHONY: test docker-build docker-run db-upgrade

test:
	$(PY) -m pytest

docker-build:
	docker build -t invest2 .

docker-run:
	docker run --env-file .env -p 8000:8000 invest2

db-upgrade:
	alembic upgrade head
