# Technical evaluation checklist

Status of each of the 25 competencies. An item is marked **Done** only when it is implemented
in real application functionality and covered by passing tests. **Partial** means groundwork
exists. Update this file whenever a feature step finishes.

| # | Competency | Planned location | Status | Notes |
|---|---|---|---|---|
| 1 | Docker, pinned deps | Dockerfile, compose, `requirements/` | Partial | Dockerfile, Compose, `.in` files and hashed lock files in place; dev stack verified. Prod image build still to be confirmed. |
| 2 | Raw SQL objects | `RunSQL` migrations: CHECKs, partial unique index, GIN index, reporting view | Not started | |
| 3 | Raw SQL ordering/grouping | `reports` `text()` queries; recursive CTE for category tree | Not started | |
| 4 | Iterators (`iter`, `next`, `enumerate`, `zip`, `reversed`) | import streaming, status timeline, cart-vs-stock | Not started | |
| 5 | Structure changes + migrations | reversible `RunSQL` migrations | Not started | |
| 6 | Sensitive data | Argon2, Fernet-encrypted fields, log redaction, secure cookies | Partial | Argon2 hashing, secret masking in settings, secure cookie/HSTS settings in `prod`. Registration logs the user id, never the email; passwords are `SecretStr` in the command and never echoed back by forms. Field encryption (key configuration exists) and a log-redaction filter pending. |
| 7 | CSS styling | `static/css/` | Not started | |
| 8 | Overflow handling | admin order tables, long names, sticky headers | Not started | |
| 9 | Box model | layout system documented in `docs/` | Not started | |
| 10 | Validation | forms + Pydantic + domain rules + tests | Partial | Environment validated with Pydantic. Registration is checked at three levels: form (HTTP input), Pydantic `RegistrationCommand` (typed service input), database constraint (duplicate emails). Valid and invalid cases are tested. Product, checkout and import validation pending. |
| 11 | Middleware | `RequestIdMiddleware`, `TimezoneMiddleware` | Not started | |
| 12 | Django forms | registration, address, checkout, product forms | Partial | Registration form with custom `clean()` (password match and Django password validators), email login form, admin user forms. Address, checkout and product forms pending. |
| 13 | Custom exceptions | `apps/common/exceptions.py` | Partial | `ShopBaseError` base and `EmailAlreadyRegisteredError`, raised by the registration service and handled in the view. Stock, payment and status errors pending. |
| 14 | File management | `infrastructure/storage` | Not started | |
| 15 | Date/time, timezones | `Clock`, reservation expiry, report ranges, user tz | Partial | `USE_TZ=True`, UTC storage (tested). |
| 16 | Math / Decimal | `apps/common/money.py` | Not started | |
| 17 | SQL aggregation | `reports` | Not started | |
| 18 | N+1 prevention | selectors + `assertNumQueries` tests | Not started | |
| 19 | Strategy + Factory | discount rules, payment gateways, `get_gateway()` | Not started | |
| 20 | API/tech docs | MkDocs + mkdocstrings (+ optional Ninja) | Not started | |
| 21 | SQLAlchemy engine | `infrastructure/database/engine.py` | Not started | |
| 22 | Modular structure | `apps/` namespace, dependency graph, service interfaces | Partial | `apps/` namespace with `common` and `accounts`. |
| 23 | Test isolation | fakes: gateway, clock, storage; dependency injection | Not started | `tests/fakes/` package exists; the health-check test mocks the DB connection. |
| 24 | Structured data | Pydantic import schemas, JSON/CSV, report DTOs | Not started | |
| 25 | i18n | gettext, LocaleMiddleware, `locale/{en,uk}` | Partial | `LANGUAGES`, `LOCALE_PATHS`, `locale/{en,uk}` and translatable model labels. Templates and forms mark strings for translation. No catalogs or `LocaleMiddleware` yet. |

## Verification log

Step 2 (foundation) was written in an environment that could not install dependencies, then
verified by the developer on their own machine on 2026-10-31 (reported as working).

| Check | Result |
|---|---|
| Lock files compiled (`base.txt`, `dev.txt`) | Pass |
| `docker compose up --build` starts; `GET /health/` returns 200 | Pass |
| `pytest` passes | Pass |
| `ruff check . && ruff format --check .` clean | Pass |
| `docker build --target prod .` succeeds | Not confirmed |

Step 3.1 (accounts: registration, login, logout) was written without Django available. Only the
Pydantic command tests were run (16 passed).

| Check | Result |
|---|---|
| `python manage.py makemigrations --check --dry-run` reports no changes (hand-written migration `0002` matches the model) | Pass ("No changes detected") |
| `python manage.py migrate` applies `0002_user_email_ci_unique` | Pass. Fresh database, all migrations applied; `0002` also reversed (`migrate accounts 0001`) and re-applied cleanly. SQL: `CREATE UNIQUE INDEX accounts_user_email_ci_unique ON accounts_user ((LOWER(email)))` |
| `pytest` passes (new files: `test_registration_command`, `test_registration_form`, `test_accounts_services`, `test_accounts_email_normalization`, `test_accounts_views`) | Pass after fix: 120 passed. First run: 27 failed in `test_accounts_views` (`'accounts' is not a registered namespace`) |
| `ruff check .` clean | Pass |
| `ruff format --check .` clean | Pass after fix (48 files formatted). First run: 4 files failed, all in the unused `shopbase/` package (see below) |
| Manual: register, log out, log in with a different email case, open `/accounts/` | Not run. The same flows are covered by `test_accounts_views` |

Run on 2026-10-31 by Claude inside the dev image (`docker compose run --rm web ...`, Python 3.12,
ruff 0.17.3) against the Compose `db` service (PostgreSQL 16). The local `venv/` is Python 3.9 with
Django 4.2, so it cannot run this project. A host PostgreSQL service already uses port 5432, so the
`db` container was started without its host port mapping for this run.

Fix applied: the accounts URLs were never included and the login redirects were not configured.
Added `path("accounts/", include("apps.accounts.urls"))` to `config/urls.py` and `LOGIN_URL`,
`LOGIN_REDIRECT_URL`, `LOGOUT_REDIRECT_URL` (URL names) to `config/settings/base.py`.

Second fix: deleted `shopbase/`, a leftover `django-admin startproject` package (Django 4.2) that
nothing used (`manage.py` and pytest use `config.settings`). It failed `ruff format` and contained
a hardcoded `SECRET_KEY`. After the deletion, `ruff check`, `ruff format --check`,
`makemigrations --check` and `pytest` (120 passed) were all re-run and pass.

Known test warning: WhiteNoise reports `No directory at: /app/staticfiles/`. It is harmless in
tests because `collectstatic` is not run there.
