import temporalio.workflow as wf
from temporalio.exceptions import ActivityError, ApplicationError

from posthog.temporal.common.base import PostHogWorkflow

with wf.unsafe.imports_passed_through():
    from products.deployments.backend.temporal.activities import (
        build_deployment_activity,
        capture_preview_activity,
        mark_deployment_building_activity,
        mark_deployment_error_activity,
        mark_deployment_ready_activity,
        mark_deployment_started_activity,
        publish_artifact_activity,
    )

from products.deployments.backend.temporal.constants import (
    BUILD_ACTIVITY_HEARTBEAT_TIMEOUT,
    BUILD_ACTIVITY_RETRY,
    BUILD_ACTIVITY_TIMEOUT,
    DEPLOY_WORKFLOW_NAME,
    PREVIEW_ACTIVITY_RETRY,
    PREVIEW_ACTIVITY_TIMEOUT,
    PUBLISH_ACTIVITY_HEARTBEAT_TIMEOUT,
    PUBLISH_ACTIVITY_RETRY,
    PUBLISH_ACTIVITY_TIMEOUT,
    STATE_ACTIVITY_RETRY,
    STATE_ACTIVITY_TIMEOUT,
)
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


@wf.defn(name=DEPLOY_WORKFLOW_NAME)
class DeployWorkflow(PostHogWorkflow):
    """Build a user's site in an isolated hogbox and publish it to the target substrate.

    Target-agnostic: v1 publishes to Cloudflare Pages (static), eventual
    fullstack lands on ECS. The activity bodies change between targets; the
    workflow shape doesn't — it just hands the opaque `BuildArtifact` from
    build to publish.

    The state machine writes back to the `Deployment` row at every transition,
    so the UI reflects progress without polling Temporal. Build/publish/preview
    failures are caught and routed through `mark_deployment_error_activity`
    rather than re-raised — the deployment row is the source of truth for
    success/failure, and re-raising would trigger workflow-level retries that
    duplicate hogbox spend.
    """

    inputs_cls = DeployInputs

    @wf.run
    async def run(self, inputs: DeployInputs) -> None:
        ref = DeploymentRefInputs(deployment_id=inputs.deployment_id, team_id=inputs.team_id)

        try:
            await wf.execute_activity(
                mark_deployment_started_activity,
                ref,
                start_to_close_timeout=STATE_ACTIVITY_TIMEOUT,
                retry_policy=STATE_ACTIVITY_RETRY,
            )

            await wf.execute_activity(
                mark_deployment_building_activity,
                ref,
                start_to_close_timeout=STATE_ACTIVITY_TIMEOUT,
                retry_policy=STATE_ACTIVITY_RETRY,
            )

            artifact: BuildArtifact = await wf.execute_activity(
                build_deployment_activity,
                BuildDeploymentInputs(deployment_id=inputs.deployment_id, team_id=inputs.team_id),
                start_to_close_timeout=BUILD_ACTIVITY_TIMEOUT,
                heartbeat_timeout=BUILD_ACTIVITY_HEARTBEAT_TIMEOUT,
                retry_policy=BUILD_ACTIVITY_RETRY,
            )

            publish: PublishArtifactOutput = await wf.execute_activity(
                publish_artifact_activity,
                PublishArtifactInputs(
                    deployment_id=inputs.deployment_id,
                    team_id=inputs.team_id,
                    artifact=artifact,
                ),
                start_to_close_timeout=PUBLISH_ACTIVITY_TIMEOUT,
                heartbeat_timeout=PUBLISH_ACTIVITY_HEARTBEAT_TIMEOUT,
                retry_policy=PUBLISH_ACTIVITY_RETRY,
            )

            preview_image_url = ""
            try:
                preview: CapturePreviewOutput = await wf.execute_activity(
                    capture_preview_activity,
                    CapturePreviewInputs(
                        deployment_id=inputs.deployment_id,
                        team_id=inputs.team_id,
                        deployment_url=publish.deployment_url,
                    ),
                    start_to_close_timeout=PREVIEW_ACTIVITY_TIMEOUT,
                    retry_policy=PREVIEW_ACTIVITY_RETRY,
                )
                preview_image_url = preview.preview_image_url
            except (ActivityError, ApplicationError) as e:
                # Preview is cosmetic — a Microlink hiccup shouldn't fail a
                # successful deploy. `refresh-preview` lets users retry later.
                wf.logger.warning(
                    "Preview capture failed; marking deployment ready without preview",
                    deployment_id=str(inputs.deployment_id),
                    error=str(e),
                )

            await wf.execute_activity(
                mark_deployment_ready_activity,
                MarkDeploymentReadyInputs(
                    deployment_id=inputs.deployment_id,
                    team_id=inputs.team_id,
                    deployment_url=publish.deployment_url,
                    preview_image_url=preview_image_url,
                ),
                start_to_close_timeout=STATE_ACTIVITY_TIMEOUT,
                retry_policy=STATE_ACTIVITY_RETRY,
            )
        except (ActivityError, ApplicationError) as e:
            await wf.execute_activity(
                mark_deployment_error_activity,
                MarkDeploymentErrorInputs(
                    deployment_id=inputs.deployment_id,
                    team_id=inputs.team_id,
                    error_message=_truncate_error(str(e)),
                ),
                start_to_close_timeout=STATE_ACTIVITY_TIMEOUT,
                retry_policy=STATE_ACTIVITY_RETRY,
            )


_MAX_ERROR_MESSAGE_LENGTH = 2000


def _truncate_error(message: str) -> str:
    if len(message) <= _MAX_ERROR_MESSAGE_LENGTH:
        return message
    return message[: _MAX_ERROR_MESSAGE_LENGTH - 1] + "…"
