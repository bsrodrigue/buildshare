# BuildShare

BuildShare distributes internal Android builds. Teams can upload APKs, keep multiple builds of each version, invite testers, and discuss issues on individual releases.

The [native Android client](mobile/README.md) uses Kotlin and Material 3 Views. The [backend](backend/ARCHITECTURE.md) runs FastAPI and a Celery worker against the same SQLAlchemy database and object storage.

## Run locally

Use Python 3.14 with uv, RabbitMQ, and the Android SDK. Run from the repository root.

```sh
docker compose up -d rabbitmq
cd backend
uv sync --locked
uv run uvicorn app.main:app --reload
```

In another terminal, start the worker from the same directory.

```sh
cd backend
uv run celery -A app.tasks.celery_app:celery_app worker --loglevel=info
```

Run one Celery Beat scheduler per deployment for recovery and storage cleanup. Start it from the repository root in a third terminal.

```sh
cd backend
uv run celery -A app.tasks.celery_app:celery_app beat --loglevel=info
```

When upgrading, pause new submissions and drain the previous queue before switching the API and workers together. The new worker reads publication decisions from the database and receives only a job ID. Reanalyze unfinished legacy uploads before submission. See the [processing lifecycle](backend/ARCHITECTURE.md#publishing-a-build).

The API runs at `http://127.0.0.1:8000`. Use `/docs` for interactive API documentation. From the Android emulator, enter `http://10.0.2.2:8000` in the debug app. For a physical device, use a reachable server URL. Set `PUBLIC_URL` to that URL for the QR code on the landing page.

## Configuration

Set environment variables or use a repository-root `.env`. Keep secrets out of source control. For a deployment, set a random `JWT_SECRET_KEY`, disable `DEBUG`, configure CORS for your clients, and terminate HTTPS in front of the API.

| Setting | Purpose |
| --- | --- |
| `DATABASE_URL` | SQLite by default. Use `postgresql+psycopg://user:password@host/database` for PostgreSQL. |
| `CELERY_BROKER_URL` | RabbitMQ broker shared by API and worker |
| `STORAGE_BACKEND` | `local` or `s3` |
| `STORAGE_LOCAL_PATH` | Shared directory accessible by the API and worker |
| `R2_ENDPOINT_URL`, `R2_BUCKET_NAME`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` | S3-compatible storage configuration |

Explicit S3 mode requires an endpoint. When the backend setting is omitted, a configured R2 endpoint selects S3, otherwise local storage is used. The default database and signing secret are for development. The backend generates one-time codes, but email delivery is not configured. Registration and sign-in work without email verification.

## Checks

Build the Android debug APK before running pytest to include the real APK upload and download test.

```sh
(cd mobile && ./gradlew assembleDebug assembleRelease testDebugUnitTest lintDebug)
(cd backend && uv run ruff check . && uv run mypy . && uv run pytest -q)
```

CI runs the backend tests on SQLite and PostgreSQL. To repeat the PostgreSQL run locally, set `BUILDSHARE_TEST_POSTGRES` to a test database URL whose user can create schemas. Each run creates a random schema and removes it at teardown.
