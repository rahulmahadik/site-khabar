"""Site announcements. Each worker hears a new one at the start of their next call. Nobody is called."""

from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import Field
from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Session, func, select

from app import rules
from app.audit import Who, note
from app.auth import signed_in, staff_only
from app.deps import Db, Now, Voice
from app.forms import ConsoleForm, Given, check
from app.models import Call, Notice, NoticeHeard, Worker, utc_now
from app.sarvam import SarvamUnavailable
from app.templating import templates

router = APIRouter(prefix="/announcements", dependencies=[Depends(signed_in)])

MAX_DAYS = 60


class NoticeForm(ConsoleForm):
    text: str = Field(min_length=1, max_length=300)
    days: int = Field(ge=1, le=MAX_DAYS)


def current(session: Session, site_id: int | None, today: date) -> list[Notice]:
    here = select(Notice).where(Notice.site_id == site_id, Notice.last_day >= today)
    return session.exec(here.order_by(Notice.id)).all()


def news_for(session: Session, call: Call, worker: Worker, today: date) -> str:
    """Notices this worker has not heard. The same call always gets the same ones."""
    heard = {
        row.notice_id: row.call_id
        for row in session.exec(select(NoticeHeard).where(NoticeHeard.worker_id == worker.id))
    }
    spoken = []
    for notice in current(session, worker.site_id, today):
        if heard.get(notice.id, call.id) != call.id:
            continue
        session.exec(
            insert(NoticeHeard)
            .values(notice_id=notice.id, worker_id=worker.id, call_id=call.id, at=utc_now())
            .on_conflict_do_nothing()
        )
        spoken.append(notice.texts.get(call.language, notice.text).strip(" .।") + ". ")
    return "".join(spoken)


@router.get("")
def notices_page(request: Request, session: Db, now: Now):
    heard = dict(
        session.exec(select(NoticeHeard.notice_id, func.count()).group_by(NoticeHeard.notice_id)).all()
    )
    page = {
        "notices": session.exec(select(Notice).order_by(Notice.id.desc()).limit(30)).all(),
        "heard": heard,
        "workers": len(session.exec(rules.working()).all()),
        "today": now.date(),
    }
    return templates.TemplateResponse(request, "notices.html", page)


@router.post("", dependencies=[Depends(staff_only)])
def write(session: Db, sarvam: Voice, now: Now, who: Who, given: Given):
    form, problems = check(NoticeForm, given)
    if problems:
        raise HTTPException(422, "Write the announcement and choose how many days")
    texts, untranslated = {}, []
    for language in sorted(set(session.exec(rules.working(Worker.language)))):
        try:
            texts[language] = sarvam.translate(form.text, "en-IN", language)
        except SarvamUnavailable:
            untranslated.append(language)
    last_day = now.date() + timedelta(days=form.days - 1)
    session.add(Notice(text=form.text, texts=texts, untranslated=untranslated, last_day=last_day))
    note(session, who, f"Announced: {form.text}")
    session.commit()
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
        note(session, who, f"Stopped the announcement: {notice.text}")
        session.commit()
    return RedirectResponse("/announcements", 303)
