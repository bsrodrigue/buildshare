# BuildShare backend boundaries

BuildShare is a modular monolith. FastAPI and Celery run as separate processes using the same application code and tables. The existing HTTP paths, task name, SQLAlchemy mappings and Alembic history remain compatible.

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

1. Authorize an administrator, create an upload intent, then upload using the multipart endpoint or the signed storage URL.
2. Stage the APK in a temporary directory. Analyze only applications with the same project and package. A signature mismatch requires an explicit choice.
3. The HTTP adapter queues a job. The worker reloads the job, checks membership, reparses the staged file and evaluates the same distribution policy against the current catalog.
4. Store the APK at a separate artifact key and commit the catalog, notification and successful job changes together. A repeated delivery for a terminal job has no effect.
5. A processing failure rolls back catalog writes. A separate transaction records the failed job. The temporary directory is removed on both paths.

The worker holds a row lock on PostgreSQL during publication. SQLite does not provide that locking behavior. The started state belongs to the publication transaction, so other readers may see pending until commit. Storage and SQL commits are separate. An interrupted commit can leave an unreferenced object. Upload staging keys also require a retention policy.
