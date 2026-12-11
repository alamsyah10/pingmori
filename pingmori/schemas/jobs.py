from typing import Literal

from pydantic import BaseModel, Field


class JobInput(BaseModel):
    run_id: str = Field(min_length=1, max_length=128)
    event_id: str = Field(min_length=1, max_length=128)
    event: Literal["queued", "started", "heartbeat", "completed", "failed"]
