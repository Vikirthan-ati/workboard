import uuid
from datetime import datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

from identity.states import MAX_CHANNEL_ID_LENGTH, MAX_REASON_LENGTH

Item = TypeVar("Item")


class Page(BaseModel, Generic[Item]):
    """One page of a longer list. `total` counts every match, not just this page."""

    items: list[Item]
    total: int
    limit: int
    offset: int


class PersonResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    email: str
    slack_user_id: str
    role: str
    is_admin: bool
    read_only: bool = False
    active: bool
    team_id: uuid.UUID | None
    team_name: str | None
    # Tasks assigned to them that are not Done. Only the team members list fills it in; everywhere else it is null.
    open_task_count: int | None = None
    # The teams a next-level manager leads; empty for everyone else.
    lead_team_ids: list[uuid.UUID] = []

    @field_validator("lead_team_ids", mode="before")
    @classmethod
    def _in_a_stable_order(cls, ids):
        return sorted(ids, key=str)


class DirectorySyncResponse(BaseModel):
    """What one run of the people sync did, for the admin who pressed the button."""

    people: int  # in the Slack workspace and listable
    added: int
    reactivated: int
    deactivated: int
    deactivated_on_a_team: int
    new_admins: int
    skipped: int


class MembersAdd(BaseModel):
    """Several people onto one team in one go (the Slack channel review). All or none are added."""

    person_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    reason: str | None = Field(default=None, max_length=MAX_REASON_LENGTH)


class ChannelMemberResponse(BaseModel):
    """One person from the team's Slack channel who is in the directory. `state` says what adding them would do:
    `available` (on no team), `on_this_team`, `on_other_team` (`team_name` says which) or `unavailable` (inactive, or a
    manager, who cannot be added as a member)."""

    person: PersonResponse
    state: str
    team_name: str | None = None


class ChannelMembersResponse(BaseModel):
    channel_id: str
    members: list[ChannelMemberResponse]
    # Slack members the directory does not know (bots, guests, people not loaded): they cannot be added from here.
    not_in_directory: int


class DevAccount(BaseModel):
    """One line of the dev sign-in list. `can_sign_in` is false for people the server will refuse."""

    email: str
    name: str
    can_sign_in: bool


class TeamResponse(BaseModel):
    id: uuid.UUID
    name: str
    active: bool
    manager: PersonResponse | None
    member_count: int
    standup_channel_id: str | None = None


class TeamCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    initial_manager_person_id: uuid.UUID
    reason: str = Field(max_length=MAX_REASON_LENGTH)
    standup_channel_id: str = Field(max_length=MAX_CHANNEL_ID_LENGTH)


class StandupChannelChange(BaseModel):
    """null (or blank) clears the channel: the team then gets no suggestions."""
    standup_channel_id: str | None = Field(max_length=MAX_CHANNEL_ID_LENGTH)
    reason: str | None = Field(default=None, max_length=MAX_REASON_LENGTH)  # an admin must give one; the service checks


class TeamRename(BaseModel):
    name: str = Field(max_length=100)
    reason: str | None = Field(default=None, max_length=MAX_REASON_LENGTH)  # an admin must give one; the service checks


class TeamDelete(BaseModel):
    confirm_name: str = Field(min_length=1, max_length=100)
    reason: str = Field(max_length=MAX_REASON_LENGTH)


class ManagerChange(BaseModel):
    person_id: uuid.UUID
    reason: str = Field(max_length=MAX_REASON_LENGTH)


class MemberAdd(BaseModel):
    person_id: uuid.UUID
    reason: str | None = Field(default=None, max_length=MAX_REASON_LENGTH)


class MemberRemove(BaseModel):
    reason: str | None = Field(default=None, max_length=MAX_REASON_LENGTH)


class AdminToggle(BaseModel):
    is_admin: bool
    reason: str = Field(max_length=MAX_REASON_LENGTH)


class PersonRemoval(BaseModel):
    reason: str = Field(min_length=1, max_length=MAX_REASON_LENGTH)


class ReadOnlyToggle(BaseModel):
    read_only: bool
    reason: str | None = Field(default=None, max_length=MAX_REASON_LENGTH)


class RoleChange(BaseModel):
    """The role to move to. `team_id` selects one team; `team_ids` selects teams for a new next-level manager; `replacement_id`
    is the member who takes over when a manager steps down."""

    role: Literal["member", "manager", "next_level", "admin"]
    reason: str | None = Field(default=None, max_length=MAX_REASON_LENGTH)
    team_id: uuid.UUID | None = None
    team_ids: list[uuid.UUID] | None = Field(default=None, max_length=200)
    replacement_id: uuid.UUID | None = None


class LeadsSet(BaseModel):
    """The whole set of teams a next-level manager leads; an empty list ends all of them."""

    team_ids: list[uuid.UUID] = Field(max_length=200)
    reason: str | None = Field(default=None, max_length=MAX_REASON_LENGTH)


class AuditEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    actor_id: uuid.UUID | None
    action: str
    team_id: uuid.UUID | None
    person_id: uuid.UUID | None
    reason: str | None
    details: dict | None
    created_at: datetime
    # Looked up when the page is built, so the screen can say who did what to whom. None when that person or team no
    # longer exists and the entry does not carry its name (the log has no foreign keys, so it outlives both).
    actor_name: str | None = None
    person_name: str | None = None
    team_name: str | None = None
