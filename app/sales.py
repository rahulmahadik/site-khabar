"""The sales side of a site: the facts sheet, the talk with a buyer in the browser, and who asked for which flat."""

from datetime import date, datetime, time, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import Field, ValidationInfo, field_validator
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, delete, func, select

from app import adverts, papers, partners, rules, sales_partner, sales_review, sales_talk, samples
from app.audit import Who, note
from app.auth import LANGUAGE_COOKIE, manager_only, not_for_guests, show_site, signed_in
from app.budget import LimitReached
from app.deps import Db, Now, Voice
from app.feedback import DEMO, Behind
from app.forms import ConsoleForm, Given, Typed, check, read_parts
from app.languages import ENGLISH, HINDI, NAMES, say
from app.models import BuyerReview, Campaign, Enquiry, Paper, Partner, SalesProject, SalesTalk, Translation
from app.phones import is_full, typed_phone
from app.sales_talk import CRORE, LAKH, OVER, SOURCES
from app.sample_numbers import RealNumber, only_a_sample, real_number_in, sample_phone
from app.sarvam import Sarvam, SarvamUnavailable, hear_parts, noticed, within
from app.sites import any_site, this_site, work_in
from app.templating import templates
from app.voice import FOR_THE_VOICE, speak_on_the_line, who_did_what

public = APIRouter(prefix="/reviews")
router = APIRouter(prefix="/sales", dependencies=[Depends(signed_in), Depends(not_for_guests)])

STATUS = {"new": ("New", "wait"), "called": ("Called", "good"), "visit": ("Site visit booked", "good"), "visited": ("Site visit done", "good"), "booked": ("Flat booked", "good"), "closed": ("Closed", "off")}
# A visit is booked with its day and time, and a flat with its price, so those are not in this list.
BY_HAND = {key: STATUS[key] for key in ("new", "called", "visited", "closed")}
PAPER_STATE = {"reading": ("Being read", "wait"), "check": ("Please check", "wait"), "kept": ("Checked", "good"), "failed": ("Not readable", "bad")}
KINDS = (1, 2, 3, 4)
MOST_SHOWN = 100


def project_of(session: Session) -> SalesProject | None:
    return session.exec(select(SalesProject)).first()


def short_money(paise: int) -> str:
    """₹62 lakh is easier to compare than ₹62,00,000."""
    rupees = paise / 100
    whole, word = (CRORE, "crore") if rupees >= CRORE else (LAKH, "lakh")
    return f"₹{rupees / whole:.7f}".rstrip("0").rstrip(".") + f" {word}"


def moment(day: date | None, minutes: int | None) -> str:
    if not day:
        return ""
    return f"{day:%d %b}" + (f", {clock(minutes)}" if minutes is not None else "")


def clock(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def card(enquiry: Enquiry) -> dict:
    return {
        "it": enquiry, "name": enquiry.name or "No name", "flat": sales_talk.flat(enquiry.bedrooms) if enquiry.bedrooms else "",
        "budget": short_money(enquiry.budget_paise) if enquiry.budget_paise else "", "wish": moment(enquiry.wants_on, enquiry.wants_at), "visit": moment(enquiry.visit_on, enquiry.visit_at),
        "source": SOURCES.get(enquiry.source, ""), "status": STATUS[enquiry.status],
    }


@router.get("")
def overview(request: Request, session: Db, now: Now, show: Literal["open", "closed"] = "open"):
    is_closed = Enquiry.status == "closed"
    found = session.exec(select(Enquiry).where(is_closed if show == "closed" else ~is_closed).order_by(Enquiry.id.desc()).limit(MOST_SHOWN)).all()
    tally = dict(session.exec(select(Enquiry.status, func.count()).group_by(Enquiry.status)).all())
    project, today = project_of(session), rules.site_day(now)
    coming = session.exec(select(Enquiry).where(Enquiry.status == "visit").order_by(Enquiry.visit_on, Enquiry.visit_at)).all()
    reviews = session.exec(select(BuyerReview).order_by(BuyerReview.id.desc()).limit(MOST_SHOWN)).all()
    page = {
        "campaigns": adverts.all_campaigns(session), "partners": partners.all_partners(session),
        "visits": [(card(one), one.visit_on < today, one.visit_on == today) for one in coming], "reviews": [told(request, one) for one in reviews],
        "public": DEMO if request.app.state.demo else this_site(session).feedback_code,
    }
    page |= {"project": project, "prices": prices(project), "cards": [card(one) for one in found], "show": show, "tally": tally, "total": sum(tally.values())}
    return templates.TemplateResponse(request, "sales.html", page)


def told(request: Request, review: BuyerReview) -> dict:
    read = request.state.reader.read
    return {
        "it": review, "feels": sales_review.FEELS[review.feels], "summary": read(review.summary, spoken=review.language),
        "fix": read(review.fix, spoken=review.language) if review.fix else None,
    }


def prices(project: SalesProject | None) -> list[tuple[str, str]]:
    return [(sales_talk.flat(kind), short_money(paise)) for kind, paise in sorted(project.flats.items())] if project else []


# The facts sheet


class ProjectForm(ConsoleForm):
    name: str = Field(min_length=1, max_length=60)
    place: str = Field(min_length=1, max_length=80)
    price_1: str = ""
    price_2: str = ""
    price_3: str = ""
    price_4: str = ""
    possession: str = ""
    rera: str = Field(default="", max_length=40)

    @field_validator("price_1", "price_2", "price_3", "price_4")
    @classmethod
    def in_rupees(cls, given: str, _info: ValidationInfo) -> str:
        plain = given.replace(",", "").replace("₹", "").strip()
        if plain and not (plain.isascii() and plain.isdecimal() and LAKH <= int(plain) <= sales_talk.MOST_RUPEES):
            raise ValueError("Write the full price in rupees, such as 6200000.")
        return plain

    @field_validator("possession")
    @classmethod
    def a_month(cls, given: str) -> str:
        if given:
            try:
                datetime.strptime(given, "%Y-%m")
            except ValueError:
                raise ValueError("Choose a month.") from None
        return given

    def facts(self) -> dict:
        given = {str(kind): getattr(self, f"price_{kind}") for kind in KINDS}
        month = datetime.strptime(self.possession, "%Y-%m").date() if self.possession else None
        return {"name": self.name, "place": self.place, "flats": {kind: int(price) * 100 for kind, price in given.items() if price}, "possession": month, "rera": self.rera}


def as_given(project: SalesProject | None) -> dict:
    if project is None:
        return {}
    month = f"{project.possession:%Y-%m}" if project.possession else ""
    return {"name": project.name, "place": project.place, "rera": project.rera, "possession": month} | {f"price_{kind}": paise // 100 for kind, paise in project.flats.items()}


@router.get("/project", dependencies=[Depends(manager_only)])
def project_page(request: Request, session: Db):
    return templates.TemplateResponse(request, "sales_project.html", {"given": as_given(project_of(session)), "problems": {}, "kinds": KINDS})


@router.post("/project", dependencies=[Depends(manager_only)])
def save_project(request: Request, session: Db, who: Who, given: Given):
    form, problems = check(ProjectForm, given)
    if problems:
        return templates.TemplateResponse(request, "sales_project.html", {"given": given, "problems": problems, "kinds": KINDS}, status_code=422)
    project = project_of(session) or SalesProject(name="", place="")
    if any(getattr(project, key) != value for key, value in form.facts().items()):
        adverts.facts_changed(session)
    project.sqlmodel_update(form.facts())
    session.add(project)
    note(session, who, f"Changed the sales facts of {project.name}")
    session.commit()
    return RedirectResponse("/sales", 303)


# The talk in the browser


class TalkForm(ConsoleForm):
    phone: str = Field(max_length=20)
    language: str = "hi-IN"

    @field_validator("phone")
    @classmethod
    def full(cls, given: str, info: ValidationInfo) -> str:
        if not is_full(given):
            raise ValueError("Enter a full phone number.")
        return only_a_sample(typed_phone(given), info)

    @field_validator("language")
    @classmethod
    def known(cls, given: str) -> str:
        if given not in NAMES:
            raise ValueError("Choose one from the list.")
        return given


def talk_start(request: Request, session: Session, given, problems, status: int = 200):
    first = {"language": request.state.reader.language if request.app.state.demo else "hi-IN"}
    page = {"project": project_of(session), "given": given or first, "problems": problems, "talk": None, "ready": request.app.state.sarvam.ready}
    return templates.TemplateResponse(request, "sales_talk.html", page, status_code=status)


@router.get("/talk")
def talk_page(request: Request, session: Db):
    return talk_start(request, session, None, {})


def show_the_flats(request: Request, session: Session) -> SalesProject | None:
    """The start page of the demo offers this talk also while a site without flats is shown."""
    here = request.state.site.id
    any_site(session)
    theirs = [site.id for site in request.state.sites]
    project = session.exec(select(SalesProject).where(SalesProject.site_id.in_(theirs))).first()
    if project:
        show_site(request, session, project.site_id)
    work_in(session, project.site_id if project else here)
    return project


@router.post("/talk")
def start_talk(request: Request, session: Db, now: Now, given: Given):
    demo = request.app.state.demo
    project = project_of(session) or (show_the_flats(request, session) if demo else None)
    if project is None:
        raise HTTPException(409, "Fill in the facts sheet first")
    if demo:
        # Nobody gives a number here, so the talk starts with the first press, in the language of the pages.
        given = {"language": request.state.reader.language, "phone": sample_phone()} | dict(given)
    form, problems = check(TalkForm, given, demo)
    if problems:
        return talk_start(request, session, given, problems, 422)
    forget_unfinished(session, now)
    talk = sales_talk.begin(session, project, form.language, form.phone, now)
    session.commit()
    return RedirectResponse(f"/sales/talk/{talk.id}", 303)


def forget_unfinished(session: Session, now: datetime) -> None:
    """Whoever never said yes is not kept longer than a day."""
    saved = select(Enquiry.talk_id).where(Enquiry.talk_id.is_not(None))
    session.exec(delete(SalesTalk).where(SalesTalk.created_at < now - timedelta(days=1), SalesTalk.id.not_in(saved)))


def find_talk(session: Db, talk_id: UUID) -> SalesTalk:
    talk = session.get(SalesTalk, str(talk_id))
    if talk is None or project_of(session) is None:
        raise HTTPException(404, "No such talk")
    return talk


Talk = Annotated[SalesTalk, Depends(find_talk)]


@router.post("/talk/{talk_id}/language")
def in_another_language(request: Request, session: Db, now: Now, talk: Talk, language: Annotated[str, Form()]):
    """Only in the demo. The same talk begins again, and what was not saved is forgotten."""
    if not request.app.state.demo or language not in NAMES:
        raise HTTPException(404, "No such language")
    project = project_of(session)
    if talk.kind == "partner":
        new = sales_partner.begin(session, project, session.get(Partner, talk.about), now, number=sample_phone(), language=language)
    elif talk.kind == "review":
        new = sales_review.begin(session, project, session.get(Enquiry, talk.about), now, language)
    else:
        new = sales_talk.begin(session, project, language, talk.phone, now)
    if not is_saved(session, talk):
        session.delete(talk)
    session.commit()
    return RedirectResponse(f"/sales/talk/{new.id}", 303)


def as_call(talk: SalesTalk) -> dict:
    """What the parts of the call page need."""
    return {"language": talk.language, "state": "ended" if talk.step == OVER else "open"}


@router.get("/talk/{talk_id}")
def talk_on(request: Request, session: Db, sarvam: Voice, talk: Talk):
    first = talk.talk[0]["text"]
    page = {
        "project": project_of(session), "talk": talk, "call": as_call(talk), "ready": sarvam.ready, "facts": noted_so_far(talk), "saved": is_saved(session, talk),
        "clips": speak_on_the_line(session, sarvam, first, talk.language) if len(talk.talk) == 1 else [],
    }
    return templates.TemplateResponse(request, "sales_talk.html", page)


def noted_so_far(talk: SalesTalk) -> list[tuple[str, str]]:
    noted = talk.noted
    if talk.kind == "partner":
        number, kind = noted.get(sales_partner.NUMBER), noted.get(sales_talk.FLAT)
        shown = [("Name", noted.get(sales_talk.NAME)), ("Phone number", number), ("Flat", sales_talk.flat(kind) if kind else "")]
        return [(label, value) for label, value in shown if value]
    if talk.kind == "review":
        shown = [("In short", noted.get("summary")), ("Feels", sales_review.FEELS[noted["feels"]][0] if noted else ""), ("To improve", noted.get("fix"))]
        return [(label, value) for label, value in shown if value]
    visit = noted.get(sales_talk.DAY)
    shown = [
        ("Name", noted.get(sales_talk.NAME)), ("Flat", sales_talk.flat(noted[sales_talk.FLAT]) if sales_talk.FLAT in noted else ""),
        ("Budget", short_money(noted[sales_talk.BUDGET]) if sales_talk.BUDGET in noted else ""), ("Lives in", noted.get(sales_talk.AREA)),
        ("Preferred site visit", moment(date.fromisoformat(visit["on"]), visit["at"]) if visit else ""), ("Heard about us", SOURCES.get(noted.get(sales_talk.SOURCE), "")),
        ("To be answered", str(len(noted["questions"])) if noted.get("questions") else ""),
    ]
    return [(label, value) for label, value in shown if value]


def is_saved(session: Session, talk: SalesTalk) -> bool:
    if talk.kind == "review":
        return talk.step == OVER
    return session.exec(select(Enquiry.id).where(Enquiry.talk_id == talk.id)).first() is not None


def heard(sarvam: Sarvam, audio: list[UploadFile], language: str) -> str:
    return hear_parts(lambda sound, mime: sarvam.transcribe(sound, mime, language), read_parts(audio)).text


def next_line(session: Session, sarvam: Sarvam, project: SalesProject, talk: SalesTalk, said: str, now: datetime, demo: bool) -> str:
    if talk.kind == "partner":
        return sales_partner.hear(session, sarvam, talk, said, now, demo)
    if talk.kind == "review":
        return sales_review.hear(session, sarvam, talk, said, NAMES[talk.language], now)
    return sales_talk.hear(session, sarvam, project, talk, said, now)


@router.post("/talk/{talk_id}/turns")
def add_turn(
    request: Request, session: Db, sarvam: Voice, now: Now, talk: Talk, turn_id: Annotated[UUID, Form()], typed: Typed,
    audio: Annotated[list[UploadFile], File()] = (),
):
    said, reply, demo = "", talk.talk[-1]["text"], request.app.state.demo
    with noticed() as answered:
        if talk.last_turn != str(turn_id):
            if talk.step == OVER:
                raise HTTPException(409, "This talk has ended")
            try:
                said = typed or heard(sarvam, audio, talk.language)
                # The talk with a partner asks for a number and answers a real one itself.
                if demo and talk.kind != "partner" and real_number_in(said):
                    raise RealNumber
                with samples.in_time_for(said):
                    reply = next_line(session, sarvam, project_of(session), talk, said, now, demo)
                # A number of a real person is taken out in the demo, also on the screen.
                said = talk.talk[-2]["text"] if len(talk.talk) > 1 else said
                talk.last_turn = str(turn_id)
                session.commit()
            except LimitReached:
                session.rollback()
                raise
            except SarvamUnavailable:
                session.rollback()
                reply = say(talk.language, "try_again")
            except IntegrityError:
                # The same yes came twice at the same moment, and the other one has saved it.
                session.rollback()
                said, reply = (one["text"] for one in talk.talk[-2:])
        elif len(talk.talk) > 1:
            said = talk.talk[-2]["text"]
    page = {
        "call": as_call(talk), "turn": {"said": said, "reply": reply, "alerted": False}, "talk": talk, "facts": noted_so_far(talk), "saved": is_saved(session, talk),
        "clips": [] if demo else speak_on_the_line(session, sarvam, reply, talk.language), "did": who_did_what(answered) if demo else None,
        "voice_at": f"/sales/talk/{talk.id}/voice" if demo else "",
    }
    return templates.TemplateResponse(request, "_sales_turn.html", page)


@router.post("/talk/{talk_id}/voice")
def say_it(request: Request, session: Db, sarvam: Voice, talk: Talk):
    """The voice for the answer that is already on the screen."""
    with noticed() as answered, within(FOR_THE_VOICE):
        clips = speak_on_the_line(session, sarvam, talk.talk[-1]["text"], talk.language)
    return templates.TemplateResponse(request, "_voice.html", {"clips": clips, "did": who_did_what(answered)})


# One buyer


def find_enquiry(session: Db, enquiry_id: int) -> Enquiry:
    enquiry = session.get(Enquiry, enquiry_id)
    if enquiry is None:
        raise HTTPException(404, "No such enquiry")
    return enquiry


FoundEnquiry = Annotated[Enquiry, Depends(find_enquiry)]


@router.get("/enquiries/{enquiry_id:int}")
def enquiry_page(request: Request, session: Db, now: Now, enquiry: FoundEnquiry):
    return show_enquiry(request, session, enquiry, now)


def show_enquiry(request: Request, session: Session, enquiry: Enquiry, now: datetime, status: int = 200, problem: str = "", price_problem: str = ""):
    read, talk = request.state.reader.read, session.get(SalesTalk, enquiry.talk_id) if enquiry.talk_id else None
    reviews = session.exec(select(BuyerReview).where(BuyerReview.enquiry_id == enquiry.id).order_by(BuyerReview.id.desc())).all()
    day, at = (enquiry.visit_on, enquiry.visit_at) if enquiry.visit_on else (enquiry.wants_on, enquiry.wants_at)
    page = card(enquiry) | {
        "questions": [read(one, spoken=enquiry.language) for one in enquiry.questions], "talk": talk, "statuses": BY_HAND, "problem": problem, "price_problem": price_problem,
        "reviews": [told(request, one) for one in reviews], "today": rules.site_day(now), "day": day, "at": clock(at) if at is not None else "",
        "papers": [(one, papers.NAMES[one.kind], PAPER_STATE[one.state]) for one in session.exec(select(Paper).where(Paper.enquiry_id == enquiry.id).order_by(Paper.created_at)).all()],
        "campaign": session.get(Campaign, enquiry.campaign_id) if enquiry.campaign_id else None,
        "partner": session.get(Partner, enquiry.partner_id) if enquiry.partner_id else None,
    }
    return templates.TemplateResponse(request, "sales_enquiry.html", page, status_code=status)


@router.post("/enquiries/{enquiry_id:int}")
def move_enquiry(request: Request, session: Db, who: Who, enquiry: FoundEnquiry, status: Annotated[Literal["new", "called", "visited", "closed"], Form()]):
    if enquiry.status != status:
        if enquiry.commission_paid:
            raise HTTPException(409, "The commission for this flat is already paid")
        was_booked = enquiry.status == "booked"
        if was_booked and not request.state.is_manager:
            raise HTTPException(403, "Only the manager can take back a booked flat")
        enquiry.status = status
        enquiry.came = status == "visited" or (enquiry.came and status == "closed")
        enquiry.price_paise = enquiry.commission_paise = None
        session.add(enquiry)
        note(session, who, f"Moved the enquiry of {enquiry.name or 'a buyer'} to {STATUS[status][0].lower()}{", and took back the booked flat" if was_booked else ""}")
        session.commit()
    return RedirectResponse(f"/sales/enquiries/{enquiry.id}", 303)


@router.post("/enquiries/{enquiry_id:int}/visit")
def book_visit(
    request: Request, session: Db, now: Now, who: Who, enquiry: FoundEnquiry, day: Annotated[date, Form()], at: Annotated[time, Form()],
):
    """The sales person has agreed the time with the buyer. Two buyers can come at the same time."""
    if datetime.combine(day, at, now.tzinfo) < now:
        return show_enquiry(request, session, enquiry, now, 422, "This time is over. Choose a later one.")
    if enquiry.commission_paid or enquiry.status in ("booked", "closed"):
        raise HTTPException(409, "This enquiry is finished")
    enquiry.status, enquiry.visit_on, enquiry.visit_at = "visit", day, at.hour * 60 + at.minute
    session.add(enquiry)
    note(session, who, f"Booked the visit of {enquiry.name or 'a buyer'} for {moment(day, enquiry.visit_at)}")
    session.commit()
    return RedirectResponse(f"/sales/enquiries/{enquiry.id}", 303)


@router.post("/enquiries/{enquiry_id:int}/booked", dependencies=[Depends(manager_only)])
def book_flat(request: Request, session: Db, now: Now, who: Who, enquiry: FoundEnquiry, price: Annotated[str, Form(max_length=20)]):
    """The price that was agreed on paper. What is due to the partner is worked out once, from the percentage of today."""
    plain = price.replace(",", "").replace("₹", "").strip()
    if not (plain.isascii() and plain.isdecimal() and LAKH <= int(plain) <= sales_talk.MOST_RUPEES):
        return show_enquiry(request, session, enquiry, now, 422, price_problem="Write the full price in rupees, such as 6200000.")
    if enquiry.commission_paid or enquiry.status == "closed":
        raise HTTPException(409, "This enquiry is finished")
    partner = session.get(Partner, enquiry.partner_id) if enquiry.partner_id else None
    enquiry.status, enquiry.came, enquiry.price_paise = "booked", True, int(plain) * 100
    enquiry.commission_paise = enquiry.price_paise * partner.commission // 10_000 if partner else None
    session.add(enquiry)
    note(session, who, f"Noted that {enquiry.name or 'a buyer'} booked a flat")
    session.commit()
    return RedirectResponse(f"/sales/enquiries/{enquiry.id}", 303)


@router.post("/enquiries/{enquiry_id:int}/feedback")
def start_feedback(request: Request, session: Db, now: Now, enquiry: FoundEnquiry):
    """The buyer speaks into this phone or computer, right after the visit."""
    project = project_of(session)
    if project is None or enquiry.status not in ("visited", "booked"):
        raise HTTPException(409, "Only after the visit")
    talk = sales_review.begin(session, project, enquiry, now, request.state.reader.language if request.app.state.demo else "")
    session.commit()
    return RedirectResponse(f"/sales/talk/{talk.id}", 303)


@router.post("/reviews/{review_id:int}", dependencies=[Depends(manager_only)])
def decide_review(session: Db, who: Who, review_id: int, show: Annotated[bool, Form()]):
    """Without the buyer's own yes nobody can put it on the public page."""
    review = session.get(BuyerReview, review_id)
    if review is None:
        raise HTTPException(404, "No such review")
    if show and not review.agreed:
        raise HTTPException(409, "The buyer did not agree to show it")
    review.approved_by = who if show else ""
    session.add(review)
    note(session, who, f"{'Shows' if show else 'Took down'} the review of {review.name or 'a buyer'}")
    session.commit()
    return RedirectResponse("/sales#reviews", 303)


@public.get("/{code}")
def public_reviews(request: Request, session: Db, site: Behind):
    """For everyone, without a sign in. Only what the buyer agreed to and the manager approved."""
    project = session.exec(select(SalesProject).where(SalesProject.site_id == site.id)).first()
    if project is None:
        raise HTTPException(404, "This page is not open")
    query = select(BuyerReview).where(BuyerReview.site_id == site.id, BuyerReview.agreed, BuyerReview.approved_by != "")
    reviews = session.exec(query.order_by(BuyerReview.id.desc()).limit(MOST_SHOWN)).all()
    reads = HINDI if request.cookies.get(LANGUAGE_COOKIE) == "hi" else ENGLISH
    short = {one.id: kept.text for one in reviews if one.language != reads and (kept := session.get(Translation, (one.summary, reads)))}
    page = {"project": project, "reviews": reviews, "short": short, "reads": reads, "site": site}
    return templates.TemplateResponse(request, "reviews.html", page)
