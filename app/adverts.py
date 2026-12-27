"""Advertisements for the flats: what each one brings, and short texts that only the manager can approve."""

import re
from base64 import b64decode, b64encode
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import Field, field_validator, model_validator
from sqlmodel import Session, delete, select, update

from app.audit import Who, note
from app.auth import manager_only, not_for_guests, signed_in
from app.deps import Db, Voice
from app.forms import ConsoleForm, Given, check
from app.languages import ENGLISH, NAMES
from app.models import Ad, Campaign, Enquiry, SalesProject
from app.rules import digits_in
from app.sales_talk import flat, line, sum_in_words
from app.sarvam import Sarvam, SarvamUnavailable
from app.spoken_numbers import one_by_one
from app.templating import templates
from app.topics import Shape

router = APIRouter(prefix="/sales/adverts", dependencies=[Depends(signed_in), Depends(not_for_guests)])
MOST_RUPEES = 100_000_000
LONGEST = 350
TRIES = 2
# Added to the id, so no code is a number people know, such as 100, 108 or 112.
FIRST_CODE = 200
# Words that promise something the facts sheet does not say.
PROMISES = re.compile(r"\b(guarantee\w*|assured?|discount\w*|free|cheapest|lowest|best|no\.? ?1|limited|hurry|last chance|returns?|profit|investment|sure)\b", re.IGNORECASE)


class AdShape(Shape):
    text: str = ""


INSTRUCTIONS = (
    "Write the text of a short radio or loudspeaker advertisement in simple English for a building project where flats are sold. Two or three short "
    "sentences, at most 40 words, warm and plain. Use only the facts in the user message. Every price is said as 'from'. Promise nothing: no "
    "discount, no guarantee, no 'best' or 'cheapest', no hurry, no profit. Say nothing about schools, stations, parks, water or anything else that "
    "is not in the facts. Write numbers as digits. Do not write the RERA number, a phone number or a date, they are added later."
)


class CampaignForm(ConsoleForm):
    name: str = Field(min_length=1, max_length=60)
    company: str = Field(min_length=1, max_length=60)
    place: str = Field(min_length=1, max_length=80)
    language: str = "hi-IN"
    starts: date
    ends: date
    cost: str = Field(max_length=20)

    @field_validator("language")
    @classmethod
    def known(cls, given: str) -> str:
        if given not in NAMES:
            raise ValueError("Choose one from the list.")
        return given

    @field_validator("cost")
    @classmethod
    def in_rupees(cls, given: str) -> str:
        plain = given.replace(",", "").replace("₹", "").strip()
        if not (plain.isascii() and plain.isdecimal() and int(plain) <= MOST_RUPEES):
            raise ValueError("Write the full cost in rupees, such as 25000.")
        return plain

    @model_validator(mode="after")
    def in_order(self):
        if self.ends < self.starts:
            self.starts, self.ends = self.ends, self.starts
        return self


def summed(session: Session, campaign: Campaign) -> dict:
    """A buyer who asked twice is one buyer."""
    came = session.exec(select(Enquiry).where(Enquiry.campaign_id == campaign.id)).all()
    enquiries = len({one.phone for one in came})
    return {
        "it": campaign, "enquiries": enquiries, "visits": len({one.phone for one in came if one.came}),
        "days": (campaign.ends - campaign.starts).days + 1, "each": round(campaign.cost_paise / enquiries / 100) * 100 if enquiries else None,
    }


def all_campaigns(session: Session) -> list[dict]:
    return [summed(session, one) for one in session.exec(select(Campaign).order_by(Campaign.starts.desc(), Campaign.id.desc())).all()]


def project_of(session: Session) -> SalesProject:
    project = session.exec(select(SalesProject)).first()
    if project is None or not project.rera:
        raise HTTPException(409, "Write the RERA number on the facts sheet first. It stands on every advertisement.")
    return project


def whole(project: SalesProject, campaign: Campaign, ad: Ad) -> str:
    """The number of the project and the code are added here, so nobody can leave them out."""
    return f"{ad.text} {line(ad.language, 'rera', number=project.rera)} {line(ad.language, 'ad_code', code=one_by_one(campaign.code))}"


def facts(project: SalesProject) -> str:
    prices = [f"{flat(kind)} flats from {sum_in_words(ENGLISH, paise)}" for kind, paise in sorted(project.flats.items())]
    return ". ".join([f"Name of the project: {project.name}", f"Place: {project.place}", *prices])


def numbers_in(text: str) -> set[str]:
    return {".".join(map(digits_in, one.split("."))) for one in re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))}


def is_true(text: str, known: str) -> bool:
    return bool(text) and len(text) <= LONGEST and numbers_in(text) <= numbers_in(known) and not PROMISES.search(text)


def write(sarvam: Sarvam, project: SalesProject) -> str:
    """Nothing if the model twice wrote a number or a promise that is not on the facts sheet."""
    known = facts(project)
    for _ in range(TRIES):
        text = " ".join(sarvam.extract(INSTRUCTIONS, known, AdShape, seconds=25).text.split())
        if is_true(text, known):
            return text
    return ""


def find_campaign(session: Db, campaign_id: int) -> Campaign:
    campaign = session.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(404, "No such advertisement")
    return campaign


def find_ad(session: Db, ad_id: int) -> Ad:
    ad = session.get(Ad, ad_id)
    if ad is None:
        raise HTTPException(404, "No such text")
    return ad


Found = Annotated[Campaign, Depends(find_campaign)]
FoundAd = Annotated[Ad, Depends(find_ad)]


def form_page(request: Request, given, problems, status: int = 200):
    return templates.TemplateResponse(request, "sales_advert_new.html", {"given": given, "problems": problems}, status_code=status)


@router.get("/new", dependencies=[Depends(manager_only)])
def new_campaign(request: Request):
    return form_page(request, {"language": "hi-IN"}, {})


@router.post("/new", dependencies=[Depends(manager_only)])
def add_campaign(request: Request, session: Db, who: Who, given: Given):
    form, problems = check(CampaignForm, given)
    if problems:
        return form_page(request, given, problems, 422)
    campaign = Campaign(**form.model_dump(exclude={"cost"}), cost_paise=int(form.cost) * 100, code="")
    session.add(campaign)
    session.flush()
    campaign.code = str(FIRST_CODE + campaign.id)
    note(session, who, f"Added the advertisement {campaign.name}")
    session.commit()
    return RedirectResponse(f"/sales/adverts/{campaign.id}", 303)


@router.get("/{campaign_id:int}")
def campaign_page(request: Request, session: Db, campaign: Found):
    return show(request, session, campaign)


def show(request: Request, session: Session, campaign: Campaign, status: int = 200, problem: str = ""):
    project = session.exec(select(SalesProject)).first()
    ads = session.exec(select(Ad).where(Ad.campaign_id == campaign.id).order_by(Ad.id)).all() if project else []
    page = summed(session, campaign) | {
        "project": project, "ads": [(one, whole(project, campaign, one).removeprefix(one.text).strip()) for one in ads], "problem": problem,
        "chosen": {campaign.language} | {one.language for one in ads},
    }
    return templates.TemplateResponse(request, "sales_advert.html", page, status_code=status)


@router.post("/{campaign_id:int}/texts", dependencies=[Depends(manager_only)])
def write_texts(request: Request, session: Db, sarvam: Voice, who: Who, campaign: Found, languages: Annotated[list[str], Form()] = ()):
    """Drafts only. An approved text in a chosen language is replaced, and has to be approved again."""
    project, chosen = project_of(session), [code for code in NAMES if code in languages]
    if not chosen:
        return show(request, session, campaign, 422, "Choose at least one language.")
    try:
        english = write(sarvam, project)
        if not english:
            return show(request, session, campaign, 422, "The text said something that is not on the facts sheet, so it was thrown away. Try again.")
        texts = {code: english if code == ENGLISH else sarvam.translate(english, ENGLISH, code) for code in chosen}
    except SarvamUnavailable:
        return show(request, session, campaign, 503, "The text could not be written right now. Try again.")
    session.exec(delete(Ad).where(Ad.campaign_id == campaign.id, Ad.language.in_(chosen)))
    session.add_all(Ad(site_id=campaign.site_id, campaign_id=campaign.id, language=code, text=text, english=english, numbers_differ=numbers_in(text) != numbers_in(english)) for code, text in texts.items())
    note(session, who, f"Had texts written for the advertisement {campaign.name}")
    session.commit()
    return RedirectResponse(f"/sales/adverts/{campaign.id}#texts", 303)


@router.post("/texts/{ad_id:int}", dependencies=[Depends(manager_only)])
def decide(request: Request, session: Db, who: Who, ad: FoundAd, text: Annotated[str, Form(min_length=1, max_length=600)], approve: Annotated[bool, Form()] = False):
    project_of(session)
    text = " ".join(text.split())
    if text != ad.text:
        ad.text, ad.sound, ad.numbers_differ = text, "", numbers_in(text) != numbers_in(ad.english)
    wrong = approve and ad.numbers_differ
    ad.approved_by = who if approve and not wrong else ""
    session.add(ad)
    if wrong:
        session.commit()
        return show(request, session, session.get(Campaign, ad.campaign_id), 422, "Not approved. Write the numbers as in the English text first, as digits.")
    if approve:
        note(session, who, f"Approved the {NAMES[ad.language]} text of the advertisement {session.get(Campaign, ad.campaign_id).name}")
    session.commit()
    return RedirectResponse(f"/sales/adverts/{ad.campaign_id}#texts", 303)


@router.get("/texts/{ad_id:int}.mp3")
def sound(session: Db, sarvam: Voice, ad: FoundAd):
    if not ad.sound:
        try:
            clips = sarvam.speak(whole(project_of(session), session.get(Campaign, ad.campaign_id), ad), ad.language, "mp3")
        except SarvamUnavailable:
            raise HTTPException(503, "The voice is not there right now") from None
        ad.sound = b64encode(b"".join(b64decode(clip) for clip in clips)).decode()
        session.add(ad)
        session.commit()
    return Response(b64decode(ad.sound), media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


@router.post("/{campaign_id:int}/delete", dependencies=[Depends(manager_only)])
def delete_campaign(session: Db, who: Who, campaign: Found):
    """The buyers stay, only without the advertisement."""
    session.exec(update(Enquiry).where(Enquiry.campaign_id == campaign.id).values(campaign_id=None))
    session.exec(delete(Ad).where(Ad.campaign_id == campaign.id))
    note(session, who, f"Deleted the advertisement {campaign.name}")
    session.delete(campaign)
    session.commit()
    return RedirectResponse("/sales#adverts", 303)


def facts_changed(session: Session) -> None:
    """What was approved with the old facts has to be read again."""
    session.exec(update(Ad).values(approved_by="", sound=""))
