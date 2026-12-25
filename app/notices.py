"""Site announcements, spoken or typed once. Each worker hears a new one at the start of their next call.

Nobody is called.
"""

from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import Field, field_validator
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, delete, select
from starlette.datastructures import FormData

from app import rules
from app.audit import Who, note
from app.auth import signed_in, staff_only
from app.deps import Db, Now, Voice
from app.forms import ConsoleForm, Given, Typed, check, read_recording
from app.languages import NAMES, VOICES
from app.models import Call, Notice, NoticeHeard, OwnVoice, Worker, new_id, utc_now
from app.reading import language_of
from app.sarvam import Heard, Sarvam, SarvamUnavailable
from app.templating import templates

router = APIRouter(prefix="/announcements", dependencies=[Depends(signed_in)])

MAX_DAYS = 60
FIRST_DAYS = 3
MAX_TEXT, MAX_TRANSLATION = 500, 1500


class WordsForm(ConsoleForm):
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    language: str

    @field_validator("language")
    @classmethod
    def known_language(cls, code: str) -> str:
        if code not in VOICES:
            raise ValueError("Choose one from the list.")
        return code


class NoticeForm(WordsForm):
    draft_id: UUID
    last_day: date
    to: Literal["everyone", "chosen"]


def current(session: Session, site_id: int | None, today: date) -> list[Notice]:
    here = select(Notice).where(Notice.site_id == site_id, Notice.last_day >= today)
    return session.exec(here.order_by(Notice.id)).all()


def is_for(notice: Notice, worker: Worker, phone: str) -> bool:
    """A message for chosen workers is only told on their own phone."""
    return not notice.worker_ids or (worker.id in notice.worker_ids and worker.phone == phone)


def news_for(session: Session, call: Call, worker: Worker, today: date) -> str:
    """Notices this worker has not heard. The same call always gets the same ones."""
    heard = {
        row.notice_id: row.call_id
        for row in session.exec(select(NoticeHeard).where(NoticeHeard.worker_id == worker.id))
    }
    spoken = []
    for notice in current(session, worker.site_id, today):
        if heard.get(notice.id, call.id) != call.id or not is_for(notice, worker, call.phone):
            continue
        session.exec(
            insert(NoticeHeard)
            .values(notice_id=notice.id, worker_id=worker.id, call_id=call.id, at=utc_now())
            .on_conflict_do_nothing()
        )
        spoken.append(notice.texts.get(call.language, notice.text).strip(" .।") + ". ")
    return "".join(spoken)


def with_listeners(session: Session, notices: list[Notice]) -> list[dict]:
    heard = {}
    for row, worker in session.exec(
        select(NoticeHeard, Worker).join(Worker, Worker.id == NoticeHeard.worker_id).order_by(NoticeHeard.at)
    ):
        heard.setdefault(row.notice_id, []).append((worker, row.at))
    workers = session.exec(rules.working().order_by(Worker.name)).all()
    voices = {}
    for notice_id, language, who in session.exec(select(OwnVoice.notice_id, OwnVoice.language, OwnVoice.who)):
        voices.setdefault(notice_id, []).append((language, who))
    found = []
    for notice in notices:
        told = heard.get(notice.id, [])
        done = {worker.id for worker, _at in told}
        meant = [worker for worker in workers if not notice.worker_ids or worker.id in notice.worker_ids]
        waiting = [worker for worker in meant if worker.id not in done]
        found.append({"notice": notice, "heard": told, "waiting": waiting, "voices": voices.get(notice.id, [])})
    return found


@router.get("")
def notices_page(request: Request, session: Db, now: Now):
    notices = session.exec(select(Notice).order_by(Notice.id.desc()).limit(30)).all()
    if not request.state.can_edit:
        notices = [notice for notice in notices if not notice.worker_ids]
    page = {"rows": with_listeners(session, notices), "today": now.date()}
    return templates.TemplateResponse(request, "notices.html", page)


def show_draft(
    request: Request, session: Session, sarvam: Sarvam, now: datetime, draft=None, status=200, **more
):
    """Nothing is stored before the last button, so the whole draft lives in the form."""
    today = now.date()
    page = {
        "draft": draft,
        "given": {},
        "problems": {},
        "ready": sarvam.ready,
        "voices": {"en-IN": "English"} | NAMES,
        "workers": session.exec(rules.working().order_by(Worker.name)).all(),
        "today": today,
        "furthest": today + timedelta(days=MAX_DAYS - 1),
    }
    template = "_notice_draft.html" if "HX-Request" in request.headers else "notice_new.html"
    return templates.TemplateResponse(request, template, page | more, status_code=status)


def translations(session: Session, sarvam: Sarvam, text: str, language: str) -> dict[str, str]:
    texts = {}
    for target in sorted(set(session.exec(rules.working(Worker.language)))):
        try:
            texts[target] = text if target == language else sarvam.translate(text, language, target)
        except SarvamUnavailable:
            texts[target] = ""
    return texts


def draft_from(given: FormData, text: str, language: str, texts: dict, today: date) -> dict:
    return {
        "id": given.get("draft_id") or new_id(),
        "text": text,
        "language": language,
        "texts": texts,
        "last_day": given.get("last_day") or today + timedelta(days=FIRST_DAYS - 1),
        "to": given.get("to", "everyone"),
        "worker_ids": [int(value) for value in given.getlist("worker_id") if str(value).isdecimal()],
    }


@router.get("/new", dependencies=[Depends(staff_only)])
def new_notice(request: Request, session: Db, sarvam: Voice, now: Now):
    return show_draft(request, session, sarvam, now)


@router.post("/check", dependencies=[Depends(staff_only)])
def check_words(request: Request, session: Db, sarvam: Voice, now: Now, given: Given, typed: Typed):
    """Spoken or typed, the words and their translations are shown before anything is saved."""
    words = dict(given)
    if typed or "audio" in given:
        heard = Heard(typed, language_of(typed)) if typed else sarvam.dictate(*read_recording(given["audio"]))
        if not heard.text:
            return show_draft(request, session, sarvam, now, silent=True)
        words = {"text": heard.text, "language": heard.language or ""}
    form, problems = check(WordsForm, words)
    if problems:
        status = 200 if "audio" in given else 422
        return show_draft(request, session, sarvam, now, status=status, given=words, problems=problems)
    texts = translations(session, sarvam, form.text, form.language)
    draft = draft_from(given, form.text, form.language, texts, now.date())
    return show_draft(request, session, sarvam, now, draft)


def problems_in(form: NoticeForm, draft: dict, chosen: list[int], today: date) -> dict[str, str]:
    problems = {}
    if not today <= form.last_day < today + timedelta(days=MAX_DAYS):
        problems["last_day"] = "Choose a day from today, at most 60 days ahead."
    if form.to == "chosen" and not chosen:
        problems["to"] = "Choose at least one worker."
    if any(len(words) > MAX_TRANSLATION for words in draft["texts"].values()):
        problems["texts"] = "One of the translations is too long."
    return problems


@router.post("", dependencies=[Depends(staff_only)])
def write(request: Request, session: Db, sarvam: Voice, now: Now, who: Who, given: Given):
    form, problems = check(NoticeForm, given)
    text, language = str(given.get("text", "")).strip(), str(given.get("language", ""))
    here = {worker.id: worker for worker in session.exec(rules.working())}
    texts = {
        code: text if code == language else str(given.get(f"say-{code}", "")).strip()
        for code in sorted({worker.language for worker in here.values()})
    }
    draft = draft_from(given, text, language, texts, now.date())
    chosen = [worker_id for worker_id in draft["worker_ids"] if worker_id in here]
    if form:
        problems = problems_in(form, draft, chosen, now.date())
    if problems:
        return show_draft(request, session, sarvam, now, draft, 422, problems=problems)
    if [text.split(), language] != [str(given.get("checked_text", "")).split(), given.get("checked_language")]:
        draft["texts"] = translations(session, sarvam, text, language)
        return show_draft(request, session, sarvam, now, draft, changed=True)
    session.add(
        Notice(
            draft_id=str(form.draft_id),
            text=text,
            language=language,
            texts={code: words or text for code, words in texts.items()},
            untranslated=[code for code, words in texts.items() if not words],
            worker_ids=chosen if form.to == "chosen" else [],
            last_day=form.last_day,
        )
    )
    meant = ", ".join(here[worker_id].label for worker_id in chosen) if form.to == "chosen" else "everyone"
    note(session, who, f"Announced to {meant}: {text}")
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
    return RedirectResponse("/announcements", 303)


def find(session: Db, notice_id: int) -> Notice:
    notice = session.get(Notice, notice_id)
    if notice is None:
        raise HTTPException(404, "No such announcement")
    return notice


@router.post("/{notice_id}/stop", dependencies=[Depends(staff_only)])
def stop(session: Db, now: Now, who: Who, notice: Annotated[Notice, Depends(find)]):
    if notice.last_day >= now.date():
        notice.last_day = now.date() - timedelta(days=1)
        session.add(notice)
        session.exec(delete(OwnVoice).where(OwnVoice.notice_id == notice.id))
        note(session, who, f"Stopped the announcement: {notice.text}")
        session.commit()
    return RedirectResponse("/announcements", 303)
