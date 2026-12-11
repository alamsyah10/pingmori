from typing import Literal

from pydantic import BaseModel, Field, model_validator


class MonitorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["http", "heartbeat", "job"]
    url: str | None = Field(default=None, max_length=2048)
    interval: int = Field(default=60, ge=10, le=86400)
    grace: int = Field(default=30, ge=0, le=86400)
    timeout: int = Field(default=10, ge=1, le=86400)
    queue_timeout: int = Field(default=300, ge=10, le=86400)

    @model_validator(mode="after")
    def check_config(self):
        if not self.name.strip():
            raise ValueError("Name cannot be blank")
        if self.kind == "http" and (not self.url or self.timeout > 30):
            raise ValueError("HTTP requires URL and timeout <= 30 seconds")
        if self.kind != "http" and self.url is not None:
            raise ValueError("Only HTTP monitors take URLs")
        return self


class JobInput(BaseModel):
    run_id: str = Field(min_length=1, max_length=128)
    event_id: str = Field(min_length=1, max_length=128)
    event: Literal["queued", "started", "heartbeat", "completed", "failed"]
