"""Execution log format, independent from workflow/checkpoint schemas."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

LogLevel = Literal["debug", "info", "warning", "error"]
LEVELS = {"debug": 10, "info": 20, "warning": 30, "error": 40}


class ExecutionLogPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    level: LogLevel = "info"
    content_enabled: bool = False
