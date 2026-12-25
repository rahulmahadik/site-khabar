"""Phone numbers from any country, always kept as + with the country code and the number."""

import re
import unicodedata

from phonenumbers import (
    NumberParseException,
    PhoneNumberFormat,
    PhoneNumberType,
    example_number_for_type,
    format_number,
    parse,
    region_code_for_country_code,
)
from phonenumbers import is_valid_number as is_valid
from sqlmodel import Session, select

from app.models import Worker

NOT_FULL = "Type + first, then the country code, then the full number."
NO_COUNTRY = "The country code is missing. Type it in front of the number, such as +91 or +65."
TWO_COUNTRIES = "This could be a number from India or Singapore. Type it again with +91 or +65 in front."


class UnclearPhone(ValueError):
    """The message says what to type. It never holds the number."""


def tidy(given: str) -> str:
    """Only the digits and a first plus. Copied numbers can hold marks nobody sees. Words give nothing."""
    kept = "".join(
        str(int(sign)) if sign.isdecimal() else sign
        for sign in unicodedata.normalize("NFKC", given)
        if not sign.isspace() and sign not in "()[]./" and unicodedata.category(sign) not in ("Cf", "Pd")
    )
    return kept if re.fullmatch(r"\+?\d+", kept) else ""


def full(number: str) -> str:
    """The number in one form, or nothing if it cannot be a number of its country."""
    try:
        read = parse(number)
    except NumberParseException:
        return ""
    if is_valid(read):
        return format_number(read, PhoneNumberFormat.E164)
    # New number ranges reach the library late, so one as long as the country's mobile numbers is fine too.
    mobile = example_number_for_type(region_code_for_country_code(read.country_code), PhoneNumberType.MOBILE)
    return number if mobile and len(number) == len(format_number(mobile, PhoneNumberFormat.E164)) else ""


def readings(given: str) -> list[str]:
    """Every full number this could be. A number of 10 digits is first read as an Indian one."""
    number = tidy(given)
    if re.match(r"\+|00[1-9]", number):
        return [found] if (found := full(re.sub(r"^00", "+", number))) else []
    if re.fullmatch(r"0?\d{10}", number):
        indian = [f"+91{number[-10:]}"]
        if len(number) == 11:
            return indian
    else:
        indian = [f"+{number}"] if re.fullmatch(r"91\d{10}", number) else []
    abroad = full(f"+{number}") if number and not number.startswith("0") else ""
    if abroad and is_valid(parse(abroad)) and abroad not in indian:
        # A number no Indian phone can have must be from the other country.
        return [abroad] if indian and not is_valid(parse(indian[0])) else [*indian, abroad]
    return indian


def typed_phone(given: str) -> str:
    """What a person typed, or a message that says what to type instead."""
    found = readings(given)
    if len(found) > 1 and found[1].startswith("+65"):
        raise UnclearPhone(TWO_COUNTRIES)
    if found:
        return found[0]
    raise UnclearPhone(NO_COUNTRY if re.fullmatch(r"[689]\d{7}", tidy(given)) else NOT_FULL)


def spaced(phone: str) -> str:
    """Easier to read and to dial from a poster."""
    return format_number(parse(phone), PhoneNumberFormat.INTERNATIONAL) if phone else ""


def is_full(given: str) -> bool:
    try:
        return bool(typed_phone(given))
    except UnclearPhone:
        return False


def caller_phone(session: Session, given: str) -> str:
    """A caller's number can come without its plus. If it could be two numbers, the registered one is meant."""
    found = readings(given)
    if len(found) > 1:
        known = set(session.exec(select(Worker.phone).where(Worker.phone.in_(found))))
        if len(known) == 2:
            return ""
        # Phone companies send the country code, so an unknown number is taken as it came.
        return known.pop() if known else found[1]
    return without_added_code(session, found[0], tidy(given)) if found else ""


def other_country(phone: str) -> str:
    """The country code an Indian number could also begin with, if a +91 was put in front of it on the way."""
    abroad = full(f"+{phone.removeprefix('+91')}") if phone.startswith("+91") else ""
    return f"+{parse(abroad).country_code}" if abroad and is_valid(parse(abroad)) else ""


def without_added_code(session: Session, phone: str, sent: str) -> str:
    """Some phone lines put +91 or a 0 in front of a number that already has its own country code."""
    if not re.fullmatch(r"((\+|00)?910?|0)\d{10}", sent):
        return phone
    foreign = f"+{phone.removeprefix('+91')}"
    owners = list(session.exec(select(Worker.phone).where(Worker.phone.in_([phone, foreign]))))
    if not owners and not is_valid(parse(phone)):
        # No Indian phone can have this number, so the +91 was put in front of one from another country.
        return full(foreign) or phone
    if foreign not in owners:
        return phone
    if phone in owners:
        return ""
    # Two people with the foreign number leave the caller unknown.
    return foreign if len(owners) == 1 else phone
