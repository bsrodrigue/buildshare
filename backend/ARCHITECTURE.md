# BuildShare backend boundaries

BuildShare is a modular monolith. FastAPI and Celery run as separate processes using the same application code and tables. HTTP paths, task names and the database schema are unchanged. Upgrade API and workers together after draining old tasks.

| Context | Owns | Entry points |
| --- | --- | --- |
| Identity | Registration, login, tokens and one-time codes | `identity/application.py` |
| Projects | Membership, roles, invitations and removal policy | `projects/application.py`, `projects/domain.py` |
| Distribution | Package and certificate identity, release versions, artifact history, tags | `distribution/catalog.py`, `distribution/domain.py`, `distribution/application.py` |
| Ingestion | Upload intent, staging, analysis and processing lifecycle | `ingestion/application.py`, `analysis.py`, `process.py`, `lifecycle.py` |
| Feedback | Reports, transitions and messages | `feedback/application.py`, `feedback/domain.py` |
| Notifications | Delivery, actionable invitations and read state | `notifications/delivery.py`, `notifications/application.py` |

## Dependencies

Domain policies operate on values or structural protocols. They can run without the web server, ORM, queue or storage. Application functions use SQLAlchemy sessions as the unit of work. Contexts share ORM mappings under `app/models`. Read operations and simple writes use these mappings directly.

The HTTP adapters in `app/api` handle authentication dependencies, request validation, response mapping and status codes. HTTP schemas live in `app/schemas`. Application data exchanged with the APK parser lives in `distribution/metadata.py` and `ingestion/contracts.py`. The local and S3 adapters implement `app/libs/storage.py`. The parser implementation lives in `libs/android.py`. The Celery task supplies the session factory, parser and configured storage adapter.

The import test in `app/tests/test_boundaries.py` guards these dependency directions. Keep business decisions in the context that owns the rule.

## Publishing a build

1. The API authorizes the administrator and creates a pending upload. Reusing an idempotency key for the same account and project returns the same job.
2. The client uploads the file, then requests analysis. The API stages the APK outside the transaction and records the reviewed SHA-256 digest. An application signature mismatch requires an explicit choice.
3. A conditional update moves an analyzed job to queued and commits the decision before dispatch. Identical submissions are safe to repeat. Conflicting submissions return HTTP 409.
4. A worker claims the job and commits its attempt number. It reparses the APK, compares its digest and writes a deterministic artifact key outside the transaction. Cancellation prevents publication even if a transfer is already running.
5. Only the current attempt can finalize. A short transaction checks authorization and serializes catalog changes per project. The catalog, notifications and job success commit together.

## Recovery

Celery retries recognized network, storage and database failures with exponential backoff and jitter. Each job gets at most four processing attempts. Validation failures are terminal. The worker has a 14-minute soft limit and a 15-minute hard limit.

Celery Beat schedules recovery every minute. A worker requeues jobs waiting for delivery or retry after three minutes and reclaims stalled running jobs after 16 minutes. Pending or analyzed uploads expire after 24 hours. A day after completion, cleanup removes staged files and unpublished objects. Published artifacts are retained. Storage cleanup is eventually consistent and runs in batches of 100.

## HTTP clients

List routes accept `limit` (default 100, maximum 200) and `offset` (default 0). Failures include `detail.code`, `message`, `fields`, `retryable` and `request_id`. The response also carries `X-Request-ID`. Only replay operations that are safe to repeat. For uncertain writes, reload the resource before resubmission.
