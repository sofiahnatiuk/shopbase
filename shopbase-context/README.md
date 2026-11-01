# ShopBase

A small, realistic online store for physical products, built with Django and PostgreSQL.
It is a non-commercial, single-developer project that demonstrates Python backend skills:
modular architecture, transactional stock handling, a simulated payment flow, raw SQL and
SQLAlchemy reporting, tests, Docker and English/Ukrainian i18n.

Project rules and confirmed architectural decisions are in [`CLAUDE.md`](CLAUDE.md).
Progress against the 25 technical competencies is tracked in
[`docs/evaluation-checklist.md`](docs/evaluation-checklist.md).

<!-- The documentation site's home page includes the README from here to the end. -->
<!-- --8<-- [start:site] -->
## Status

Foundation (Step 2) plus accounts (Steps 3.1 and 3.2): customer registration, login, logout, an
account page, an editable customer profile (phone number, preferred language, timezone) and an
address book with one default address. Emails are case-insensitive (enforced by a database
constraint). Phone numbers and street lines are encrypted in the database. Dates and times are
shown in each customer's own timezone. The catalog has a category tree and products with
images, full-text search (PostgreSQL), filters by category and price, sorting and pagination.
Uploaded images are checked, stripped of metadata and stored as WebP. The storefront is styled
with plain CSS (`static/css/main.css`, layout rules in `docs/layout.md`); `/` redirects to the
product list. Inventory tracks stock with a movement ledger, holds stock for checkouts with
reservations that expire after 30 minutes, and shows stock status on the product pages. Logged-in customers have a cart (stock is
checked when adding) and can place orders with coupons; placing an order reserves the stock for
30 minutes while they pay. Payment uses test gateways only (a card and a wallet, outcome chosen
in test mode): no real provider and no card data. A declined payment can be retried while the
stock is reserved; a payment that arrives too late is refunded.
Staff fulfil orders in the admin (pack, ship with a tracking number, mark delivered, or cancel a
paid order with an automatic refund) and see sales and stock reports, controlled by the `orders.fulfil_order` and
`orders.cancel_paid_order` permissions; customers see the shipment status and tracking number. The
remaining shop features are added one at a time.

| URL | Purpose |
|---|---|
| `/accounts/register/` | Create an account (logs you in) |
| `/accounts/login/` | Log in with email and password |
| `/accounts/logout/` | Log out (POST only; the header button does this) |
| `/accounts/` | Your account page (login required) |
| `/accounts/profile/` | Edit phone number, language and timezone (login required) |
| `/accounts/addresses/add/` | Add a delivery address; edit, delete and make-default are linked from the account page |
| `/products/` | Product list: search (`q`), `category`, `min_price`, `max_price`, `sort`, `page` |
| `/products/<slug>/` | Product page (add to cart when logged in) |
| `/cart/` | The customer's cart: change quantities, remove products (login required) |
| `/checkout/` | Choose an address, apply a coupon, place the order (stock is reserved; payment comes in Step 3.7) |
| `/orders/`, `/orders/<number>/` | The customer's orders, with status history and cancel while unpaid |
| `/health/` | Health check |
| `/admin/` | Django admin |

## Stack

Python 3.12, Django 5.2 LTS, PostgreSQL 16, psycopg 3, pydantic-settings, Argon2 password
hashing, WhiteNoise, gunicorn, pytest + pytest-django, ruff. SQLAlchemy, Pydantic schemas
and the rest of the stack arrive with the features that need them.

## Quick start with Docker

1. Create a lock file for the dependencies (once; see [Updating dependencies](#updating-dependencies)).
2. Configure the environment:
   ```bash
   cp .env.example .env
   # edit .env: set SECRET_KEY, FIELD_ENCRYPTION_KEYS and POSTGRES_PASSWORD
   ```
3. Start the stack:
   ```bash
   docker compose up --build
   ```
   The app runs on <http://localhost:8000>; `GET /health/` reports database connectivity and
   the admin is at `/admin/`.
4. Create an admin user:
   ```bash
   docker compose exec web python manage.py createsuperuser
   ```

## Local development without Docker for Django

Run only PostgreSQL in Docker and Django in a virtualenv:

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install --require-hashes -r requirements/dev.txt
cp .env.example .env            # POSTGRES_HOST=localhost is already the default
docker compose up -d db
python manage.py migrate
python manage.py runserver
```

## Running the tests

Tests use PostgreSQL (row-level locking and transactions matter later), so the database
must be running with the credentials from `.env`:

```bash
docker compose up -d db
pytest
```

Inside Docker: `docker compose run --rm web pytest`.

## Checks

Every change must pass one script, which runs static analysis first and the tests last, and
stops at the first failure:

```bash
docker compose run --rm web sh scripts/check.sh
```

| Step | Tool | What it catches |
|---|---|---|
| Lint | ruff | Likely bugs, SQL built from strings, hard-coded secrets, naive datetimes, f-strings in log calls, `print()`, overly complex functions, Django and pytest conventions |
| Format | ruff format | Formatting differences |
| Types | mypy + django-stubs + Pydantic plugin | Type errors, also inside unannotated functions; understands models, querysets and Pydantic models |
| Migrations | `makemigrations --check` | Model changes without a migration |
| Dependencies | pip-audit | Known vulnerabilities in the pinned versions of `requirements/*.txt` (needs network) |
| Tests | pytest | Includes Django's `check --deploy` on the production settings and the architecture rules |

Rule choices and their reasons are in `pyproject.toml`. GitHub runs the same script on every push
to `main` and every pull request (`.github/workflows/checks.yml`).

Stock consistency check (exits with an error if stock and its ledger disagree):
`docker compose run --rm web python manage.py check_stock_ledger`

Cancel unpaid orders whose reservation ran out (the production stack's `scheduler` service
runs it every 5 minutes):
`docker compose run --rm web python manage.py release_expired_reservations`

Retry refunds that failed because the gateway was down (also run by the scheduler; staff can
use "Retry refund" on the order's admin page):
`docker compose run --rm web python manage.py retry_refunds`

## Demo data

`demo/` holds a small catalog for showing the shop: 14 categories (tea, coffee, gear, sweets and
their subcategories) and 42 products with stock, including out-of-stock and low-stock items, one
inactive product and two Ukrainian names. The categories load as a fixture (the importer only
uses existing categories); the products go through the normal product import:

```bash
docker compose exec web python manage.py loaddata demo/categories.json
```

```bash
docker compose exec web python manage.py import_products demo/products.csv --user you@example.com
```

`--user` is optional (any staff email). Running the import again changes nothing: rows match by
SKU, so it reports them as unchanged. The fixture uses category ids 101-114; load it into a
database whose categories do not already use those ids.

## Product imports

Staff with the `imports.run_import` permission upload a file in the admin under **Imports →
Product imports → Add**. It runs straight away (up to 5 MB / 20,000 rows) and the job page shows
the counts and every failed row, which can be downloaded as a CSV to fix the original file. Bigger
files go through the command (the job appears in the admin as well):

```bash
docker compose run --rm web python manage.py import_products path/to/products.csv --dry-run
```

Formats: CSV (comma or semicolon, UTF-8, Excel's byte-order mark is fine) or JSON Lines (one object
per line). Columns: `sku` (required), `name`, `description`, `price` (dot decimal, e.g. `12.50`),
`category` (an existing category's slug), `is_active` (`yes/no`, `true/false`, `1/0`), `on_hand`
(the counted stock level). A new SKU needs name, price and category; for an existing SKU, empty
cells leave the field unchanged. Each row succeeds or fails on its own; a dry run reports exactly
what a real run would, and saves nothing. Examples: `docs/imports/products-example.csv` and
`docs/imports/products-example.jsonl` (they expect a category with the slug `tea`).

## Reports

Staff with the `reports.view_reports` permission find a **Reports** link in the admin header
(`/staff/reports/`): daily sales (orders, revenue after discounts, discounts given, average order),
top products and low stock, each downloadable as CSV. A day is a day in the viewer's own timezone
(from their profile). Only paid, shipped and delivered orders count as sales.

Reports read the database through a SQLAlchemy Core engine whose connections PostgreSQL keeps
read-only. For production, a separate PostgreSQL user with only `SELECT` rights on the reporting
views would be stronger still; the engine takes its connection details from `DATABASES`, so that
would be a second database alias.

## Customer emails

Customers get an email when an order is placed (with the time to pay by), paid, shipped (with the
tracking number) and cancelled (with the reason, and whether the payment is refunded). Emails are
written in the customer's language and timezone and link to the order page at `SITE_URL`. They
never contain the street address.

In development emails are printed in the `web` container's log (`docker compose logs web`); tests
keep them in memory. Production sends them by SMTP (see the `EMAIL_*` variables below). Sending
happens right after the order change is saved; if the mail server fails, the order change stands
and the error is logged.

## Languages

The shop speaks English and Ukrainian. A visitor sees the language chosen with the switcher at
the bottom of every page (kept in a cookie for a year), otherwise their browser's language. A
customer's preferred language is part of their profile: it is applied at login, and the switcher
updates it. Product names and descriptions are not translated.

To update the translations after changing or adding text, run in the dev container:

```bash
docker compose run --rm web python manage.py makemessages -l uk --no-location --no-obsolete -i "tests/*" -i "venv/*" -i "staticfiles/*" -i "media/*" -i "shopbase-context/*" -i "docs/*" -i "site/*"
```

Translate the new entries in `locale/uk/LC_MESSAGES/django.po` (remove any `#, fuzzy` mark after
checking the text), then compile:

```bash
docker compose run --rm web python manage.py compilemessages -l uk --ignore venv
```

Commit both files. The tests fail if a message is untranslated or the `.mo` file is out of date.

## Configuration

All environment-specific values are read and validated by `config/settings/env.py`
(pydantic-settings). Real environment variables override values in `.env`. A missing or invalid
value stops start-up with a message naming the variable.

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `SECRET_KEY` | yes | | Django secret key |
| `FIELD_ENCRYPTION_KEYS` | yes | | Comma-separated Fernet keys for encrypted columns; see below |
| `POSTGRES_PASSWORD` | yes | | Database password |
| `ALLOWED_HOSTS` | prod | localhost names in dev | Comma-separated host names |
| `CSRF_TRUSTED_ORIGINS` | no | empty | Comma-separated origins, e.g. `https://shop.example.com` |
| `LOG_LEVEL` | no | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` |
| `POSTGRES_DB` / `POSTGRES_USER` | no | `shopbase` | Database name and user |
| `POSTGRES_HOST` / `POSTGRES_PORT` | no | `localhost` / `5432` | Database address (Compose sets host `db`) |
| `SHOP_CURRENCY` | no | `USD` | The single shop currency (ISO 4217, upper case) |
| `MEDIA_ROOT` | no | `./media` | Where uploaded files are stored |
| `SITE_URL` | prod | `http://localhost:8000` | The shop's public address, for links in emails; prod refuses a localhost value |
| `EMAIL_HOST` / `EMAIL_PORT` | prod | `localhost` / `25` | SMTP server for customer emails |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | no | empty | SMTP login |
| `EMAIL_USE_TLS` | no | `false` | Use STARTTLS |
| `DEFAULT_FROM_EMAIL` | no | `ShopBase <shop@localhost>` | Sender of customer emails |
| `SECURE_SSL_REDIRECT` | prod | `true` | Redirect HTTP to HTTPS |
| `TRUST_FORWARDED_PROTO` | prod | `false` | Trust `X-Forwarded-Proto` from a reverse proxy |

### Encryption keys

Phone numbers and address street lines are stored encrypted with
[Fernet](https://cryptography.io/en/latest/fernet/). Generate a key with:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

The first key in `FIELD_ENCRYPTION_KEYS` encrypts and every key decrypts. To rotate, put a new key
first and keep the old one after it; a row moves to the new key the next time it is saved. Remove
an old key only when no row uses it any more. **Back up the keys: without them the encrypted data
cannot be read.** Tests generate a throw-away key, so no key is ever committed.

The countries the shop delivers to are a business setting, not an environment variable:
`SHOP_SHIPPING_COUNTRIES` in `config/settings/base.py` (currently Ukraine and Poland). Changing
the list needs a new migration, because the address model uses it for its country choices.

Settings modules (`DJANGO_SETTINGS_MODULE`): `config.settings.dev` (default for `manage.py`),
`config.settings.test` (pytest), `config.settings.prod` (default for WSGI/ASGI; refuses to start
with a development secret key or empty `ALLOWED_HOSTS`).

### Logs

Logs go to stdout, one line per record, with the request ID in brackets. Every response has an
`X-Request-ID` header with the same ID, so a customer's error report can be matched to its log
lines. A reverse proxy may send its own `X-Request-ID` (1-64 letters, digits, `.`, `_`, `-`); it
is then reused. Passwords, secrets, cookies, phone numbers and street lines are masked in log
lines and tracebacks, and emails are shortened to `j***@example.com`.

## Documentation site

The architecture, the evaluation checklist and an API reference generated from the docstrings
form a small documentation site. It is built by [Zensical](https://zensical.org) (the successor of
Material for MkDocs) with mkdocstrings, from `mkdocs.yml` and the `docs/` folder, in its own small
Docker image. To read it at http://localhost:8001 (rebuilt as you edit):

```bash
docker compose --profile docs up docs
```

To check it the way verification does (fails on any warning):

```bash
docker compose --profile docs run --rm docs zensical build --strict --clean
```

The output also must not contain `griffe:` lines (docstrings the tool could not read). The API
pages list modules in `docs/reference/*.md`; `tests/unit/test_docs_reference.py` fails if a listed
module disappears or a new `services`, `selectors` or `schemas` module is not listed.

## Updating dependencies

Direct dependencies are listed in `requirements/base.in` and `requirements/dev.in` (the
documentation tools separately in `requirements/docs.in`). The `.txt`
files are fully pinned lock files with hashes, generated with
[uv](https://docs.astral.sh/uv/) (pip-tools works the same way). Compile `base` first, because
`dev` is constrained to its versions:

```bash
uv pip compile requirements/base.in --universal --generate-hashes --python-version 3.12 -o requirements/base.txt
uv pip compile requirements/dev.in --universal --generate-hashes --python-version 3.12 --constraint requirements/base.txt -o requirements/dev.txt
uv pip compile requirements/docs.in --universal --generate-hashes --python-version 3.12 -o requirements/docs.txt
```

`--universal` makes one lock file that works on Windows, macOS and Linux, which matters because the
Docker image installs on Linux. Each command is a single line so it also pastes into PowerShell.
Commit the `.txt` files. To upgrade, re-run the commands with `--upgrade`.

## Project layout

```
config/          Django project: settings/{env,base,dev,test,prod}.py, urls, wsgi, asgi
apps/            Business apps (modular monolith): common, accounts, catalog; the rest are added per feature
templates/ static/ locale/uk/       Frontend and translations
tests/           unit/, integration/, functional/, fakes/
docs/            Documentation: evaluation checklist, layout system (layout.md)
requirements/    *.in (direct dependencies) and compiled, hashed *.txt
```

`infrastructure/` (SQLAlchemy engine, mock payment gateways, file storage) is created together
with the first feature that uses it. The intended dependency direction between apps is
described in `CLAUDE.md`.

## Running in production

The `prod` image (`docker build --target prod -t shopbase .`) runs gunicorn as a non-root user,
with static files collected and served by WhiteNoise. `compose.prod.yml` runs it the way it is
meant to run: behind nginx, which ends TLS, redirects plain HTTP to HTTPS, serves product images
from the media volume and passes a request ID to the app. Uploaded import files are never served.
The stack has its own volumes, so it does not touch your development data.

To try it on your machine at https://shop.localhost:8443 (browsers send `*.localhost` to your own
computer):

1. Copy `.env.prod.example` to `.env.prod` (git-ignored) and replace every `change-me` (the file
   says how to generate each value).
2. Make a self-signed certificate in `deploy/certs/` (git-ignored); on a server, put the real
   `fullchain.pem` and `privkey.pem` there instead:

   ```bash
   docker run --rm -v "${PWD}/deploy/certs:/certs" alpine:3.24 sh -c "apk add --no-cache openssl && openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj /CN=shop.localhost -addext subjectAltName=DNS:shop.localhost -keyout /certs/privkey.pem -out /certs/fullchain.pem"
   ```

3. Build, migrate (a one-off step, never automatic), create a staff account and start:

   ```bash
   docker compose --env-file .env.prod -f compose.prod.yml build
   ```

   ```bash
   docker compose --env-file .env.prod -f compose.prod.yml run --rm app python manage.py migrate
   ```

   ```bash
   docker compose --env-file .env.prod -f compose.prod.yml run --rm app python manage.py createsuperuser
   ```

   ```bash
   docker compose --env-file .env.prod -f compose.prod.yml up -d
   ```

4. Open https://shop.localhost:8443 and accept the browser's warning about the self-signed
   certificate. `docker compose --env-file .env.prod -f compose.prod.yml logs` shows nginx's access
   log and Django's log; the `rid=` / `[...]` request IDs match.

A `scheduler` service runs `release_expired_reservations` and `retry_refunds` every 5
minutes. Stop with `... down` (data kept) or `... down -v` (data deleted). Without a reachable SMTP server
(`EMAIL_*` in `.env.prod`) order emails fail; that is logged and orders work normally.
<!-- --8<-- [end:site] -->
