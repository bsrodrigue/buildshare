from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.distribution.application import release_set_tags
from app.distribution.catalog import register_build
from app.distribution.metadata import AndroidMetadata
from app.identity.application import otp_verify, user_generate_otp
from app.infrastructure.storage import LocalStorageBackend, S3StorageBackend, get_storage_backend
from app.ingestion.application import cancel, upload_intent_create
from app.ingestion.process import process
from app.libs.errors import AppError
from app.models.binary import Artifact, ReleaseTag, ReleaseTagAssociation
from app.models.project import Project, UserProjectProfile
from app.models.task_job import TaskJob
from app.projects.application import invitation_respond, invitation_send
from app.tasks import binary_processing as worker
from app.tests.conftest import TestSessionLocal
from app.tests.test_workflows import BASE, queue, upload


def race(operation):
    barrier = Barrier(2)

    def run(i):
        try:
            with TestSessionLocal.begin() as db:
                barrier.wait(timeout=5)
                return operation(db, i)
        except AppError:
            return None

    with ThreadPoolExecutor(2) as pool:
        return list(pool.map(run, range(2)))


def test_single_use_and_invitation_races(db_session, test_user, other_user, project):
    otp = user_generate_otp(db_session, user=test_user)
    db_session.commit()
    assert (
        race(lambda db, i: otp_verify(db, email=test_user.email, code=otp.code) or True).count(True)
        == 1
    )
    ids = race(
        lambda db, i: (
            invitation_send(
                db, project=project, inviter=test_user, email=other_user.email, role="MEMBER"
            ).id
        )
    )
    assert ids.count(None) == 1
    invitation = next(x for x in ids if x)
    results = race(
        lambda db, i: invitation_respond(
            db, user=other_user, invitation_id=invitation, action=["accept", "reject"][i]
        )
    )
    assert results.count(None) == 1
    member = db_session.scalar(
        select(UserProjectProfile).where(UserProjectProfile.user_id == other_user.id)
    )
    assert bool(member) == (results[0] is not None)


def metadata(digest):
    return AndroidMetadata("pkg", 1, "1", "Test", "sig", False, "arm", digest, 3)


def test_parallel_intents_and_publication(db_session, test_user, project):
    db_session.commit()
    ids = race(
        lambda db, i: (
            upload_intent_create(
                db,
                user=test_user,
                project_id=project.id,
                idempotency_key="same",
                storage=LocalStorageBackend(),
            )[0].id
        )
    )
    assert ids[0] and ids[0] == ids[1]
    releases = race(
        lambda db, i: (
            register_build(
                db,
                project_id=project.id,
                user=test_user,
                metadata=metadata(str(i)),
                key=str(i),
                resolution={},
                title=None,
                description=None,
            )[1].id
        )
    )
    assert releases[0] and releases[0] == releases[1]
    assert len(db_session.scalars(select(Artifact)).all()) == 2
    tags = [ReleaseTag(project_id=project.id, name=name) for name in ("beta", "qa")]
    db_session.add_all(tags)
    db_session.commit()
    assert all(
        race(
            lambda db, i: (
                release_set_tags(
                    db, user=test_user, release_id=releases[0], tag_ids=[tags[i].id]
                ).id
            )
        )
    )
    assert db_session.scalars(select(ReleaseTagAssociation)).one().releasetag_id in [
        t.id for t in tags
    ]


def test_failed_commit_never_reports_success(app, auth_headers, db_session, monkeypatch):
    db_session.commit()
    app.dependency_overrides.pop(get_db)
    monkeypatch.setattr("app.database.SessionLocal", TestSessionLocal)
    with TestClient(app, raise_server_exceptions=False) as client, monkeypatch.context() as patch:
        patch.setattr(Session, "commit", Mock(side_effect=TimeoutError("private")))
        response = client.post(
            "/api/projects/", headers=auth_headers, json={"title": "lost", "description": "test"}
        )
    assert response.status_code == 503
    assert response.json()["detail"]["request_id"] == response.headers["X-Request-ID"]
    assert "private" not in response.text
    assert db_session.scalar(select(Project)) is None


@pytest.fixture
def queued(client, auth_headers, project, db_session, monkeypatch):
    job = upload(client, auth_headers, project, b"apk")
    queue(db_session, job, "abc")
    parser = Mock()
    parser.parse_metadata.return_value = metadata("abc")
    store = LocalStorageBackend()
    monkeypatch.setattr(worker, "SessionLocal", TestSessionLocal)
    monkeypatch.setattr(worker, "get_storage_backend", lambda: store)
    monkeypatch.setattr(worker, "AndroidBinaryService", lambda: parser)
    return job, store, parser


def test_task_retries_without_lock_or_duplicate(queued, db_session):
    job, store, parser = queued

    def transfer(*args):
        with TestSessionLocal.begin() as db:
            assert db.get(TaskJob, job).status == "STARTED"
            db.add(Project(title="unrelated"))
        if store.upload.call_count == 1:
            raise TimeoutError()

    store.upload = Mock(side_effect=transfer)
    task = worker.process_apk_task
    assert task.apply(args=[str(job)], throw=False).successful()
    task.run(str(job))
    assert store.upload.call_count == 2
    assert db_session.get(TaskJob, job).status == "SUCCESS"
    assert db_session.scalars(select(Artifact)).one().hash == "abc"


def test_replaced_upload_rejected(queued, db_session):
    job, store, parser = queued
    parser.parse_metadata.return_value = metadata("changed")
    with pytest.raises(AppError):
        process(TestSessionLocal, store, parser, job)
    assert db_session.get(TaskJob, job).output_data["code"] == "upload_changed"
    assert db_session.scalar(select(Artifact)) is None


def test_recovery_and_cancel_during_storage(queued, test_user, db_session, monkeypatch):
    job, store, parser = queued
    row = db_session.get(TaskJob, job)
    row.status = "STARTED"
    row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()
    dispatch = Mock()
    monkeypatch.setattr(worker.process_apk_task, "delay", dispatch)
    worker.recover_jobs.run()
    worker.recover_jobs.run()
    dispatch.assert_called_once_with(job_id=str(job))

    def stop(*args):
        with TestSessionLocal.begin() as db:
            cancel(db, test_user, job)

    store.upload = stop
    process(TestSessionLocal, store, parser, job)
    db_session.refresh(row)
    assert row.status == "CANCELLED"
    assert db_session.scalar(select(Artifact)) is None


def test_missing_file(client, auth_headers, project):
    job = client.post(
        BASE + "upload-intent/", headers=auth_headers, json={"project_id": project.id}
    ).json()
    assert job["status"] == "PENDING"
    response = client.post(BASE + f"analyze-apk/{job['job_id']}/", headers=auth_headers)
    assert response.status_code == 404
    assert not response.json()["detail"]["retryable"]


def test_retry_limit_and_cleanup(queued, db_session):
    job, store, _ = queued
    store.upload = Mock(side_effect=TimeoutError())
    assert worker.process_apk_task.apply(args=[str(job)], throw=False).failed()
    row = db_session.get(TaskJob, job)
    assert row.status == "FAILURE" and row.output_data["retryable"] is False
    assert store.upload.call_count == 4
    row.finished_at = datetime.now(UTC) - timedelta(days=2)
    db_session.commit()
    worker.recover_jobs.run()
    db_session.refresh(row)
    assert row.input_data["cleaned"]
    with pytest.raises(FileNotFoundError):
        store.download(row.input_data["r2_path"])


def test_pages(client, auth_headers, project):
    url = "/api/projects/"
    assert (
        client.post(
            url, headers=auth_headers, json={"title": "second", "description": "hello"}
        ).status_code
        == 201
    )
    assert (
        client.get(url + "?limit=1&offset=1", headers=auth_headers).json()[0]["title"] == "second"
    )
    assert client.get(url + "?limit=201", headers=auth_headers).status_code == 422


def test_invalid_archive(client, auth_headers, project):
    job = upload(client, auth_headers, project, b"not an APK")
    response = client.post(BASE + f"analyze-apk/{job}/", headers=auth_headers)
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "bin_val_005"


def test_s3_missing_file_and_configuration(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "s3")
    monkeypatch.setattr(settings, "R2_ENDPOINT_URL", "")
    with pytest.raises(ValueError, match="R2_ENDPOINT_URL"):
        get_storage_backend()
    store = S3StorageBackend()
    client = Mock()
    client.download_file.side_effect = ClientError({"Error": {"Code": "404"}}, "HeadObject")
    monkeypatch.setattr(store, "_client", lambda: client)
    with pytest.raises(FileNotFoundError):
        store.download_file("missing", str(tmp_path / "apk"))


def test_expired_upload_never_dispatched(queued, db_session, monkeypatch):
    job, _, _ = queued
    row = db_session.get(TaskJob, job)
    row.status = "ANALYZED"
    row.expires_at = datetime.now(UTC) - timedelta(hours=1)
    db_session.commit()
    dispatch = Mock()
    monkeypatch.setattr(worker.process_apk_task, "delay", dispatch)
    worker.recover_jobs.run()
    db_session.refresh(row)
    assert row.status == "EXPIRED" and row.finished_at
    dispatch.assert_not_called()
