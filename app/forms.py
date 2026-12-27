from typing import Annotated

from fastapi import Depends, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, ValidationError
from starlette.datastructures import FormData

MAX_AUDIO_BYTES = 5 * 1024 * 1024
MAX_PARTS = 6
WORDS = {
    "string_too_short": "Fill this in.",
    "missing": "Fill this in.",
    "string_too_long": "This is too long.",
    "greater_than": "Enter a number above zero.",
    "greater_than_equal": "Enter zero or more.",
    "int_parsing": "Enter a whole number.",
    "less_than_equal": "That number is too large.",
    "string_pattern_mismatch": "Enter a time such as 08:30.",
    "literal_error": "Choose one from the list.",
}


async def read_form(request: Request) -> FormData:
    return await request.form()


Given = Annotated[FormData, Depends(read_form)]


class ConsoleForm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


def check[T: ConsoleForm](shape: type[T], given: FormData, demo: bool = False) -> tuple[T | None, dict[str, str]]:
    """Returns the checked form, or a plain message for each field that is wrong."""
    try:
        return shape.model_validate(dict(given), context={"demo": demo}), {}
    except ValidationError as error:
        problems = {}
        for item in error.errors():
            plain = str(item["ctx"]["error"]) if item["type"] == "value_error" else "Check this."
            problems[str(item["loc"][0])] = WORDS.get(item["type"], plain)
        return None, problems


def typed_words(request: Request, words: Annotated[str, Form(max_length=300)] = "") -> str:
    """Typing instead of speaking is there for people who try the demo. A real worker only speaks."""
    return " ".join(words.split()) if request.app.state.demo else ""


Typed = Annotated[str, Depends(typed_words)]


def read_parts(audio: list[UploadFile]) -> list[tuple[bytes, str]]:
    """A long recording comes in parts, because Sarvam hears up to 30 seconds at a time."""
    if len(audio) > MAX_PARTS:
        raise HTTPException(413, "The recording is too long")
    return [read_recording(part) for part in audio or [None]]


def read_recording(audio: UploadFile | None) -> tuple[bytes, str]:
    recording = audio.file.read(MAX_AUDIO_BYTES + 1) if audio else b""
    if not recording:
        raise HTTPException(422, "The recording is empty")
    if len(recording) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "The recording is too long")
    return recording, (audio.content_type or "audio/webm").split(";")[0]
