from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from ..models import GitHogConversationMessage


class GitHogRepositorySerializer(serializers.Serializer):
    id = serializers.IntegerField(help_text="GitHub repository ID.")
    name = serializers.CharField(help_text="Repository name without owner.")
    full_name = serializers.CharField(help_text="Repository full name in owner/name format.")
    owner = serializers.CharField(help_text="Repository owner login.")
    integration_id = serializers.IntegerField(help_text="PostHog integration ID for this repository.")


class GitHogRepositoryListResponseSerializer(serializers.Serializer):
    repositories = GitHogRepositorySerializer(many=True, help_text="Connected repositories.")


class GitHogPullRequestSerializer(serializers.Serializer):
    number = serializers.IntegerField(help_text="Pull request number.")
    title = serializers.CharField(help_text="Pull request title.")
    url = serializers.CharField(help_text="GitHub URL for this pull request.")
    state = serializers.CharField(help_text="Pull request state: open or closed.")
    head_branch = serializers.CharField(help_text="Source branch name.")
    base_branch = serializers.CharField(help_text="Target branch name.")
    created_at = serializers.CharField(help_text="ISO 8601 creation timestamp.")
    updated_at = serializers.CharField(help_text="ISO 8601 last-updated timestamp.")


class GitHogPullRequestListQuerySerializer(serializers.Serializer):
    repository = serializers.CharField(help_text="Repository in owner/repo format.")
    state = serializers.ChoiceField(
        choices=["open", "closed", "all"],
        default="open",
        required=False,
        help_text="Pull request state to filter by.",
    )


class GitHogPullRequestListResponseSerializer(serializers.Serializer):
    repository = serializers.CharField(help_text="Repository in owner/repo format.")
    pull_requests = GitHogPullRequestSerializer(many=True, help_text="Pull requests matching the filter.")


class GitHogPullRequestDetailQuerySerializer(serializers.Serializer):
    repository = serializers.CharField(help_text="Repository in owner/repo format.")
    number = serializers.IntegerField(help_text="Pull request number.")


class GitHogPullRequestFileSerializer(serializers.Serializer):
    filename = serializers.CharField()
    status = serializers.CharField()
    additions = serializers.IntegerField()
    deletions = serializers.IntegerField()
    changes = serializers.IntegerField()
    patch = serializers.CharField(allow_null=True, allow_blank=True, required=False)


class GitHogPullRequestWithDiffSerializer(serializers.Serializer):
    """PR metadata returned alongside the unified diff for the agent chat widget.

    Distinct from the leaner ``GitHogPullRequestDetailResponseSerializer`` below,
    which is for the basic PR-detail panel and does not include files/diff.
    """

    number = serializers.IntegerField()
    title = serializers.CharField()
    body = serializers.CharField(allow_blank=True)
    url = serializers.CharField()
    state = serializers.CharField()
    draft = serializers.BooleanField()
    head_branch = serializers.CharField()
    head_sha = serializers.CharField()
    base_branch = serializers.CharField()
    base_sha = serializers.CharField()
    author = serializers.CharField(allow_blank=True)
    created_at = serializers.CharField()
    updated_at = serializers.CharField()
    additions = serializers.IntegerField()
    deletions = serializers.IntegerField()
    changed_files = serializers.IntegerField()
    commits = serializers.IntegerField()


class GitHogPullRequestDiffResponseSerializer(serializers.Serializer):
    """Response for the ``pull_request_diff`` endpoint: PR meta + files + unified diff."""

    repository = serializers.CharField()
    pull_request = GitHogPullRequestWithDiffSerializer()
    files = GitHogPullRequestFileSerializer(many=True)
    diff = serializers.CharField(allow_null=True, allow_blank=True)


class GitHogPullRequestDetailResponseSerializer(serializers.Serializer):
    number = serializers.IntegerField(help_text="Pull request number.")
    title = serializers.CharField(help_text="Pull request title.")
    body = serializers.CharField(allow_blank=True, help_text="Pull request description body.")
    state = serializers.CharField(help_text="Pull request state (open, closed).")
    draft = serializers.BooleanField(help_text="True if the PR is a draft.")
    html_url = serializers.CharField(help_text="Public GitHub URL of the PR.")
    author = serializers.CharField(allow_blank=True, help_text="GitHub login of the PR author.")
    author_avatar_url = serializers.CharField(allow_blank=True, help_text="Avatar URL of the PR author.")
    head_branch = serializers.CharField(help_text="Branch the PR is merging from.")
    base_branch = serializers.CharField(help_text="Branch the PR is merging into.")
    head_sha = serializers.CharField(help_text="Commit SHA at the head of the PR.")
    base_sha = serializers.CharField(help_text="Commit SHA at the base of the PR.")
    created_at = serializers.CharField(allow_blank=True, help_text="ISO 8601 creation timestamp.")
    updated_at = serializers.CharField(allow_blank=True, help_text="ISO 8601 last-update timestamp.")
    merged_at = serializers.CharField(
        allow_blank=True, allow_null=True, required=False, help_text="ISO 8601 merge timestamp, or null."
    )


class GitHogDataFlowQuerySerializer(serializers.Serializer):
    repository = serializers.CharField(help_text="Repository in owner/repo format.")
    number = serializers.IntegerField(help_text="Pull request number.")
    refresh = serializers.BooleanField(
        default=False,
        required=False,
        help_text="If true, bypass cache and force a fresh LLM call.",
    )


class GitHogDataFlowStepSerializer(serializers.Serializer):
    title = serializers.CharField(help_text="Short imperative phrase for this step.")
    file = serializers.CharField(help_text="Relative file path this step lives in.", allow_blank=True)
    detail = serializers.CharField(help_text="One sentence describing what happens in this step.", allow_blank=True)


class GitHogDataFlowResponseSerializer(serializers.Serializer):
    repository = serializers.CharField(help_text="Repository in owner/repo format.")
    pr_number = serializers.IntegerField(help_text="Pull request number.")
    head_sha = serializers.CharField(help_text="Commit SHA at the PR head when the flow was computed.")
    base_sha = serializers.CharField(help_text="Commit SHA at the PR base when the flow was computed.")
    mermaid_before = serializers.CharField(
        help_text="Mermaid sequenceDiagram representing the execution flow BEFORE the change.",
        allow_blank=True,
    )
    mermaid_after = serializers.CharField(
        help_text="Mermaid sequenceDiagram representing the execution flow AFTER the change.",
        allow_blank=True,
    )
    steps_before = GitHogDataFlowStepSerializer(many=True, help_text="Ordered execution-flow steps BEFORE the change.")
    steps_after = GitHogDataFlowStepSerializer(many=True, help_text="Ordered execution-flow steps AFTER the change.")
    summary = serializers.CharField(help_text="LLM-generated summary of how the flow changed.", allow_blank=True)
    truncated = serializers.BooleanField(help_text="True if file content was truncated for the LLM prompt.")
    cached = serializers.BooleanField(
        help_text="True if the response was served from cache (no LLM call this request)."
    )
    computed_at = serializers.DateTimeField(help_text="When this data-flow row was last (re)computed.")


class GitHogConversationMessageSerializer(serializers.ModelSerializer):
    author_name = serializers.SerializerMethodField(help_text="Display name of the message author.")

    class Meta:
        model = GitHogConversationMessage
        fields = ["id", "author_name", "body", "created_at"]
        extra_kwargs = {
            "body": {"help_text": "Message body text."},
            "created_at": {"help_text": "ISO 8601 creation timestamp."},
        }

    @extend_schema_field(serializers.CharField())
    def get_author_name(self, obj: GitHogConversationMessage) -> str:
        if obj.author:
            return obj.author.get_full_name() or obj.author.email
        return "Unknown"


class GitHogConversationListQuerySerializer(serializers.Serializer):
    repository = serializers.CharField(help_text="Repository in owner/name format.")
    number = serializers.IntegerField(help_text="Pull request number.")


class GitHogConversationListResponseSerializer(serializers.Serializer):
    messages = GitHogConversationMessageSerializer(many=True, help_text="Conversation messages in chronological order.")


class GitHogCreateMessageSerializer(serializers.Serializer):
    repository = serializers.CharField(help_text="Repository in owner/name format.")
    number = serializers.IntegerField(help_text="Pull request number.")
    body = serializers.CharField(help_text="Message body text.")


class GitHogCreateMessageResponseSerializer(serializers.Serializer):
    message = GitHogConversationMessageSerializer(help_text="The newly created message.")
