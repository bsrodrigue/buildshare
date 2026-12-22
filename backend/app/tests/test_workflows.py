from pathlib import Path
from unittest.mock import Mock
from uuid import UUID

import pytest
from sqlalchemy import select

from app.distribution.metadata import AndroidMetadata
from app.infrastructure.storage import LocalStorageBackend
from app.ingestion.process import process
from app.libs.errors import AppError
from app.models.binary import Application, Artifact, Release, ReleaseTag
from app.models.project import Project
from app.models.task_job import TaskJob
from app.tasks import binary_processing
from app.tests.conftest import TestSessionLocal

BASE = "/api/binaries/"
APK = Path(__file__).resolve().parents[3] / "mobile/app/build/outputs/apk/debug/app-debug.apk"


def upload(client, headers, project, data):
    job = client.post(
        BASE + "upload-intent/", json={"project_id": project.id}, headers=headers
    ).json()["job_id"]
    response = client.post(
        BASE + f"upload/{job}/", files={"file": ("build.apk", data)}, headers=headers
    )
    assert response.status_code == 204
    return UUID(job)


@pytest.mark.skipif(not APK.exists(), reason="Build mobile :app:assembleDebug first")
def test_native_apk_roundtrip(
    client, auth_headers, other_auth_headers, project, db_session, monkeypatch
):
    data = APK.read_bytes()
    job = upload(client, auth_headers, project, data)
    analysis = client.post(BASE + f"analyze-apk/{job}/", headers=auth_headers).json()
    assert analysis["package_name"] == "com.buildshare"
    assert len(analysis["signature"]) == 64
    assert analysis["is_debuggable"]
    db_session.commit()
    monkeypatch.setattr(binary_processing, "SessionLocal", TestSessionLocal)
    monkeypatch.setattr(binary_processing, "get_storage_backend", LocalStorageBackend)
    task = binary_processing.process_apk_task
    monkeypatch.setattr(task, "delay", task.run)
    response = client.post(
        BASE + "process-apk/",
        headers=auth_headers,
        json={"job_id": str(job), "title": "Native", "description": "QA"},
    )
    assert response.status_code == 202
    task.run(str(job))
    with TestSessionLocal() as db:
        record = db.get(TaskJob, job)
        assert record.status == "SUCCESS"
        assert record.output_data["application_title"] == "Native"
        assert db.scalar(select(Application)).description == "QA"
        artifact = db.scalars(select(Artifact)).one()
        assert artifact.hash == analysis["hash"]
        url = BASE + f"artifacts/{artifact.id}/download/"
    assert client.get(url, headers=other_auth_headers).status_code == 403
    assert client.get(url, headers=auth_headers).content == data
    again = upload(client, auth_headers, project, data)
    duplicate = client.post(BASE + f"analyze-apk/{again}/", headers=auth_headers).json()
    assert duplicate["decisions_needed"] == ["artifact_duplicate"]
    db_session.commit()
    queue(db_session, again, analysis["hash"])
    with pytest.raises(AppError):
        task.run(str(again))
    with TestSessionLocal() as db:
        assert db.get(TaskJob, again).status == "FAILURE"
        assert len(db.scalars(select(Artifact)).all()) == 1


def test_failed_storage_rolls_back(client, auth_headers, project, db_session, monkeypatch):
    job = upload(client, auth_headers, project, b"apk")
    db_session.commit()
    parser = Mock()
    parser.parse_metadata.return_value = AndroidMetadata(
        "pkg", 1, "1", "Test", "sig", False, "arm", "abc", 3
    )
    queue(db_session, job, "abc")
    store = LocalStorageBackend()
    monkeypatch.setattr(store, "upload", Mock(side_effect=OSError("private storage error")))
    with pytest.raises(OSError):
        process(TestSessionLocal, store, parser, job)
    with TestSessionLocal() as db:
        assert db.scalar(select(Application)) is None
        assert db.scalar(select(Release)) is None
        assert db.scalar(select(Artifact)) is None
        failed = db.get(TaskJob, job)
        assert failed.status == "FAILURE"
        assert "private" not in failed.error_message


def test_invitation_notifications(client, project, auth_headers, other_auth_headers, other_user):
    response = client.post(
        f"/api/projects/{project.id}/invitations/",
        json={"email": other_user.email},
        headers=auth_headers,
    )
    assert response.status_code == 201
    base = "/api/notifications/"
    item = client.get(base, headers=other_auth_headers).json()[0]
    assert item["is_actionable"]
    path = base + item["id"] + "/mark_as_read/"
    assert client.post(path, headers=auth_headers).status_code == 404
    for count in (1, 0):
        result = client.post(
            base + "bulk_mark_as_read/",
            headers=other_auth_headers,
            json={"notification_ids": [item["id"]]},
        )
        assert result.json() == {"count": count}
    assert client.post(path, headers=other_auth_headers).status_code == 204


def test_feedback_and_tags(client, project, auth_headers, other_auth_headers, db_session):
    app = Application(project_id=project.id, app_id="sample", title="QA")
    release = Release(application=app, version_code=1, version_id="1")
    db_session.add(release)
    db_session.flush()
    path = BASE + f"releases/{release.id}/"
    tag = client.post(
        BASE + f"projects/{project.id}/tags/", headers=auth_headers, json={"name": "beta"}
    ).json()
    assert client.patch(path, headers=auth_headers, json={"tag_ids": [tag["id"]]}).json()[
        "tags"
    ] == [tag]
    assert client.patch(path, headers=auth_headers, json={"tag_ids": [9999]}).status_code == 400
    bug = client.post(path + "bugs/", headers=auth_headers, json={"description": "Crash"}).json()
    detail = BASE + "bugs/" + bug["id"] + "/"
    assert client.get(detail, headers=other_auth_headers).status_code == 403
    for step, status in [("publish", "OPENED"), ("resolve", "RESOLVED"), ("reopen", "REOPENED")]:
        assert (
            client.post(detail + f"transitions/{step}/", headers=auth_headers).json()["status"]
            == status
        )
    assert client.post(detail + "transitions/__init__/", headers=auth_headers).status_code == 400
    assert (
        client.post(detail + "messages/", headers=auth_headers, json={"text": "Fixed"}).status_code
        == 201
    )
    assert client.get(detail + "messages/", headers=auth_headers).json()[0]["text"] == "Fixed"


def test_override_requires_same_project(client, auth_headers, project, db_session):
    private = Project(title="Another team")
    foreign = Application(project=private, title="Private", app_id="pkg", app_signature="orig")
    local = Application(project=project, title="Local", app_id="pkg", app_signature="local")
    db_session.add_all([foreign, local])
    job = upload(client, auth_headers, project, b"sample")
    db_session.commit()
    parser = Mock()
    parser.parse_metadata.return_value = AndroidMetadata(
        "pkg", 2, "2", "Test", "other", False, "arm", "def", 6
    )
    queue(db_session, job, "def", {"action": "override", "application_id": foreign.id})
    with pytest.raises(AppError):
        process(
            TestSessionLocal,
            LocalStorageBackend(),
            parser,
            job,
        )
    db_session.expire_all()
    assert foreign.app_signature == "orig"
    assert local.app_signature == "local"
    assert db_session.get(TaskJob, job).status == "FAILURE"


def test_invalid_tag_cannot_cross_projects(client, auth_headers, project, db_session):
    other = Project(title="Private")
    tag = ReleaseTag(project=other, name="private")
    app = Application(project=project, title="App", app_id="pkg")
    release = Release(application=app, version_id="2", version_code=2)
    db_session.add_all([tag, release])
    db_session.flush()
    response = client.patch(
        BASE + f"releases/{release.id}/", headers=auth_headers, json={"tag_ids": [tag.id]}
    )
    assert response.status_code == 400
    assert not release.tags


def queue(db, job, digest, resolution=None):
    row = db.get(TaskJob, job)
    row.status = "QUEUED"
    row.input_data = {
        **row.input_data,
        "hash": digest,
        "command": {"resolution": resolution or {}, "title": None, "description": None},
    }
    db.commit()
