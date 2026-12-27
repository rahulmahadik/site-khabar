"""In the demo nobody gives the number of a real phone. Only sample numbers are taken, in every form and in every talk."""

import re
import secrets
from uuid import UUID

from fastapi import Request
from pydantic import ValidationInfo
from starlette.datastructures import FormData

from app.phones import full, tidy
from app.spoken_numbers import digit_runs

ONLY_SAMPLES = "Only sample numbers work in the demo. Type one that begins with 0000, such as 0000 200 081."
# No phone in India has a number that begins like this.
MADE_UP = "0000"
GAP = r"[ .\-]?"
MOBILE = rf"(?:(?:00)?91{GAP}|0{GAP})?[6-9](?:{GAP}\d){{9}}"
LANDLINE = rf"0[1-9]\d{{1,3}}{GAP}\d{{6,8}}|[1-5]\d{{9}}(?<!000)"
# Sums also have eight digits, but they end with zeros.
SINGAPORE = rf"[689]\d{{3}}{GAP}\d{{4}}(?<!000)"
REAL = re.compile(rf"(?<!\d)(?:{MOBILE}|{LANDLINE}|{SINGAPORE})(?!\d)")
WITH_A_CODE = re.compile(r"\+\d[\d .()\-]{6,}\d")


# Nobody types there. A phone line sends the number of whoever calls.
FROM_A_PHONE_LINE = ("/tools", "/hooks", "/cowork")


class RealNumber(Exception):
    pass


def sample_phone() -> str:
    """The people of the sample site have other numbers, so nobody is mixed up with them."""
    return f"+9100002{secrets.randbelow(100_000):05d}"


def is_sample(phone: str) -> bool:
    return phone.removeprefix("+91").startswith(MADE_UP)


def real_number_in(words: str) -> bool:
    """Typed in one piece or in groups, with a country code, or said digit by digit."""
    plain = "".join(str(int(sign)) if sign.isdecimal() else sign for sign in words)
    if REAL.search(plain) or any(re.fullmatch(MOBILE, run) for run in digit_runs(plain)):
        return True
    return any((phone := full(tidy(found))) and not is_sample(phone) for found in WITH_A_CODE.findall(plain))


def only_a_sample(phone: str, info: ValidationInfo) -> str:
    """For the forms with a field for a phone number, which show the message at the field."""
    if phone and info.context and info.context["demo"] and not is_sample(phone):
        raise ValueError(ONLY_SAMPLES)
    return phone


def is_id(text: str) -> bool:
    try:
        return bool(UUID(text))
    except ValueError:
        return False


def texts(given) -> list[str]:
    if isinstance(given, str):
        return [] if is_id(given) else [given]
    inside = given.values() if isinstance(given, dict) else given if isinstance(given, list) else []
    return [text for one in inside for text in texts(one)]


async def no_real_numbers(request: Request) -> None:
    """Looks at everything that is sent, so a new form cannot forget it."""
    if not request.app.state.demo or request.url.path.startswith(FROM_A_PHONE_LINE):
        return
    given = list(request.query_params.values())
    if request.method == "POST":
        if request.headers.get("content-type", "").startswith("application/json"):
            try:
                given.append(await request.json())
            except ValueError:
                return
        else:
            form: FormData = await request.form()
            # The page to go back to can hold the ID of a call, and its digits are no phone number.
            given += [value for key, value in form.multi_items() if key not in ("phone", "back")]
    if any(real_number_in(text) for text in texts(given)):
        raise RealNumber
