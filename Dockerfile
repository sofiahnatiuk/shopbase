# syntax=docker/dockerfile:1
#
# Stages:
#   base  - Python + pinned runtime dependencies (installed with hash checking)
#   dev   - base + test tooling; used by docker-compose.yml (source is bind-mounted)
#   docs  - only the documentation tools (requirements/docs.txt); the "docs" Compose service
#   prod - base + application code + collected static files, runs gunicorn as non-root
#
# Build requirements/*.txt first (see README, "Updating dependencies").

FROM python:3.12-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN useradd --create-home --uid 1000 app

COPY requirements/base.txt requirements/base.txt
RUN pip install --require-hashes -r requirements/base.txt


FROM base AS dev

# GNU gettext for makemessages/compilemessages. Only the dev image needs it: the compiled
# catalogs (.mo) are committed, so the production image does not.
RUN apt-get update \
 && apt-get install --yes --no-install-recommends gettext \
 && rm -rf /var/lib/apt/lists/*

COPY requirements/dev.txt requirements/dev.txt
RUN pip install --require-hashes -r requirements/dev.txt

COPY . .
# The media volume is mounted here. Docker copies this directory's owner into a new, empty
# volume, so uploads work for the non-root user (otherwise the volume is owned by root).
RUN mkdir -p /app/media && chown app:app /app/media
USER app
EXPOSE 8000
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]


# The documentation site. Its own small image: the docs tools read the source without
# importing it, so none of the app's dependencies are installed. Before "prod", because the
# last stage is what a plain "docker build ." produces.
FROM python:3.12-slim-bookworm AS docs

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
RUN useradd --create-home --uid 1000 app
COPY requirements/docs.txt requirements/docs.txt
RUN pip install --require-hashes -r requirements/docs.txt
USER app
EXPOSE 8001
CMD ["zensical", "serve", "--dev-addr", "0.0.0.0:8001"]


FROM base AS prod

COPY . .

# collectstatic only needs the settings to import; these values are build-time
# placeholders and are not kept as runtime configuration. The encryption key must be
# a valid Fernet key, so a throw-away one is generated for this single command.
RUN SECRET_KEY=build-time-placeholder-not-a-secret \
    POSTGRES_PASSWORD=build-time-placeholder \
    FIELD_ENCRYPTION_KEYS="$(python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')" \
    ALLOWED_HOSTS=localhost \
    SITE_URL=https://build-time-placeholder.invalid \
    DJANGO_SETTINGS_MODULE=config.settings.prod \
    python manage.py collectstatic --noinput \
 && mkdir -p /app/media \
 && chown -R app:app /app/media /app/staticfiles

USER app
EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000"]
