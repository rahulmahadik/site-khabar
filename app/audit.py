"""Who changed what. Nothing here can be edited or removed from the console."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlmodel import Session, select

from app.auth import not_for_guests, signed_in
from app.deps import Db
from app.models import Change
from app.templating import templates

router = APIRouter(prefix="/changes", dependencies=[Depends(signed_in), Depends(not_for_guests)])

PAGE_SIZE = 50


def note(session: Session, who: str, what: str) -> None:
    """Saved together with the change itself, or not at all."""
    session.add(Change(who=who, what=what))


def get_who(request: Request) -> str:
    return request.state.role.capitalize()


Who = Annotated[str, Depends(get_who)]


@router.get("")
def changes(request: Request, session: Db, before: int | None = None):
    query = select(Change).order_by(Change.id.desc()).limit(PAGE_SIZE + 1)
    if before:
        query = query.where(Change.id < before)
    found = session.exec(query).all()
    page = {"changes": found[:PAGE_SIZE], "more": len(found) > PAGE_SIZE, "later": before is not None}
    return templates.TemplateResponse(request, "changes.html", page)
