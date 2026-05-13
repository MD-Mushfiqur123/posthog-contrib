from typing import Any

import structlog
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from posthog.api.mixins import ValidatedRequest, validated_request
from posthog.api.routing import TeamAndOrgViewSetMixin
from posthog.models.integration import GitHubIntegration, Integration
from posthog.models.user import User

from products.githog.backend.logic.data_flow import compute_data_flow

from ..models import GitHogConversationMessage
from .serializers import (
    GitHogConversationListQuerySerializer,
    GitHogConversationListResponseSerializer,
    GitHogConversationMessageSerializer,
    GitHogCreateMessageResponseSerializer,
    GitHogCreateMessageSerializer,
    GitHogDataFlowQuerySerializer,
    GitHogDataFlowResponseSerializer,
    GitHogPullRequestDetailQuerySerializer,
    GitHogPullRequestDetailResponseSerializer,
    GitHogPullRequestDiffResponseSerializer,
    GitHogPullRequestListQuerySerializer,
    GitHogPullRequestListResponseSerializer,
    GitHogRepositoryListResponseSerializer,
)

logger = structlog.get_logger(__name__)


class GitHogViewSet(TeamAndOrgViewSetMixin, viewsets.ViewSet):
    scope_object = "integration"

    def _team_github_integrations(self) -> list[Integration]:
        return list(Integration.objects.filter(team_id=self.team_id, kind="github").order_by("id"))

    def _find_integration_for_repository(self, repository: str) -> tuple[Integration, str, str] | None:
        """Return (integration, owner, name) for the first team GitHub integration whose
        cached repository list contains ``repository`` (``owner/name``)."""
        if "/" not in repository:
            return None
        owner, name = repository.split("/", 1)
        for integration in self._team_github_integrations():
            github = GitHubIntegration(integration)
            try:
                cached = github.list_all_cached_repositories()
            except Exception:
                logger.warning(
                    "githog: failed to load cached repositories",
                    integration_id=integration.id,
                    exc_info=True,
                )
                continue
            if any(str(repo.get("full_name", "")).casefold() == repository.casefold() for repo in cached):
                return integration, owner, name
        return None

    @validated_request(responses={200: OpenApiResponse(response=GitHogRepositoryListResponseSerializer)})
    def list(self, request: ValidatedRequest, *args: Any, **kwargs: Any) -> Response:
        repositories: list[dict[str, Any]] = []
        seen_full_names: set[str] = set()
        for integration in self._team_github_integrations():
            github = GitHubIntegration(integration)
            try:
                cached = github.list_all_cached_repositories()
            except Exception:
                logger.warning(
                    "githog: failed to load cached repositories",
                    integration_id=integration.id,
                    exc_info=True,
                )
                continue
            for repo in cached:
                full_name = str(repo.get("full_name", ""))
                if not full_name or full_name in seen_full_names:
                    continue
                seen_full_names.add(full_name)
                owner, _, name = full_name.partition("/")
                repositories.append(
                    {
                        "id": repo.get("id"),
                        "name": repo.get("name") or name,
                        "full_name": full_name,
                        "owner": owner,
                        "integration_id": integration.id,
                    }
                )

        repositories.sort(key=lambda r: r["full_name"].casefold())
        return Response({"repositories": repositories})

    @validated_request(
        query_serializer=GitHogPullRequestListQuerySerializer,
        responses={200: OpenApiResponse(response=GitHogPullRequestListResponseSerializer)},
    )
    @action(methods=["GET"], detail=False, url_path="pull_requests")
    def pull_requests(self, request: ValidatedRequest, *args: Any, **kwargs: Any) -> Response:
        repository: str = request.validated_query_data["repository"]
        state: str = request.validated_query_data.get("state", "open")

        match = self._find_integration_for_repository(repository)
        if match is None:
            raise NotFound("No GitHub integration on this team has access to that repository")

        integration, _owner, name = match
        github = GitHubIntegration(integration)
        result = github.list_pull_requests(name, state=state)
        if not result.get("success"):
            raise ValidationError(result.get("error") or "Failed to list pull requests")

        return Response(
            {
                "repository": repository,
                "pull_requests": result.get("pull_requests", []),
            }
        )

    @extend_schema(
        parameters=[GitHogPullRequestDetailQuerySerializer],
        responses={200: GitHogPullRequestDetailResponseSerializer},
    )
    @action(methods=["GET"], detail=False, url_path="pull_request")
    def pull_request(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        query = GitHogPullRequestDetailQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        repository: str = query.validated_data["repository"]
        pr_number: int = query.validated_data["number"]

        match = self._find_integration_for_repository(repository)
        if match is None:
            raise NotFound("No GitHub integration on this team has access to that repository")
        integration, _owner, name = match

        result = GitHubIntegration(integration).get_pull_request(name, pr_number)
        if not result.get("success"):
            raise ValidationError(result.get("error") or "Failed to fetch pull request")
        result.pop("success", None)
        return Response(result)

    @extend_schema(
        parameters=[GitHogPullRequestDetailQuerySerializer],
        responses={200: GitHogPullRequestDiffResponseSerializer},
    )
    @action(methods=["GET"], detail=False, url_path="pull_request_diff")
    def pull_request_diff(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Return PR metadata + changed files + unified diff.

        Used by the agent chat widget to pipe the diff into the LLM context.
        """
        query = GitHogPullRequestDetailQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        repository: str = query.validated_data["repository"]
        number: int = query.validated_data["number"]

        match = self._find_integration_for_repository(repository)
        if match is None:
            raise NotFound("No GitHub integration on this team has access to that repository")

        integration, _owner, name = match
        github = GitHubIntegration(integration)
        result = github.get_pull_request_detail(name, number)
        if not result.get("success"):
            raise ValidationError(result.get("error") or "Failed to fetch pull request")

        return Response(
            {
                "repository": repository,
                "pull_request": result["pull_request"],
                "files": result.get("files", []),
                "diff": result.get("diff"),
            }
        )

    @extend_schema(
        parameters=[GitHogDataFlowQuerySerializer],
        responses={200: GitHogDataFlowResponseSerializer},
    )
    @action(methods=["GET"], detail=False, url_path="pull_request_data_flow")
    def pull_request_data_flow(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        query = GitHogDataFlowQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        repository: str = query.validated_data["repository"]
        pr_number: int = query.validated_data["number"]
        refresh: bool = query.validated_data.get("refresh", False)

        match = self._find_integration_for_repository(repository)
        if match is None:
            raise NotFound("No GitHub integration on this team has access to that repository")
        integration, _owner, _name = match

        try:
            row, is_cached = compute_data_flow(
                team=self.team,
                user=request.user,
                integration=integration,
                repository=repository,
                pr_number=pr_number,
                refresh=refresh,
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        return Response(
            {
                "repository": row.repository,
                "pr_number": row.pr_number,
                "head_sha": row.head_sha,
                "base_sha": row.base_sha,
                "mermaid_before": row.mermaid_before,
                "mermaid_after": row.mermaid_after,
                "steps_before": row.steps_before,
                "steps_after": row.steps_after,
                "summary": row.summary,
                "truncated": row.truncated,
                "cached": is_cached,
                "computed_at": row.updated_at,
            }
        )

    @validated_request(
        query_serializer=GitHogConversationListQuerySerializer,
        responses={200: OpenApiResponse(response=GitHogConversationListResponseSerializer)},
    )
    @action(methods=["GET"], detail=False, url_path="conversations")
    def conversations(self, request: ValidatedRequest, *args: Any, **kwargs: Any) -> Response:
        repository: str = request.validated_query_data["repository"]
        number: int = request.validated_query_data["number"]

        messages = GitHogConversationMessage.objects.filter(
            team_id=self.team_id,
            repository=repository,
            pull_request_number=number,
        ).select_related("author")

        return Response({"messages": GitHogConversationMessageSerializer(messages, many=True).data})

    @validated_request(
        GitHogCreateMessageSerializer,
        responses={201: OpenApiResponse(response=GitHogCreateMessageResponseSerializer)},
    )
    @action(methods=["POST"], detail=False, url_path="conversations/create")
    def create_conversation_message(self, request: ValidatedRequest, *args: Any, **kwargs: Any) -> Response:
        repository: str = request.validated_data["repository"]
        number: int = request.validated_data["number"]
        body: str = request.validated_data["body"]

        if self._find_integration_for_repository(repository) is None:
            raise NotFound("No GitHub integration on this team has access to that repository")

        author = request.user if isinstance(request.user, User) else None
        message = GitHogConversationMessage.objects.create(
            team_id=self.team_id,
            repository=repository,
            pull_request_number=number,
            author=author,
            body=body,
        )
        message.author = author  # avoid a second SELECT to load the relation
        return Response(
            {"message": GitHogConversationMessageSerializer(message).data},
            status=status.HTTP_201_CREATED,
        )
