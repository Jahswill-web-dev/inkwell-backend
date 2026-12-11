import pytest
from pydantic import ValidationError

from app.schemas.client_interview_questions import (
    GeneratedClientInterviewQuestion,
)


def test_accepts_spoken_interview_prompt_without_question_mark() -> None:
    question = GeneratedClientInterviewQuestion.model_validate(
        {"question": "Tell me about the toughest customer objection you faced"}
    )

    assert question.question == "Tell me about the toughest customer objection you faced"


def test_rejects_multiline_interview_prompt() -> None:
    with pytest.raises(ValidationError, match="Question must not contain line breaks"):
        GeneratedClientInterviewQuestion.model_validate(
            {"question": "Tell me about the customer\nchallenge you solved"}
        )
