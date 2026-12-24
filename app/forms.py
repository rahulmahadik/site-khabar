from typing import Annotated

from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, ValidationError
from starlette.datastructures import FormData

WORDS = {
    "string_too_short": "Fill this in.",
    "missing": "Fill this in.",
    "string_too_long": "This is too long.",
    "greater_than": "Enter a number above zero.",
    "greater_than_equal": "Enter zero or more.",
    "int_parsing": "Enter a whole number.",
    "less_than_equal": "That number is too large.",
    "literal_error": "Choose one from the list.",
}


async def read_form(request: Request) -> FormData:
    return await request.form()


Given = Annotated[FormData, Depends(read_form)]


class ConsoleForm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


def check[T: ConsoleForm](shape: type[T], given: FormData) -> tuple[T | None, dict[str, str]]:
    """Returns the checked form, or a plain message for each field that is wrong."""
    try:
        return shape.model_validate(dict(given)), {}
    except ValidationError as error:
        problems = {}
        for item in error.errors():
            plain = str(item["ctx"]["error"]) if item["type"] == "value_error" else "Check this."
            problems[str(item["loc"][0])] = WORDS.get(item["type"], plain)
        return None, problems
