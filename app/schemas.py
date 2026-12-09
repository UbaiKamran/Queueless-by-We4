from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
PriorityName = Literal["normal", "special", "emergency"]

PRIORITY_TO_INT = {"normal": 0, "special": 1, "emergency": 2}
INT_TO_PRIORITY = {v: k for k, v in PRIORITY_TO_INT.items()}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class QueueCreate(StrictModel):
    name: Name
    prefix: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z]{1,4}$")] = Field(
        description="1-4 letters A-Z; stored uppercase"
    )
    default_service_seconds: int = Field(300, ge=1, le=86_400)

    @field_validator("prefix")
    @classmethod
    def upper(cls, v: str) -> str:
        return v.upper()


class QueueOut(BaseModel):
    id: int
    name: str
    prefix: str
    default_service_seconds: int


class CounterCreate(StrictModel):
    name: Name
    queue_ids: list[int] = Field(min_length=1)

    @field_validator("queue_ids")
    @classmethod
    def dedupe(cls, v: list[int]) -> list[int]:
        return list(dict.fromkeys(v))


class CounterPatch(StrictModel):
    status: Literal["open", "closed"]


class CounterOut(BaseModel):
    id: int
    name: str
    status: str
    queue_ids: list[int]
    serving_token: str | None = None


class TicketCreate(StrictModel):
    customer_ref: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)] | None = None
    priority: PriorityName = "normal"


class CounterAction(StrictModel):
    counter_id: int


class TicketOut(BaseModel):
    token: str
    queue_id: int
    customer_ref: str | None
    priority: PriorityName
    status: str
    counter_id: int | None
    position: int | None
    ahead: int | None
    eta_seconds: int | None
    eta_reason: str | None = None
    created_at: int
    called_at: int | None
    completed_at: int | None


class StatusQueue(BaseModel):
    id: int
    name: str
    prefix: str


class StatusServing(BaseModel):
    token: str
    counter_id: int
    since: int


class StatusWaiting(BaseModel):
    token: str
    position: int
    priority: PriorityName
    eta_seconds: int | None


class StatusCounter(BaseModel):
    id: int
    name: str
    status: str
    serving_token: str | None


class StatusCounts(BaseModel):
    waiting: int
    serving: int
    served: int
    skipped: int
    cancelled: int


class QueueStatusOut(BaseModel):
    queue: StatusQueue
    open_counters: int
    eta_reason: str | None
    serving: list[StatusServing]
    waiting: list[StatusWaiting]
    counters: list[StatusCounter]
    counts: StatusCounts
