from pydantic import BaseModel, Field


class RoundCreated(BaseModel):
    round_id: str
    websocket_ticket: str
    submission_token: str
    answer_count: int = 4
    duration_ms: int


class AnswerRequest(BaseModel):
    submission_token: str = Field(min_length=20, max_length=2048)
    choice_index: int = Field(ge=0, le=3)


class AnswerResult(BaseModel):
    accepted: bool = True
    correct: bool
    elapsed_ms: int
