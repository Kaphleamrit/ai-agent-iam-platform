#!/bin/sh
set -eu
python -m scripts.wait_database
alembic upgrade head
python -m agent_iam.seed
exec uvicorn agent_iam.main:app --host 0.0.0.0 --port 8000 --no-access-log
