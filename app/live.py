"""What every open page asks for every few seconds: the numbers in the menu and the newest danger."""

from fastapi import APIRouter, Depends, Request
from sqlmodel import select

from app import alarms
from app.auth import signed_in
from app.deps import Db
from app.models import Worker
from app.templating import templates
from app.waiting import waiting

router = APIRouter(dependencies=[Depends(signed_in)])


@router.get("/live")
def live(request: Request, session: Db):
    dangers = alarms.open_dangers(session)
    named = {number for group in dangers for alert in group for number in (alert.worker_id, alert.claimed_by, alert.about_id) if number}
    workers = {worker.id: worker for worker in session.exec(select(Worker).where(Worker.id.in_(named)))}
    page = {"counts": waiting(session), "dangers": dangers, "workers": workers, "trouble": request.app.state.health.trouble()}
    return templates.TemplateResponse(request, "_live.html", page)
