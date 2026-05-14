from temporalio import activity

from products.deployments.backend.temporal.types import PublishArtifactInputs, PublishArtifactOutput


@activity.defn
async def publish_artifact_activity(inputs: PublishArtifactInputs) -> PublishArtifactOutput:
    """Publish the build artifact to whatever substrate serves traffic for this deployment.

    Target-agnostic by design: v1 lands on Cloudflare Pages (Direct Upload API,
    artifact is a tarball in S3); the eventual fullstack target is ECS
    (`docker push` to ECR + ECS service update, artifact is an image URI). The
    activity's contract is "consume `inputs.artifact`, return a URL users can
    hit" — the workflow stays unchanged across that swap.

    Heartbeats throughout so a stalled upstream call doesn't sit on the
    start-to-close timeout.
    """
    activity.heartbeat({"phase": "publish"})

    raise NotImplementedError(
        "publish_artifact_activity is a stub: target-substrate publishing "
        "(Cloudflare Pages Direct Upload for v1, ECS for fullstack) is not "
        "implemented yet."
    )
