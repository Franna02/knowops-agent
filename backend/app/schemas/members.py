from typing import Annotated, Literal

from pydantic import Field, SecretStr, StringConstraints, field_validator

from app.schemas.tickets import Command, VersionCommand

Role = Literal["employee", "handler", "admin"]
Roles = Annotated[list[Role], Field(min_length=1, max_length=3)]


class InviteMember(Command):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    roles: Roles

    @field_validator("email", mode="before")
    @classmethod
    def normalize(cls, value):
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("roles")
    @classmethod
    def distinct(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("角色不能重复")
        return sorted(value)


class UpdateMember(VersionCommand):
    roles: Roles
    is_active: bool = Field(strict=True)

    _distinct = field_validator("roles")(InviteMember.distinct.__func__)


class InvitationToken(Command):
    token: str = Field(min_length=20, max_length=200)


class AcceptInvitation(InvitationToken):
    display_name: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] | None
    ) = None
    password: SecretStr | None = Field(default=None, min_length=10, max_length=128)
