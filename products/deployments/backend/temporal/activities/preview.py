from temporalio import activity

from products.deployments.backend.temporal.types import CapturePreviewInputs, CapturePreviewOutput


@activity.defn
async def capture_preview_activity(inputs: CapturePreviewInputs) -> CapturePreviewOutput:
    """Ask Microlink for a screenshot of the live deployment URL.

    Planned shape (not yet wired):
      1. Hit Microlink's screenshot endpoint with the deployment URL.
      2. Persist the returned image to object storage under a team-scoped key.
      3. Return the public URL.

    Failures here are non-fatal: the workflow swallows them and marks the
    deployment ready without a preview. `refresh-preview` lets users retry
    later without re-running the build.
    """
    raise NotImplementedError(
        "capture_preview_activity is a stub: Microlink screenshot capture is not implemented yet."
    )
