"""Admin endpoints: users, API keys, workstations, audit log (dev-docs/04 Administration)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import if_match, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.schemas import admin as s
from wah_server.schemas.users import TemporaryPassword, UserCreate, UserOut, UserUpdate
from wah_server.services import api_keys, users, workstations

router = APIRouter(prefix="/admin", tags=["admin"])
UsersAdmin = Annotated[Principal, Depends(require("users.manage"))]
KeysAdmin = Annotated[Principal, Depends(require("api_keys.manage"))]
WorkstationsAdmin = Annotated[Principal, Depends(require("workstations.manage"))]
Version = Annotated[int | None, Depends(if_match)]


@router.get("/users", response_model=list[UserOut])
def list_users(_: UsersAdmin) -> list[UserOut]:
    with transaction(write=False) as db:
        return [UserOut.model_validate(u) for u in users.list_users(db)]


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, principal: UsersAdmin) -> UserOut:
    with transaction(write=True) as db:
        return UserOut.model_validate(users.create_user(db, principal.actor, body))


@router.patch("/users/{uuid}", response_model=UserOut)
def update_user(uuid: str, body: UserUpdate, principal: UsersAdmin, version: Version) -> UserOut:
    with transaction(write=True) as db:
        return UserOut.model_validate(users.update_user(db, principal.actor, uuid, body, version))


@router.post("/users/{uuid}/reset-password", response_model=TemporaryPassword)
def reset_password(uuid: str, principal: UsersAdmin) -> TemporaryPassword:
    with transaction(write=True) as db:
        user, temporary = users.reset_password(db, principal.actor, uuid)
        return TemporaryPassword(user=UserOut.model_validate(user), temporary_password=temporary)


@router.get("/api-keys", response_model=list[s.ApiKeyOut])
def list_api_keys(_: KeysAdmin) -> list[s.ApiKeyOut]:
    with transaction(write=False) as db:
        return [s.ApiKeyOut.model_validate(k) for k in api_keys.list_api_keys(db)]


@router.post("/api-keys", response_model=s.ApiKeyCreated, status_code=201)
def create_api_key(body: s.ApiKeyCreate, principal: KeysAdmin) -> s.ApiKeyCreated:
    with transaction(write=True) as db:
        key, full_key = api_keys.create_api_key(db, principal.actor, body)
        return s.ApiKeyCreated(api_key=s.ApiKeyOut.model_validate(key), key=full_key)


@router.post("/api-keys/{uuid}/revoke", response_model=s.ApiKeyOut)
def revoke_api_key(uuid: str, principal: KeysAdmin) -> s.ApiKeyOut:
    with transaction(write=True) as db:
        return s.ApiKeyOut.model_validate(api_keys.revoke_api_key(db, principal.actor, uuid))


@router.get("/workstations", response_model=list[s.WorkstationOut])
def list_workstations(_: WorkstationsAdmin) -> list[s.WorkstationOut]:
    with transaction(write=False) as db:
        return [s.WorkstationOut.model_validate(w) for w in workstations.list_workstations(db)]


@router.post("/workstations", response_model=s.WorkstationOut, status_code=201)
def create_workstation(body: s.WorkstationCreate, principal: WorkstationsAdmin) -> s.WorkstationOut:
    with transaction(write=True) as db:
        workstation = workstations.create_workstation(db, principal.actor, body)
        return s.WorkstationOut.model_validate(workstation)


@router.patch("/workstations/{uuid}", response_model=s.WorkstationOut)
def update_workstation(
    uuid: str, body: s.WorkstationUpdate, principal: WorkstationsAdmin, version: Version
) -> s.WorkstationOut:
    with transaction(write=True) as db:
        workstation = workstations.update_workstation(db, principal.actor, uuid, body, version)
        return s.WorkstationOut.model_validate(workstation)
