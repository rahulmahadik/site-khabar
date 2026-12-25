"""Reads what the phone agent sends. Every field can arrive as text, empty, or not at all.

A clear value gets its type. An empty one counts as not said. Anything else is noted in `unclear`,
so the caller is asked again and nothing is guessed.
"""

import re
from typing import Annotated, Any

from fastapi import Depends, Request
from pydantic import BaseModel, BeforeValidator, PrivateAttr, ValidationError

NOT_SAID = {"", "none", "null", "undefined", "not_said", "not said"}
YES_NO = {"true": True, "yes": True, "1": True, "false": False, "no": False, "0": False}
# Longer numbers are not something a worker says.
NUMBER = re.compile(r"(\d{1,9}|\d{1,3}(?:,\d{2,3})*,\d{3})(\.\d+)?")


def text(given: Any) -> str:
    """An ID or a phone number can arrive as 1001, 1001.0 or "1001.0"."""
    if not isinstance(given, str | int | float):
        raise ValueError("not text")
    said = str(given).strip()
    return said.partition(".")[0] if re.fullmatch(r"\+?\d+\.0+", said) else said


def number(given: Any) -> float:
    found = NUMBER.fullmatch(text(given))
    if not found or len(found[1].replace(",", "")) > 9:
        raise ValueError("not a number")
    return float(found[0].replace(",", ""))


def whole_number(given: Any) -> int:
    value = number(given)
    if value % 1:
        raise ValueError("not a whole number")
    return int(value)


def yes_no(given: Any) -> bool:
    said = text(given).lower()
    if said not in YES_NO:
        raise ValueError("neither yes nor no")
    return YES_NO[said]


def danger(given: Any) -> bool:
    """Only a clear no takes the danger away."""
    return str(given).strip().lower() not in ("false", "no")


def choice(given: Any) -> str:
    return re.sub(r"[\s_-]+", "_", text(given).lower())


Text = Annotated[str, BeforeValidator(text)]
Number = Annotated[float, BeforeValidator(number)]
WholeNumber = Annotated[int, BeforeValidator(whole_number)]
YesNo = Annotated[bool, BeforeValidator(yes_no)]
Danger = Annotated[bool, BeforeValidator(danger)]
Choice = BeforeValidator(choice)


def short(length: int):
    """Text that is cut and never refused for being long."""
    return Annotated[str, BeforeValidator(lambda given: text(given)[:length])]


class AgentBody(BaseModel):
    """Every field needs a default, because every field can be missing."""

    _unclear: set[str] = PrivateAttr(default_factory=set)

    @property
    def unclear(self) -> set[str]:
        return self._unclear


async def fields_of(request: Request) -> dict:
    try:
        given = await request.json()
    except (ValueError, RecursionError):
        return {}
    given = given if isinstance(given, dict) else {}
    return {key: value for key, value in given.items() if str(value).strip().lower() not in NOT_SAID}


def understand[T: AgentBody](shape: type[T], given: dict) -> T:
    unclear = set()
    try:
        body = shape.model_validate(given)
    except ValidationError as error:
        unclear = {problem["loc"][0] for problem in error.errors()}
        body = shape.model_validate({key: value for key, value in given.items() if key not in unclear})
    body._unclear |= unclear
    return body


def sent(shape: type[AgentBody]):
    async def read(request: Request):
        return understand(shape, await fields_of(request))

    return Depends(read)
