"""What every open page asks for every few seconds: the numbers in the menu and the newest danger."""

from fastapi import APIRouter, Depends, Request
from sqlmodel import func, select

from app.auth import signed_in
from app.deps import Db
from app.models import Alert, Worker
from app.templating import templates
from app.waiting import waiting

router = APIRouter(dependencies=[Depends(signed_in)])


@router.get("/live")
def live(request: Request, session: Db):
    alert = session.exec(select(Alert).where(Alert.state == "live", Alert.handled_at.is_(None)).order_by(func.coalesce(Alert.live_at, Alert.created_at).desc())).first()
    worker = session.get(Worker, alert.worker_id) if alert and alert.worker_id else None
    claimed = session.get(Worker, alert.claimed_by) if alert and alert.claimed_by else None
    page = {"counts": waiting(session), "alert": alert, "worker": worker, "claimed": claimed, "trouble": request.app.state.health.trouble()}
    return templates.TemplateResponse(request, "_live.html", page)
