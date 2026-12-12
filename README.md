[![CI Pipeline](https://github.com/Terry-BrooksJr/the-dozens-django/actions/workflows/commit_check.yaml/badge.svg)](https://github.com/Terry-BrooksJr/the-dozens-django/actions/workflows/commit_check.yaml)
[![Codacy Badge](https://app.codacy.com/project/badge/Grade/70f7aef1a778458f8553b024aa0f80fe)](https://app.codacy.com/gh/Terry-BrooksJr/the-dozens-django/dashboard?utm_source=gh&utm_medium=referral&utm_content=&utm_campaign=Badge_grade)
[![Codacy Badge](https://app.codacy.com/project/badge/Coverage/70f7aef1a778458f8553b024aa0f80fe)](https://app.codacy.com/gh/Terry-BrooksJr/the-dozens-django/dashboard?utm_source=gh&utm_medium=referral&utm_content=&utm_campaign=Badge_coverage)
[![Better Stack Badge](https://uptime.betterstack.com/status-badges/v2/monitor/2hq41.svg)](https://uptime.betterstack.com/?utm_source=status_badge)
![Docker Image Version](https://img.shields.io/docker/v/terrybrooks/the-dozens?sort=date&style=plastic&logo=docker&logoSize=auto&label=Lastest%20Version&link=https%3A%2F%2Fhub.docker.com%2Frepository%2Fdocker%2Fterrybrooks%2Fthe-dozens%2Ftags)

# The Dozens — Django/DRF API

A playful, production‑ready REST API for “yo momma” style jokes (aka *Insults*), built with **Django 5** and **Django REST Framework**. It ships with token auth, robust filtering, schema‑first API docs (OpenAPI 3 via **drf‑spectacular**), caching, pagination, linting/type‑checking, and a container‑friendly runtime.

> TL;DR: Run `task install && task db_sync && task run:dev 8888` and hit `http://127.0.0.1:8888/api/v2.0.0/insults/`.

---

## Table of Contents

- [The Dozens — Django/DRF API](#the-dozens--djangodrf-api)
   - [Table of Contents](#table-of-contents)
   - [Demo \& Status](#demo--status)
   - [Features](#features)
   - [Architecture](#architecture)
   - [Tech Stack](#tech-stack)
   - [Getting Started](#getting-started)

      - [Prerequisites](#prerequisites)
      - [Environment](#environment)
      - [Install \& Run](#install--run)

   - [Task Runner (Taskfile.yml)](#task-runner-taskfileyml)
   - [Configuration](#configuration)
   - [API Overview](#api-overview)

      - [List insults''](#list-insults)
      - [List insults by category](#list-insults-by-category)
      - [Retrieve / Update / Delete](#retrieve--update--delete)
      - [Random insult'](#random-insult)
      - [List categories](#list-categories)
      - [Authentication](#authentication)

   - [Schema \& Docs](#schema--docs)
   - [Caching \& Performance](#caching--performance)
   - [Logging \& Observability](#logging--observability)
   - [Testing \& Linting](#testing--linting)
   - [Deployment](#deployment)
   - [Project Layout](#project-layout)
   - [Troubleshooting](#troubleshooting)
   - [Contributing](#contributing)
   - [License](#license)

---

## Demo & Status

- **Local dev**: `http://127.0.0.1:8888/`
- **OpenAPI/Swagger**: served by **drf‑spectacular** (see [Schema & Docs](#schema--docs))

This is an actively developed project; expect frequent improvements.

## Features

- **Insults domain**: CRUD for jokes, categories, NSFW flagging, ownership, and reporting relationships.
- **Typed & documented**: Serializer and view docstrings with fully described OpenAPI responses and examples.
- **Pagination & filtering**: DRF pagination + `django-filter` (NSFW, category, status, user‑specific views).
- **Token auth**: Owner‑only mutating operations; read endpoints are public by default.
- **Caching**: Bulk list caching and model‑aware cache invalidation. Redis/Dragonfly compatible.
- **Schema‑first**: Validated OpenAPI 3 docs via **drf‑spectacular** and `task schema`.
- **Ops‑ready**: Taskfile‑driven workflows, Docker image build, Prometheus hooks, bandit security scan.

## Architecture

- **applications/API/** — models, serializers, endpoints (views), filters, permissions.
- **applications/graphQL/** — (optional) GraphQL surface if/when enabled.
- **common/** — cross‑cutting concerns (e.g., caching mixins, performance helpers).
- **run/manage.py** — entrypoint for management commands.
- **core/** — Django project settings, URLs, WSGI.

Key models:

- `Insult` — content, category, status, nsfw, added_by, timestamps.
- `InsultCategory` — short key (`P`), human name (`Poor`).
- `InsultReview` — moderation/review data.

## Tech Stack

- **Python 3.14**, **Django 5.x**, **Django REST Framework**
- **drf‑spectacular** for OpenAPI 3
- **django‑filters**, **django‑extensions** (optional)
- **loguru** for logging, with optional **Loki** (`loki-logger-handler`) and **LaunchDarkly Observability** sinks
- **Redis/Dragonfly** for caching (via Django cache backend)
- **Gunicorn** for WSGI
- **uv** for dependency management (`pyproject.toml` + `uv.lock`)
- **Doppler** for secrets management — wraps most `task` commands (dev server, migrations, tests, prod)
- **Taskfile** for repeatable commands

## Getting Started

### Prerequisites

- Python 3.14 (the only version CI/Codacy/Docker build and test against — `task venv`/`task install` via `uv` will provision it automatically)
- [uv](https://docs.astral.sh/uv/) for virtualenv creation and dependency installs
- Redis/Dragonfly running locally (or a hosted Redis‑compatible service)
- Postgres 13+ (recommended)
- [Doppler](https://www.doppler.com/) CLI — __required__. Most `task` commands (`run:dev`, `db_sync`, `run:test`, `run:prod`, `django`, …) shell out through `doppler run -t "${DOPPLER_TOKEN}"` to inject secrets, so a valid `DOPPLER_TOKEN` must be present in your environment before running them.

### Environment

Create a `.envrc` (loaded via [direnv](https://direnv.net/)) or export the following directly:

```env
export DOPPLER_TOKEN=....     # required — Doppler service token used by nearly every task
export DJANGO_SETTINGS_MODULE=core.settings
export DATABASE_URL=postgres://user:pass@localhost:5432/dozens
export CACHE_URL=redis://localhost:6379/0         # or dragonfly
export SECRET_KEY=change-me
export DEBUG=1
export ALLOWED_HOSTS=127.0.0.1,localhost

# Optional logging/observability sinks (see Logging & Observability below)
export LOKI_URL=https://loki.example.com/loki/api/v1/push
export LOKI_PASSWORD=....
export LAUNCHDARKLY_SERVICE_VERSION=....
```

> **direnv users**: `.envrc` variables must use `export VAR=value`, not bare `VAR=value` — direnv only picks up variables that are actually exported when it diffs the shell environment. A bare assignment is silently invisible to child processes (including `task`/Doppler), which shows up as tests or the dev server failing with missing secrets.
>
> The Taskfile also sets `PYTHON_PATH` to include the app modules so imports Just Work™ in dev.

### Install & Run

```bash
# 1) Create venv + install deps
$ task install

# 2) Create/Run migrations
$ task db_sync

# 3) Start the server (dev, auto‑reload); default binds to 127.0.0.1:<PORT>
$ task run:dev 8888

# Collect static (if needed)
$ task collect
```

Visit `http://127.0.0.1:8888/`.

## Task Runner (Taskfile.yml)

Common tasks (see full list with `task`):

[!NOTE] This required the installation of Taskfile, a Go-Based Task Agent. For More Details - [Taskfile](https://taskfile.dev/)

- `task venv` — creates a virtualenv via `uv venv`.
- `task install` — `uv sync --group test --group dev` into the venv.
- `task freeze` — `uv lock` + `uv export` the base/dev/test requirement files.
- `task deps:upgrade` — `uv lock --upgrade` + `uv tree --outdated`.
- `task db_sync` — `makemigrations` + `migrate` (via `doppler run`).
- `task run:dev <port>` — gunicorn in reload mode (debug‑friendly), via `doppler run`.
- `task run:test` — run API tests for `applications.API`, via `doppler run`.
- `task collect` — collect static for prod packaging.
- `task schema` — validate & emit OpenAPI schema file under `schema/`.
- `task lint:lint` — autoflake, isort, black, ruff, pylint, bandit, mypy, djlint.
- `task lint:fix` — auto‑fix formatting/linting where safe.
- `task django -- <cmd>` — pass‑through to `manage.py` (e.g., `task django -- createsuperuser`).
- `task build-image` — Docker Buildx (multi‑arch) with Doppler build arg.

> Nearly every task now wraps its command in `doppler run -t "${DOPPLER_TOKEN}" -- ...`, so `DOPPLER_TOKEN` must be set (see [Environment](#environment)) even for local/dev runs.

### Updating dependencies

`uv.lock` is the source of truth. The files in `requirements/` are generated from it by `task freeze`. Never edit them by hand: CI installs from `uv.lock` (`uv sync`), while `.deploy/Dockerfile` installs `requirements/base.txt` with `pip install --no-deps`. A hand edit would therefore ship a version CI never tested, and with no resolver check.

To bump a package (including fixing a security alert):

```bash
uv lock --upgrade-package <name>   # repeat -P/--upgrade-package for several
task freeze                        # regenerate requirements/base, dev and test
```

Commit `pyproject.toml` (if changed), `uv.lock` and `requirements/*.txt` together.

Dependabot "pip" PRs that touch only `requirements/*.txt` don't follow this flow. Don't merge them as they are: apply the bump through `uv lock` instead and close the Dependabot PR.

Known constraints:

- **OpenTelemetry** isn't a direct dependency. It comes from `launchdarkly-observability`, which pins `opentelemetry-api`/`opentelemetry-sdk` and `opentelemetry-instrumentation` to exact versions (1.34.1 / 0.55b1 as of 1.4.1). Don't bump OpenTelemetry packages on their own; upgrade `launchdarkly-observability` instead. Open alerts CVE-2026-126360 and CVE-2026-114603 (`traceparent`/`tracestate` parsing, fixed in `opentelemetry-api` 1.45.2) wait on a LaunchDarkly release that allows 1.45.2. Until then, gunicorn's default 8,190-byte header limit caps the input size.
- **Django** stays below 6.1 because django-prometheus 2.5.0 requires it.

## Configuration

- **Settings** are in `core/settings.py`. Adjust DB/cache backends as needed.
- **Cache**: Use a Redis‑compatible service. Keys are prefixed and invalidated by pattern (see mixins).
- **Auth**: Token authentication is enabled for mutating endpoints. Generate a token via djoser or DRF token auth.

## API Overview

Base path examples use `http://127.0.0.1:8888`. Resource routes are versioned
under `/api/v2.0.0/`; health probes and docs (`/api/ping/`, `/api/health/`,
`/api/schema/`, `/api/swagger/`, `/api/redoc/`) are unversioned.

| Method | Path | Auth |
|--------|------|------|
| `GET` | `/api/v2.0.0/insults/` | public |
| `POST` | `/api/v2.0.0/insults/` | token |
| `GET` | `/api/v2.0.0/insults/random/` | public |
| `GET` | `/api/v2.0.0/insults/reference-ids/` | public |
| `GET` | `/api/v2.0.0/insults/<reference_id>/` | public |
| `PUT` / `PATCH` / `DELETE` | `/api/v2.0.0/insults/<reference_id>/` | token + owner |
| `GET` | `/api/v2.0.0/categories/` | public |
| `GET` | `/api/v2.0.0/categories/<category_name>/insults/` | public |
| `POST` | `/api/v2.0.0/reports/` | public |

### List insults

**GET** `/api/v2.0.0/insults/`

Query params:

- `category` — category key (e.g. `P`) or name (e.g. `Poor`), case-insensitive (optional)
- `nsfw` — `true|false` (optional)
- `page`, `page_size` — pagination

Example:

```bash
curl -s 'http://127.0.0.1:8888/api/v2.0.0/insults/?category=Poor&nsfw=false' | jq
```

The same list is available as a sub-resource of a category:
`GET /api/v2.0.0/categories/<category_name>/insults/`.

### Create an insult

**POST** `/api/v2.0.0/insults/` (token required; new insults start as Pending)

```bash
curl -X POST \
  -H 'Authorization: Token <YOUR_TOKEN>' \
  -H 'Content-Type: application/json' \
  -d '{"content":"Yo momma is so RESTful…","category":"P","nsfw":false}' \
  'http://127.0.0.1:8888/api/v2.0.0/insults/'
```

### Retrieve / Update / Delete

__GET/PUT/PATCH/DELETE__ `/api/v2.0.0/insults/<reference_id>/`

- Read is public; write requires token and ownership.

Example (retrieve):

```bash
curl -s 'http://127.0.0.1:8888/api/v2.0.0/insults/SNICKER_NDc4/' | jq
```

Example (update):

```bash
curl -X PATCH \
  -H 'Authorization: Token <YOUR_TOKEN>' \
  -H 'Content-Type: application/json' \
  -d '{"content":"Yo momma is so cloud‑native…"}' \
  'http://127.0.0.1:8888/api/v2.0.0/insults/SNICKER_NDc4/'
```

### Random insult

**GET** `/api/v2.0.0/insults/random/`

Query params:

- `nsfw` — `true|false` (optional)
- `category` — category name or key (optional)

Example:

```bash
curl -s 'http://127.0.0.1:8888/api/v2.0.0/insults/random/?nsfw=false' | jq
```

### List categories

**GET** `/api/v2.0.0/categories/`

Returns a mapping of available categories (key → name) for client UIs.

### Report an insult

**POST** `/api/v2.0.0/reports/` — flags an insult for moderator review (opens a GitHub issue).

### Deprecated routes

The pre-v2.0.0 routes (`/api/insults/new`, `/api/insults/random/`,
`/api/insults/category/<name>/`, `/api/insults/<reference_id>/`,
`/api/categories/`, `/report/`, `/insults/reference-ids/`) still work. Their
responses carry `Deprecation: true` and a `Link: <…>; rel="successor-version"`
header naming the replacement, and they are omitted from the OpenAPI schema.
See `common/deprecation.py` and `legacy_urlpatterns` in
`applications/API/urls.py`.

### Authentication

- **Read**: public.
- **Create/Update/Delete**: requires token. Include header:

```bash
Authorization: Token <YOUR_TOKEN>
```

## Schema & Docs

- Generate and validate the OpenAPI schema:

```bash
# Validates and writes a timestamped schema file to ./schema/
$ task schema
```

- Integrate with your preferred Swagger/Redoc UI using the generated schema, or wire up `SPECTACULAR_SETTINGS` to serve `/schema/` and `/docs/` in development.

## Caching & Performance

- Bulk list endpoints leverage a `CachedResponseMixin` for cache keys that include filters and pagination.
- Cache invalidation patterns cover `Insult:*`, bulk lists, categories, and per‑user lists.
- Category lookups are normalized so users can pass either a key (`P`) or the human name (`Poor`).

## Logging & Observability

Logging is configured per‑environment in `core/settings.py` (`configure_logging`) and built on __loguru__, with the glue code (warnings capture, UTC time patching, sink formatting) in [`common/helpers.py`](common/helpers.py).

- **Console/stdout**: always on — plain text in dev/offline, structured in production.
- __Loki__ (optional): set `LOKI_URL` and `LOKI_PASSWORD` to stream logs to a Grafana Loki instance via `loki-logger-handler`. Enabled in both `Development` and `Production` configurations; auth is HTTP basic (`lokiadmin` / `LOKI_PASSWORD`). Log records are sanitized (`SanitizingLoguruFormatter`) so non‑JSON‑serializable values don't crash the background shipper.
- __LaunchDarkly Observability__ (optional): when `LAUNCHDARKLY_OBSERVABILITY_ENABLED` is on, logs are also forwarded to LD Observability. Set `LAUNCHDARKLY_SERVICE_VERSION` to tag shipped records with a release version.

None of the optional sinks are required for local development — omit `LOKI_URL`/`LOKI_PASSWORD` to skip Loki entirely.

## Testing & Linting

```bash
# Run API tests
$ task run:test

# Check everything
$ task lint:lint

# Auto‑fix what’s safe
$ task lint:fix
```

Type‑checking is enforced with __mypy__. Security scanning via __bandit__. Pylint is configured with `pylint_django` and `pylint_celery`.

## Deployment

- **Prod entry**: `task run:prod 8080` installs deps, migrates, and runs gunicorn with 2 workers/threads.
- **Docker image**: `task build-image` builds a multi‑arch image. You can adapt the tag/registry in `.deploy/Dockerfile` and the Taskfile.
- **Static files**: `task collect` to gather static assets for production serving.

## Project Layout

```bash
.
├── applications
│   ├── API
│   │   ├── endpoints.py
│   │   ├── serializers.py
│   │   ├── models.py
│   │   ├── filters.py
│   │   └── permissions.py
│   ├── graphQL
│   └── frontend
├── common
│   └── performance.py
├── core
│   ├── settings.py
│   ├── urls.py
│   └── wsgi.py
├── run
│   └── manage.py
├── schema/
├── templates/
├── Taskfile.yml
└── README.md
```

## Troubleshooting

- **401 when creating/updating**: Ensure you’re sending `Authorization: Token <token>` and that the token user matches the insult owner.
- **Category validation errors**: You can pass either the category **name** or **key**; the API normalizes internally.
- __Redis/Dragonfly connection__: Confirm `CACHE_URL` and that the cache service is reachable.
- **OpenAPI warnings**: Run `task schema` and address any serializer/view annotations flagged by drf‑spectacular.

## Contributing

PRs and issues are welcome! Please run `task lint:fix` before submitting and include tests for behavior changes.

## License

MIT (see `LICENSE`).

---

**Have fun, and be kind** — even when roasting like a pro. 😄
