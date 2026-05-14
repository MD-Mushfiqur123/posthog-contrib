from collections.abc import Callable
from typing import Any

from products.deployments.backend.temporal.activities import (
    build_deployment_activity,
    capture_preview_activity,
    mark_deployment_building_activity,
    mark_deployment_error_activity,
    mark_deployment_ready_activity,
    mark_deployment_started_activity,
    publish_artifact_activity,
)
from products.deployments.backend.temporal.workflow import DeployWorkflow

WORKFLOWS = [DeployWorkflow]
ACTIVITIES: list[Callable[..., Any]] = [
    mark_deployment_started_activity,
    mark_deployment_building_activity,
    build_deployment_activity,
    publish_artifact_activity,
    capture_preview_activity,
    mark_deployment_ready_activity,
    mark_deployment_error_activity,
]

__all__ = [
    "ACTIVITIES",
    "WORKFLOWS",
    "DeployWorkflow",
    "build_deployment_activity",
    "capture_preview_activity",
    "mark_deployment_building_activity",
    "mark_deployment_error_activity",
    "mark_deployment_ready_activity",
    "mark_deployment_started_activity",
    "publish_artifact_activity",
]
