import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

import pytest_asyncio
from asgiref.sync import sync_to_async
from temporalio import activity
from temporalio.client import WorkflowFailureError
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

from posthog.models import Organization, Team

from products.deployments.backend.models import Deployment
from products.deployments.backend.temporal import ACTIVITIES, DeployWorkflow
from products.deployments.backend.temporal.activities.deployment_state import (
    mark_deployment_building_activity,
    mark_deployment_error_activity,
    mark_deployment_ready_activity,
    mark_deployment_started_activity,
)
from products.deployments.backend.temporal.constants import build_deploy_workflow_id
from products.deployments.backend.temporal.types import (
    BuildArtifact,
    BuildDeploymentInputs,
    CapturePreviewInputs,
    CapturePreviewOutput,
    DeployInputs,
    DeploymentRefInputs,
    MarkDeploymentErrorInputs,
    MarkDeploymentReadyInputs,
    PublishArtifactInputs,
    PublishArtifactOutput,
)


def _make_team() -> Team:
    org = Organization.objects.create(name="deployments-test-org")
    return Team.objects.create(organization=org, name="deployments-test-team")


def _make_deployment(team: Team, **overrides: Any) -> Deployment:
    defaults: dict[str, Any] = {
        "team_id": team.id,
        "status": Deployment.Status.QUEUED,
        "repo_url": "https://github.com/example/site",
        "branch": "main",
        "commit_sha": "abc1234",
    }
    defaults.update(overrides)
    return Deployment.all_teams.create(**defaults)


@pytest_asyncio.fixture(scope="module")
async def workflow_env() -> AsyncIterator[WorkflowEnvironment]:
    async with await WorkflowEnvironment.start_time_skipping() as env:
        yield env


@pytest.fixture(scope="module")
def thread_pool_executor() -> Iterator[ThreadPoolExecutor]:
    with ThreadPoolExecutor(max_workers=4) as executor:
        yield executor


@pytest.mark.django_db(transaction=True)
class TestDeploymentStateActivities:
    def test_mark_started_transitions_queued_to_initializing(self) -> None:
        team = _make_team()
        deployment = _make_deployment(team)

        mark_deployment_started_activity(DeploymentRefInputs(deployment_id=deployment.id, team_id=team.id))

        deployment.refresh_from_db()
        assert deployment.status == Deployment.Status.INITIALIZING
        assert deployment.started_at is not None

    def test_mark_started_is_idempotent_against_already_advanced_rows(self) -> None:
        # `started_at` must survive at-least-once retries — duration metrics
        # downstream depend on the first-attempt stamp.
        team = _make_team()
        deployment = _make_deployment(team)

        mark_deployment_started_activity(DeploymentRefInputs(deployment_id=deployment.id, team_id=team.id))
        deployment.refresh_from_db()
        first_started_at = deployment.started_at
        assert first_started_at is not None

        mark_deployment_started_activity(DeploymentRefInputs(deployment_id=deployment.id, team_id=team.id))
        deployment.refresh_from_db()
        assert deployment.started_at == first_started_at

    def test_mark_building_transitions_initializing_to_building(self) -> None:
        team = _make_team()
        deployment = _make_deployment(team, status=Deployment.Status.INITIALIZING)

        mark_deployment_building_activity(DeploymentRefInputs(deployment_id=deployment.id, team_id=team.id))

        deployment.refresh_from_db()
        assert deployment.status == Deployment.Status.BUILDING

    def test_mark_building_skips_when_not_initializing(self) -> None:
        team = _make_team()
        deployment = _make_deployment(team, status=Deployment.Status.BUILDING)

        mark_deployment_building_activity(DeploymentRefInputs(deployment_id=deployment.id, team_id=team.id))

        deployment.refresh_from_db()
        assert deployment.status == Deployment.Status.BUILDING

    def test_mark_ready_writes_urls_and_finished_at(self) -> None:
        team = _make_team()
        deployment = _make_deployment(team, status=Deployment.Status.BUILDING)

        mark_deployment_ready_activity(
            MarkDeploymentReadyInputs(
                deployment_id=deployment.id,
                team_id=team.id,
                deployment_url="https://example.hog.dev",
                preview_image_url="https://cdn.posthog.com/p/abc.png",
            ),
        )

        deployment.refresh_from_db()
        assert deployment.status == Deployment.Status.READY
        assert deployment.deployment_url == "https://example.hog.dev"
        assert deployment.preview_image_url == "https://cdn.posthog.com/p/abc.png"
        assert deployment.finished_at is not None

    def test_mark_error_stamps_finished_at(self) -> None:
        team = _make_team()
        deployment = _make_deployment(team, status=Deployment.Status.BUILDING)

        mark_deployment_error_activity(
            MarkDeploymentErrorInputs(
                deployment_id=deployment.id,
                team_id=team.id,
                error_message="build failed",
            ),
        )

        deployment.refresh_from_db()
        assert deployment.status == Deployment.Status.ERROR
        assert deployment.finished_at is not None

    @pytest.mark.parametrize(
        "terminal_status",
        [Deployment.Status.READY, Deployment.Status.ERROR, Deployment.Status.CANCELLED],
    )
    def test_terminal_status_not_overwritten_by_state_activities(self, terminal_status: str) -> None:
        team = _make_team()
        deployment = _make_deployment(
            team,
            status=terminal_status,
            deployment_url="https://original.hog.dev",
        )

        mark_deployment_ready_activity(
            MarkDeploymentReadyInputs(
                deployment_id=deployment.id,
                team_id=team.id,
                deployment_url="https://override.hog.dev",
                preview_image_url="",
            ),
        )
        mark_deployment_error_activity(
            MarkDeploymentErrorInputs(
                deployment_id=deployment.id,
                team_id=team.id,
                error_message="late",
            ),
        )

        deployment.refresh_from_db()
        assert deployment.status == terminal_status
        assert deployment.deployment_url == "https://original.hog.dev"


def _build_stubs(
    *,
    build_result: BuildArtifact | Exception | None = None,
    publish_result: PublishArtifactOutput | Exception | None = None,
    preview_result: CapturePreviewOutput | Exception | None = None,
) -> tuple[list[str], list[Callable[..., Any]]]:
    """Build a set of mock activities and a shared call recorder.

    Defaults give the workflow a happy-path run end-to-end so each test only
    has to specify the activity it cares about (the failing one).
    """
    calls: list[str] = []

    @activity.defn(name="mark_deployment_started_activity")
    async def stub_started(inputs: DeploymentRefInputs) -> None:
        calls.append("started")

    @activity.defn(name="mark_deployment_building_activity")
    async def stub_building(inputs: DeploymentRefInputs) -> None:
        calls.append("building")

    @activity.defn(name="build_deployment_activity")
    async def stub_build(inputs: BuildDeploymentInputs) -> BuildArtifact:
        calls.append("build")
        if isinstance(build_result, Exception):
            raise build_result
        return build_result or BuildArtifact(
            artifact_bucket="test-bucket",
            artifact_key=f"artifacts/{inputs.deployment_id}.tar.zst",
            artifact_byte_size=1_024,
        )

    @activity.defn(name="publish_artifact_activity")
    async def stub_publish(inputs: PublishArtifactInputs) -> PublishArtifactOutput:
        calls.append(f"publish:{inputs.artifact.artifact_bucket}/{inputs.artifact.artifact_key}")
        if isinstance(publish_result, Exception):
            raise publish_result
        return publish_result or PublishArtifactOutput(deployment_url="https://test.hog.dev")

    @activity.defn(name="capture_preview_activity")
    async def stub_preview(inputs: CapturePreviewInputs) -> CapturePreviewOutput:
        calls.append("preview")
        if isinstance(preview_result, Exception):
            raise preview_result
        return preview_result or CapturePreviewOutput(preview_image_url="https://cdn/test.png")

    @activity.defn(name="mark_deployment_ready_activity")
    async def stub_ready(inputs: MarkDeploymentReadyInputs) -> None:
        calls.append(f"ready:{inputs.deployment_url}:{inputs.preview_image_url}")

    @activity.defn(name="mark_deployment_error_activity")
    async def stub_error(inputs: MarkDeploymentErrorInputs) -> None:
        calls.append(f"error:{inputs.error_message[:40]}")

    activities: list[Callable[..., Any]] = [
        stub_started,
        stub_building,
        stub_build,
        stub_publish,
        stub_preview,
        stub_ready,
        stub_error,
    ]
    return calls, activities


async def _run_workflow(
    workflow_env: WorkflowEnvironment,
    activities: list[Callable[..., Any]],
    *,
    inputs: DeployInputs | None = None,
) -> None:
    deploy_inputs = inputs or DeployInputs(deployment_id=uuid.uuid4(), team_id=1)
    task_queue = f"deployments-test-{uuid.uuid4()}"

    async with Worker(
        workflow_env.client,
        task_queue=task_queue,
        workflows=[DeployWorkflow],
        activities=activities,
        workflow_runner=UnsandboxedWorkflowRunner(),
    ):
        await workflow_env.client.execute_workflow(
            DeployWorkflow.run,
            deploy_inputs,
            id=build_deploy_workflow_id(deploy_inputs.deployment_id),
            task_queue=task_queue,
        )


@pytest.mark.asyncio
async def test_workflow_happy_path_runs_all_activities_in_order(workflow_env: WorkflowEnvironment) -> None:
    calls, activities = _build_stubs()
    deployment_id = uuid.uuid4()

    await _run_workflow(workflow_env, activities, inputs=DeployInputs(deployment_id=deployment_id, team_id=1))

    # `publish` records the artifact ref it received — confirms the workflow
    # passes the build output through unchanged rather than reconstructing it.
    assert calls == [
        "started",
        "building",
        "build",
        f"publish:test-bucket/artifacts/{deployment_id}.tar.zst",
        "preview",
        "ready:https://test.hog.dev:https://cdn/test.png",
    ]


@pytest.mark.asyncio
async def test_workflow_marks_error_when_build_fails(workflow_env: WorkflowEnvironment) -> None:
    calls, activities = _build_stubs(
        build_result=ApplicationError("railpack failed: missing package.json", non_retryable=True),
    )

    await _run_workflow(workflow_env, activities)

    assert "build" in calls
    assert any(c.startswith("error:") for c in calls)
    assert not any(c.startswith("ready") or c.startswith("publish") or c == "preview" for c in calls)


@pytest.mark.asyncio
async def test_workflow_marks_error_when_publish_fails(workflow_env: WorkflowEnvironment) -> None:
    calls, activities = _build_stubs(
        publish_result=ApplicationError("publish target rejected artifact", non_retryable=True),
    )

    await _run_workflow(workflow_env, activities)

    assert "build" in calls
    assert any(c.startswith("publish:") for c in calls)
    assert any(c.startswith("error:") for c in calls)
    assert not any(c.startswith("ready") for c in calls)


@pytest.mark.asyncio
async def test_workflow_marks_ready_with_empty_preview_when_preview_fails(
    workflow_env: WorkflowEnvironment,
) -> None:
    # Preview is best-effort — a Microlink failure shouldn't fail an
    # otherwise-successful deploy.
    calls, activities = _build_stubs(
        preview_result=ApplicationError("microlink timeout", non_retryable=True),
    )

    await _run_workflow(workflow_env, activities)

    assert "ready:https://test.hog.dev:" in calls
    assert not any(c.startswith("error:") for c in calls)


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
async def test_workflow_with_real_activities_marks_deployment_error_when_build_stub_raises(
    workflow_env: WorkflowEnvironment,
    thread_pool_executor: ThreadPoolExecutor,
) -> None:
    # End-to-end against the real activities — confirms the workflow wires
    # the build stub's NotImplementedError through to a clean `error` row
    # rather than crashing the worker. The state activities are sync and
    # need a thread pool; the build/upload/preview activities are async.
    team = await sync_to_async(_make_team)()
    deployment = await sync_to_async(_make_deployment)(team)

    task_queue = f"deployments-test-{uuid.uuid4()}"
    async with Worker(
        workflow_env.client,
        task_queue=task_queue,
        workflows=[DeployWorkflow],
        activities=ACTIVITIES,
        activity_executor=thread_pool_executor,
        workflow_runner=UnsandboxedWorkflowRunner(),
    ):
        try:
            await workflow_env.client.execute_workflow(
                DeployWorkflow.run,
                DeployInputs(deployment_id=deployment.id, team_id=team.id),
                id=build_deploy_workflow_id(deployment.id),
                task_queue=task_queue,
            )
        except WorkflowFailureError:
            # NotImplementedError surfaces as a workflow failure after retries
            # are exhausted. The error path inside the workflow still runs;
            # we assert against the deployment row regardless.
            pass

    await sync_to_async(deployment.refresh_from_db)()
    assert deployment.status == Deployment.Status.ERROR
    assert deployment.finished_at is not None
