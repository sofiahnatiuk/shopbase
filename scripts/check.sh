#!/bin/sh
# Every check a change must pass, in one command (static analysis first, then the tests).
# Runs in the dev container, the same way locally and in CI (.github/workflows/checks.yml):
#
#   docker compose run --rm web sh scripts/check.sh
#
# Stops at the first failing step; the last "==>" line printed names it. The audit step
# needs network access (it asks the PyPI/OSV advisory databases).
set -eu

step() {
    printf '\n==> %s\n' "$1"
}

step "ruff: lint (style, likely bugs, security patterns, naive datetimes, logging)"
ruff check .

step "ruff: formatting"
ruff format --check .

step "mypy: types (Django and Pydantic plugins)"
mypy

step "migrations match the models"
python manage.py makemigrations --check --dry-run

step "pip-audit: known vulnerabilities in the pinned dependencies"
pip-audit --disable-pip --require-hashes --progress-spinner off \
    -r requirements/base.txt -r requirements/dev.txt -r requirements/docs.txt

step "pytest (includes the Django deployment check and the architecture rules)"
pytest -q -p no:warnings

printf '\nAll checks passed.\n'
