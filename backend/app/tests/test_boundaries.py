import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.distribution.domain import Candidates
from app.feedback.domain import BugReportFlow
from app.ingestion.lifecycle import TaskJobFlow
from app.libs.errors import AppError
from app.projects.domain import authorize_removal


def test_dependency_direction():
    root = Path(__file__).parents[1]
    for context in (
        "identity",
        "projects",
        "ingestion",
        "distribution",
        "feedback",
        "notifications",
    ):
        for file in (root / context).glob("*.py"):
            for node in ast.walk(ast.parse(file.read_text())):
                if isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                elif isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                else:
                    continue
                for name in names:
                    assert not name.startswith(
                        (
                            "app.api",
                            "app.tasks",
                            "app.schemas",
                            "fastapi",
                            "celery",
                            "boto3",
                            "libs.android",
                            "app.infrastructure",
                        )
                    ), file
                    if file.stem in {"domain", "lifecycle"}:
                        assert (
                            name.split(".")[0]
                            in {"typing", "dataclasses", "datetime", "__future__"}
                            or name == "app.libs.errors"
                        ), file


@pytest.mark.parametrize(
    ("signatures", "incoming", "action", "target", "expected"),
    [
        ({}, "a", None, None, None),
        ({4: "a", 5: "b"}, "a", None, None, 4),
        ({4: None}, None, None, None, 4),
        ({4: "b"}, "a", "override", 4, 4),
        ({4: "b"}, "a", "create_sibling", None, None),
    ],
)
def test_resolution(signatures, incoming, action, target, expected):
    assert Candidates.compare(signatures, incoming).resolve(action, target) == expected


@pytest.mark.parametrize(
    ("action", "target"), [(None, None), ("override", 99), ("create_app", None), ("invalid", 4)]
)
def test_conflict_requires_scoped_choice(action, target):
    with pytest.raises(AppError):
        Candidates.compare({4: "a"}, "b").resolve(action, target)


def test_stale_resolution():
    with pytest.raises(AppError):
        Candidates.compare({4: "a"}, "a").resolve("override", 4)


def test_roles():
    authorize_removal(False, "ADMIN")
    authorize_removal(True, "MEMBER")
    with pytest.raises(AppError):
        authorize_removal(True, "ADMIN")
    with pytest.raises(AppError):
        authorize_removal(False, "MEMBER")


@pytest.mark.parametrize(
    ("start", "action", "end"),
    [
        ("PENDING", "start", "STARTED"),
        ("PENDING", "cancel", "CANCELLED"),
        ("STARTED", "finish", "SUCCESS"),
        ("STARTED", "cancel", "CANCELLED"),
    ],
)
def test_job_transitions(start, action, end):
    job = SimpleNamespace(status=start)
    flow = TaskJobFlow(job)
    getattr(flow, action)()
    assert job.status == end
    assert (job.started_at if action == "start" else job.finished_at) is not None
    with pytest.raises(AppError):
        getattr(flow, action)()


def test_failure_details_are_bounded():
    job = SimpleNamespace(status="STARTED")
    flow = TaskJobFlow(job)
    flow.fail("x" * 600)
    assert len(job.error_message) == 500 and job.error_message.endswith("...")
    with pytest.raises(AppError):
        flow.fail("retry")


@pytest.mark.parametrize("action", ["resolve", "reopen", "publish"])
def test_invalid_feedback_transitions(action):
    bug = SimpleNamespace(status="DRAFT" if action != "publish" else "OPENED")
    with pytest.raises(AppError):
        getattr(BugReportFlow(bug), action)()
