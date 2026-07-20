from pydantic import BaseModel, Field


class RoundCreated(BaseModel):
    round_id: str
    websocket_ticket: str
    submission_token: str
    duration_ms: int


class AnswerRequest(BaseModel):
    submission_token: str = Field(min_length=20, max_length=2048)
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)


class AnswerResult(BaseModel):
    accepted: bool = True
    correct: bool
    elapsed_ms: int
