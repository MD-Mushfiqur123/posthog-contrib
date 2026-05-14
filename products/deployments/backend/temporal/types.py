from uuid import UUID

from pydantic import BaseModel


class DeployInputs(BaseModel, frozen=True):
    """Input to DeployWorkflow.

    The deployment row is created by the API/webhook in `queued` state before
    the workflow starts; the workflow drives it through the rest of the state
    machine. Only the id + team is passed — activities re-fetch by id to keep
    the workflow payload small and the data fresh.
    """

    deployment_id: UUID
    team_id: int


class DeploymentRefInputs(BaseModel, frozen=True):
    deployment_id: UUID
    team_id: int


class BuildDeploymentInputs(BaseModel, frozen=True):
    deployment_id: UUID
    team_id: int


class BuildArtifact(BaseModel, frozen=True):
    """Opaque reference to the build output, produced by build → consumed by publish.

    The shape today (`{bucket, key, byte_size}`) is S3-tarball-flavoured because
    v1 targets static hosting on Cloudflare Pages. When we cut over to ECS the
    same type holds an image URI + digest instead. The workflow never inspects
    these fields — it just hands the artifact from build to publish — so the
    target swap is a body change, not a workflow change.

    Temporal payloads are capped at ~2 MiB; built sites can easily exceed that.
    These fields are always a *reference* to bytes living elsewhere, never
    inlined bytes.
    """

    artifact_bucket: str
    artifact_key: str
    artifact_byte_size: int


class PublishArtifactInputs(BaseModel, frozen=True):
    deployment_id: UUID
    team_id: int
    artifact: BuildArtifact


class PublishArtifactOutput(BaseModel, frozen=True):
    deployment_url: str


class CapturePreviewInputs(BaseModel, frozen=True):
    deployment_id: UUID
    team_id: int
    deployment_url: str


class CapturePreviewOutput(BaseModel, frozen=True):
    preview_image_url: str


class MarkDeploymentReadyInputs(BaseModel, frozen=True):
    deployment_id: UUID
    team_id: int
    deployment_url: str
    preview_image_url: str


class MarkDeploymentErrorInputs(BaseModel, frozen=True):
    deployment_id: UUID
    team_id: int
    error_message: str
