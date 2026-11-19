"""What every tracker client exposes, and the values that cross the client boundary."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol

WorkItemType = Literal["task", "bug", "story", "feature"]
Priority = Literal["critical", "high", "medium", "low"]


@dataclass(frozen=True)
class Connection:
    """A successful connection check: the account's display name and non-secret settings."""

    display_name: str
    config: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ExternalProject:
    """A project in a tracker (a Linear team for Linear). ``id`` is what pushes target."""

    id: str
    name: str
    key: str | None = None
    url: str = ""
    description: str = ""


@dataclass(frozen=True)
class WorkItemPayload:
    """A work item to create in a tracker, independent of any tracker's format."""

    title: str
    description: str = ""
    acceptance_criteria: str = ""
    type: WorkItemType = "task"
    priority: Priority = "medium"
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExternalRef:
    """The created item: tracker id, human key where the tracker has one (``WEB-7``), browser URL."""

    id: str
    key: str | None
    url: str


class TrackerClient(Protocol):
    provider: str

    def test_connection(self) -> Connection:
        """Check the credentials; raises ``ProviderRejected`` (422) or ``UpstreamError`` (502)."""
        ...

    def list_projects(self) -> list[ExternalProject]: ...

    def create_work_item(self, project_ref: str, payload: WorkItemPayload) -> ExternalRef:
        """Create the item in the project whose ``ExternalProject.id`` is ``project_ref``."""
        ...


def description_with_acceptance(payload: WorkItemPayload) -> str:
    """The description followed by the acceptance criteria (when not already part of it)."""
    description = payload.description.strip()
    acceptance = payload.acceptance_criteria.strip()
    if acceptance and acceptance not in description:
        return f"{description}\n\nAcceptance criteria:\n{acceptance}".strip()
    return description


def clean_tags(tags: tuple[str, ...]) -> list[str]:
    seen: list[str] = []
    for tag in (t.strip() for t in tags):
        if tag and tag not in seen:
            seen.append(tag)
    return seen
