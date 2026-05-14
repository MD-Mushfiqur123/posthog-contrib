from temporalio import activity

from products.deployments.backend.temporal.types import BuildArtifact, BuildDeploymentInputs


class BuildFailedError(Exception):
    """User-fixable build failure — bad code, missing deps, failing script.

    Marked non-retryable on the workflow's retry policy: re-running the same
    inputs would produce the same failure and burn hogbox time. The user
    needs to push a fix or trigger a redeploy.
    """


@activity.defn
async def build_deployment_activity(inputs: BuildDeploymentInputs) -> BuildArtifact:
    """Build the user's site in an isolated hogbox and produce a publishable artifact.

    Planned shape (not yet wired). Two target-specific tails branch off the
    same provision-clone-build trunk; the `BuildArtifact` returned changes shape
    but the workflow doesn't care:

      Shared trunk:
        1. Provision a hogbox via the hogland HTTP API (~5-9s startup).
        2. Restore a per-repo snapshot if one exists — caches dependencies
           and (for the image target) BuildKit layer cache between builds.
        3. SSH/exec: shallow clone the repo using a short-lived GitHub App
           token scoped to that repo only.
        4. Snapshot post-install for the next build (best-effort).

      Static-site tail (v1, CF Pages target):
        5. Run user-configured install/build commands (defaults: `npm ci` +
           the build script declared on the project).
        6. Tar the configured output dir and `scp` it to S3.
        7. Return `BuildArtifact(bucket, key, byte_size)` pointing at the tarball.

      Image tail (later, ECS target):
        5. Run `railpack build` (or equivalent) inside the hogbox to produce
           an OCI image via rootless BuildKit.
        6. `docker push` to ECR.
        7. Return `BuildArtifact` with the image URI + digest.

      Cleanup:
        8. DELETE the hogbox.

    Returns a reference to the artifact in object storage / a registry —
    never the bytes themselves. Built sites and images both routinely exceed
    Temporal's ~2 MiB payload cap.
    """
    activity.heartbeat({"phase": "build"})

    raise NotImplementedError(
        "build_deployment_activity is a stub: hogland provisioning, "
        "framework-aware build orchestration, and artifact upload are not "
        "implemented yet."
    )
