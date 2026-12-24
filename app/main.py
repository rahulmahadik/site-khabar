import secrets
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, select

from app import rules
from app.config import SITE_TIMEZONE, Settings
from app.conversation import CallEnded, TurnInProgress, start_call, take_turn
from app.db import make_engine
from app.languages import HTML_LANG, NAMES
from app.models import Alert, Attendance, Call, Report, Turn, Worker
from app.sarvam import Sarvam, SarvamUnavailable
from app.seed import seed

HERE = Path(__file__).resolve().parent
MAX_AUDIO_BYTES = 5 * 1024 * 1024

templates = Jinja2Templates(HERE / "templates")
templates.env.filters.update(
    mask=rules.mask_phone,
    rupees=rules.rupees,
    days=rules.days_text,
    topic=lambda topic: topic.replace("_", " ").capitalize(),
    language=lambda code: NAMES.get(code, "Hindi"),
    html_lang=lambda code: HTML_LANG.get(code, "hi"),
)


def get_session(request: Request):
    with Session(request.app.state.engine) as session:
        yield session


def get_sarvam(request: Request) -> Sarvam:
    return request.app.state.sarvam


def site_now() -> datetime:
    return datetime.now(SITE_TIMEZONE)


Db = Annotated[Session, Depends(get_session)]
Voice = Annotated[Sarvam, Depends(get_sarvam)]
Now = Annotated[datetime, Depends(site_now)]


def unused_phone(session: Session) -> str:
    while True:
        phone = f"+9100001{secrets.randbelow(100_000):05d}"
        if not session.exec(select(Worker).where(Worker.phone == phone)).first():
            return phone


def speak(sarvam: Sarvam, text: str, language: str) -> list[str]:
    try:
        return sarvam.speak(text, language)
    except SarvamUnavailable:
        return []


def create_app(settings: Settings | None = None, engine=None, sarvam=None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.engine = engine or make_engine(settings.database_url)
        app.state.sarvam = sarvam or Sarvam(settings.sarvam_api_key.get_secret_value())
        with Session(app.state.engine) as session:
            seed(session)
        yield

    app = FastAPI(title="Site Khabar", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    @app.exception_handler(SarvamUnavailable)
    def sarvam_unavailable(_request: Request, _error: SarvamUnavailable):
        return PlainTextResponse("The voice service did not answer", status_code=503)

    @app.get("/")
    def console(request: Request, session: Db, now: Now):
        return templates.TemplateResponse(request, "console.html", board(session, now))

    @app.get("/board")
    def board_panel(request: Request, session: Db, now: Now):
        return templates.TemplateResponse(request, "_board.html", board(session, now))

    @app.get("/voice")
    def voice(request: Request, session: Db, sarvam: Voice):
        workers = session.exec(select(Worker).order_by(Worker.id)).all()
        return templates.TemplateResponse(
            request, "voice.html", {"workers": workers, "ready": sarvam.ready}
        )

    @app.post("/voice/calls")
    def begin_call(request: Request, session: Db, sarvam: Voice, caller: Annotated[str, Form()]):
        if caller == "unknown":
            phone = unused_phone(session)
        else:
            worker = session.get(Worker, int(caller)) if caller.isdecimal() else None
            if worker is None:
                raise HTTPException(404, "No such worker")
            phone = worker.phone
        call, greeting = start_call(session, phone)
        worker = session.get(Worker, call.worker_id) if call.worker_id else None
        return templates.TemplateResponse(
            request,
            "_call.html",
            {
                "call": call,
                "worker": worker,
                "greeting": greeting,
                "clips": speak(sarvam, greeting, call.language),
            },
        )

    @app.post("/voice/calls/{call_id}/turns")
    def add_turn(
        request: Request,
        session: Db,
        sarvam: Voice,
        now: Now,
        call_id: UUID,
        turn_id: Annotated[UUID, Form()],
        audio: UploadFile,
    ):
        call = session.get(Call, str(call_id))
        if call is None:
            raise HTTPException(404, "No such call")
        recording = audio.file.read(MAX_AUDIO_BYTES + 1)
        if not recording:
            raise HTTPException(422, "The recording is empty")
        if len(recording) > MAX_AUDIO_BYTES:
            raise HTTPException(413, "The recording is too long")
        mime = (audio.content_type or "audio/webm").split(";")[0]
        try:
            turn: Turn = take_turn(session, sarvam, call, str(turn_id), recording, mime, now)
        except TurnInProgress:
            raise HTTPException(409, "This recording is already being handled") from None
        except CallEnded:
            raise HTTPException(409, "This call has ended") from None
        return templates.TemplateResponse(
            request,
            "_turn.html",
            {"call": call, "turn": turn, "clips": speak(sarvam, turn.reply, call.language)},
        )

    return app


def board(session: Session, now: datetime) -> dict:
    workers = {worker.id: worker for worker in session.exec(select(Worker))}
    attendance = session.exec(
        select(Attendance).where(Attendance.day == now.date()).order_by(Attendance.updated_at.desc())
    ).all()
    alerts = session.exec(select(Alert).order_by(Alert.id.desc()).limit(20)).all()
    reports = session.exec(
        select(Report).where(Report.status == "open").order_by(Report.id.desc()).limit(50)
    ).all()
    return {
        "workers": workers,
        "attendance": attendance,
        "alerts": alerts,
        "reports": reports,
        "today": now.date(),
    }


app = create_app()
