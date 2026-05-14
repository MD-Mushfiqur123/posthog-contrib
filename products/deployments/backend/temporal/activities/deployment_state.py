from django.utils import timezone

from temporalio import activity

from posthog.models.scoping import team_scope

from products.deployments.backend.models import Deployment
from products.deployments.backend.temporal.types import (
    DeploymentRefInputs,
    MarkDeploymentErrorInputs,
    MarkDeploymentReadyInputs,
)

_TERMINAL_STATUSES = (Deployment.Status.READY, Deployment.Status.ERROR, Deployment.Status.CANCELLED)


@activity.defn
def mark_deployment_started_activity(inputs: DeploymentRefInputs) -> None:
    """Transition queued → initializing and stamp `started_at`.

    Idempotent against at-least-once retries: only acts on QUEUED. A retry
    after the row has advanced past QUEUED is a no-op so `started_at` survives.
    Goes through `.save()` (not `.update()`) so `ModelActivityMixin` emits an
    activity log entry for the transition.

    `team_scope` is set for the whole body so `ModelActivityMixin`'s internal
    `objects.filter(pk=...).first()` (the "before update" snapshot) finds the
    row — `objects` on a `ProductTeamModel` is the fail-closed scoped manager.
    """
    with team_scope(inputs.team_id):
        deployment = Deployment.objects.filter(pk=inputs.deployment_id).first()
        if deployment is None or deployment.status != Deployment.Status.QUEUED:
            return

        deployment.status = Deployment.Status.INITIALIZING
        deployment.started_at = timezone.now()
        deployment.save(update_fields=["status", "started_at"])


@activity.defn
def mark_deployment_building_activity(inputs: DeploymentRefInputs) -> None:
    """Transition initializing → building. Run as the first step of the build phase."""
    with team_scope(inputs.team_id):
        deployment = Deployment.objects.filter(pk=inputs.deployment_id).first()
        if deployment is None or deployment.status != Deployment.Status.INITIALIZING:
            return

        deployment.status = Deployment.Status.BUILDING
        deployment.save(update_fields=["status"])


@activity.defn
def mark_deployment_ready_activity(inputs: MarkDeploymentReadyInputs) -> None:
    """Transition to ready and stamp the final URLs + `finished_at`.

    Skips terminal rows so a retry past a settled outcome can't overwrite
    error / cancelled state, and so a duplicate ready transition keeps the
    original `finished_at`.
    """
    with team_scope(inputs.team_id):
        deployment = Deployment.objects.filter(pk=inputs.deployment_id).first()
        if deployment is None or deployment.status in _TERMINAL_STATUSES:
            return

        deployment.status = Deployment.Status.READY
        deployment.finished_at = timezone.now()
        deployment.deployment_url = inputs.deployment_url
        deployment.preview_image_url = inputs.preview_image_url
        deployment.save(update_fields=["status", "finished_at", "deployment_url", "preview_image_url"])


@activity.defn
def mark_deployment_error_activity(inputs: MarkDeploymentErrorInputs) -> None:
    """Transition to error with the failure reason captured on the row.

    The `error_message` lives in the activity log entry (via
    `ModelActivityMixin`) rather than on a dedicated column — the model
    doesn't carry one, and we don't want to add migrations from a temporal
    activity. Surfacing the message to the UI is a follow-up.
    """
    with team_scope(inputs.team_id):
        deployment = Deployment.objects.filter(pk=inputs.deployment_id).first()
        if deployment is None or deployment.status in _TERMINAL_STATUSES:
            return

        deployment.status = Deployment.Status.ERROR
        deployment.finished_at = timezone.now()
        deployment.save(update_fields=["status", "finished_at"])
    activity.logger.warning(
        "Deployment marked as errored",
        extra={"deployment_id": str(inputs.deployment_id), "error_message": inputs.error_message},
    )
