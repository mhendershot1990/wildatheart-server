"""Request/response models for users, login and passwords."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from wah_server.models.enums import Role

USERNAME = Field(pattern=r"^[a-z0-9._-]{2,32}$")
PASSWORD = Field(min_length=1, max_length=256)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    username: str
    display_name: str
    email: str | None
    role: Role
    is_active: bool
    must_change_password: bool
    last_login_at: datetime | None
    created_at: datetime
    version: int


class UserCreate(Strict):
    username: str = USERNAME
    display_name: str = Field(min_length=1, max_length=100)
    email: str | None = Field(default=None, max_length=254)
    role: Role
    password: str = PASSWORD


class UserUpdate(Strict):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    email: str | None = Field(default=None, max_length=254)
    role: Role | None = None
    is_active: bool | None = None


class LoginRequest(Strict):
    username: str = Field(min_length=1, max_length=32)
    password: str = PASSWORD


class LoginResponse(BaseModel):
    token: str
    expires_at: datetime
    must_change_password: bool
    user: UserOut


class PasswordChange(Strict):
    current_password: str = PASSWORD
    new_password: str = PASSWORD


class TemporaryPassword(BaseModel):
    user: UserOut
    temporary_password: str
