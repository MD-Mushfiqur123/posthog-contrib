import datetime as dt
from uuid import UUID

from temporalio.common import RetryPolicy

DEPLOY_WORKFLOW_NAME = "deployments-deploy"


def build_deploy_workflow_id(deployment_id: UUID) -> str:
    """Deterministic Temporal workflow id for one deployment row.

    Using the deployment id as the workflow id makes accidental double-starts
    (e.g. a webhook retry) a Temporal `WorkflowAlreadyStartedError` rather
    than a duplicate hogbox spin-up.
    """
    return f"{DEPLOY_WORKFLOW_NAME}-{deployment_id}"


STATE_ACTIVITY_TIMEOUT = dt.timedelta(seconds=30)

STATE_ACTIVITY_RETRY = RetryPolicy(
    initial_interval=dt.timedelta(seconds=1),
    maximum_interval=dt.timedelta(seconds=10),
    maximum_attempts=5,
)

BUILD_ACTIVITY_TIMEOUT = dt.timedelta(minutes=30)
BUILD_ACTIVITY_HEARTBEAT_TIMEOUT = dt.timedelta(seconds=60)

# Build failures are usually deterministic (bad code, missing deps) — retrying
# the same input rarely succeeds and burns hogbox time. Cap aggressively; a
# user-fixable failure should surface as `error` quickly so they can push a
# fix, not be hidden behind hours of retries.
BUILD_ACTIVITY_RETRY = RetryPolicy(
    initial_interval=dt.timedelta(seconds=5),
    maximum_interval=dt.timedelta(seconds=30),
    maximum_attempts=2,
    non_retryable_error_types=["BuildFailedError"],
)

PUBLISH_ACTIVITY_TIMEOUT = dt.timedelta(minutes=10)
PUBLISH_ACTIVITY_HEARTBEAT_TIMEOUT = dt.timedelta(seconds=30)

PUBLISH_ACTIVITY_RETRY = RetryPolicy(
    initial_interval=dt.timedelta(seconds=2),
    maximum_interval=dt.timedelta(seconds=30),
    maximum_attempts=5,
)

PREVIEW_ACTIVITY_TIMEOUT = dt.timedelta(minutes=2)

# Preview capture is best-effort — the workflow swallows failures rather than
# blocking a successful deploy. Few retries keep the workflow snappy.
PREVIEW_ACTIVITY_RETRY = RetryPolicy(
    initial_interval=dt.timedelta(seconds=2),
    maximum_interval=dt.timedelta(seconds=10),
    maximum_attempts=3,
)
