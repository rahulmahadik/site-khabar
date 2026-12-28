import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from app import (
    adverts,
    answers,
    api_docs,
    ask,
    attendance,
    audit,
    auth,
    blocking,
    calls,
    console,
    cowork,
    emergency,
    feedback,
    front,
    gear,
    help,
    hooks,
    identity,
    issues,
    khabar,
    leaving,
    live,
    logins,
    manager_app,
    morning,
    notices,
    own_voice,
    papers,
    partners,
    phone_app,
    plan,
    printing,
    reports,
    requests,
    review,
    sales,
    search,
    settings_page,
    stock,
    story,
    suppliers,
    to_confirm,
    tools,
    undo,
    visits,
    voice,
    wages,
    watch,
    work_round,
    workers,
)
from app.body_limit import BodyLimit
from app.budget import LimitReached, Replies
from app.call_log import CallLog
from app.config import Settings
from app.db import make_engine
from app.deps import site_now
from app.health import Health
from app.limits import Counts
from app.missed import free_unfinished_turns
from app.outbound import Outbound
from app.sample_numbers import ONLY_SAMPLES, RealNumber, no_real_numbers
from app.samples import WithSamples
from app.sarvam import Sarvam, SarvamUnavailable
from app.seed import seed
from app.templating import STATIC, templates

ROUTED = (
    auth,
    console,
    front,
    morning,
    plan,
    work_round,
    story,
    khabar,
    attendance,
    review,
    requests,
    answers,
    issues,
    reports,
    stock,
    suppliers,
    gear,
    notices,
    own_voice,
    blocking,
    search,
    live,
    undo,
    printing,
    feedback,
    settings_page,
    logins,
    help,
    ask,
    api_docs,
    workers,
    leaving,
    wages,
    calls,
    emergency,
    audit,
    voice,
    phone_app,
    manager_app,
    tools,
    to_confirm,
    visits,
    papers,
    partners,
    adverts,
    sales,
    hooks,
    cowork,
    watch,
)

HEADERS = {
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; media-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "Referrer-Policy": "same-origin",
    "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
    # The page for when there is no internet has to work on every address.
    "Service-Worker-Allowed": "/",
}


def comes_from_another_site(request: Request) -> bool:
    """A form on a foreign page. The phone agent and the webhooks are no browsers and prove themselves in other ways."""
    machine = request.url.path.startswith(("/tools/", "/hooks/", "/cowork/"))
    return request.method not in ("GET", "HEAD") and not machine and request.headers.get("sec-fetch-site") == "cross-site"


async def add_safety_headers(request: Request, call_next):
    refused = comes_from_another_site(request)
    response = PlainTextResponse("This came from another site", 403) if refused else await call_next(request)
    response.headers.update(HEADERS)
    if "static" not in request.url.path:
        response.headers.setdefault("Cache-Control", "no-store")
    elif "v" in request.query_params and response.status_code < 400:
        # This address changes with the content.
        response.headers["Cache-Control"] = "public, max-age=86400"
    return response


async def error_page(request: Request, page: dict, status: int):
    # The menu counts what is open, and that must not hold up everyone else.
    return await run_in_threadpool(templates.TemplateResponse, request, "error.html", page, status)


def add_error_pages(app: FastAPI) -> None:
    @app.exception_handler(403)
    @app.exception_handler(404)
    @app.exception_handler(405)
    @app.exception_handler(409)
    @app.exception_handler(422)
    async def refused(request: Request, error: HTTPException):
        if "text/html" not in request.headers.get("accept", ""):
            return await http_exception_handler(request, error)
        page = {"title": "That did not work", "advice": f"{error.detail}."}
        if error.status_code in (404, 405):
            page = {"title": "Page not found", "advice": "The link may be old or mistyped."}
        if error.status_code == 403:
            page = {"title": "Not allowed", "advice": f"{error.detail}. Sign in with the right password."}
        return await error_page(request, page, error.status_code)

    @app.exception_handler(RequestValidationError)
    async def misread(request: Request, error: RequestValidationError):
        if "text/html" not in request.headers.get("accept", ""):
            # Without what was sent: it can hold a number or a letter that no answer can repeat.
            return JSONResponse({"detail": [{key: one[key] for key in ("type", "loc", "msg")} for one in error.errors()]}, 422)
        page = {"title": "That did not work", "advice": "Something in the link or the form is not right."}
        return await error_page(request, page, 422)

    @app.exception_handler(UnicodeEncodeError)
    async def no_letter(request: Request, _error: UnicodeEncodeError):
        """Half of a letter, which nothing can store."""
        return await refused(request, HTTPException(422, "Something in the text cannot be read"))

    @app.exception_handler(OverflowError)
    async def out_of_range(request: Request, _error: OverflowError):
        """A number or a day in the address that no record can have."""
        return await refused(request, HTTPException(404, "Not found"))

    @app.exception_handler(500)
    def broken(request: Request, _error: Exception):
        page = {"title": "Something went wrong", "advice": "Try again in a moment."}
        return templates.TemplateResponse(request, "error.html", page, status_code=500)

    @app.exception_handler(LimitReached)
    def limit_reached(request: Request, _error: LimitReached):
        cannot_count = request.app.state.visitor.used_up == "count"
        title = "The demo cannot take your own words right now" if cannot_count else "The free tries are used up"
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": title}, 429)
        if "HX-Request" in request.headers:
            return templates.TemplateResponse(request, "_limit.html", headers={"HX-Reswap": "beforeend"})
        page = {"title": title, "advice": "The ready sentences and everything else still work."}
        return templates.TemplateResponse(request, "error.html", page, 429)

    @app.exception_handler(RealNumber)
    def real_number(request: Request, _error: RealNumber):
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": ONLY_SAMPLES}, 422)
        if "HX-Request" in request.headers:
            return templates.TemplateResponse(request, "_only_samples.html", {"words": ONLY_SAMPLES}, headers={"HX-Reswap": "beforeend"})
        return templates.TemplateResponse(request, "error.html", {"title": "That did not work", "advice": ONLY_SAMPLES}, 422)

    @app.exception_handler(SarvamUnavailable)
    def sarvam_unavailable(request: Request, _error: SarvamUnavailable):
        if "text/html" in request.headers.get("accept", "") and "HX-Request" not in request.headers:
            page = {"title": "The voice service did not answer", "advice": "Try again in a moment."}
            return templates.TemplateResponse(request, "error.html", page, status_code=503)
        return PlainTextResponse("The voice service did not answer", status_code=503)


def create_app(
    settings: Settings | None = None, engine=None, sarvam=None, outbound=None, demo: bool = False
) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        app.state.engine = engine or make_engine(settings.database_url)
        service = sarvam or Sarvam(settings.sarvam_api_key.get_secret_value(), health=app.state.health)
        app.state.sarvam = WithSamples(service) if demo else service
        app.state.outbound = outbound or Outbound(settings)
        app.state.call_log = CallLog(settings)
        with Session(app.state.engine) as session:
            seed(session, site_now().date())
            identity.give_numbers(session)
            free_unfinished_turns(session)
        working = [asyncio.create_task(watch.keep_watch(app.state))]
        if settings.morning_summary == "on":
            working.append(asyncio.create_task(morning.every_morning(app.state.engine, app.state.sarvam)))
        yield
        for task in working:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="Site Khabar", lifespan=lifespan, openapi_url=None, dependencies=[Depends(no_real_numbers)])
    app.state.demo = demo
    # The first page of the demo is shown here. In the public demo a visitor's own copy is already past it.
    app.state.door = demo
    app.state.last_page = ""
    # Only the public demo has visitors.
    app.state.visitor = None
    app.state.health = Health()
    app.state.tried = {}
    app.state.undo = {}
    app.state.news_sound = Replies()
    app.state.feedback_from = Counts(feedback.AN_HOUR, feedback.FROM_ONE_ADDRESS)
    app.state.asked_now, app.state.asked_today = Counts(60, ask.IN_A_MINUTE), Counts(24 * 3600, ask.IN_A_DAY)
    app.state.cowork_asked = Counts(60, cowork.IN_A_MINUTE)
    app.state.cowork_wrong = Counts(60, cowork.WRONG_IN_A_MINUTE)
    templates.env.globals["undo_offer"] = undo.on_offer
    app.middleware("http")(add_safety_headers)
    app.add_middleware(BodyLimit)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    for module in ROUTED:
        app.include_router(module.router)
    app.include_router(manager_app.opening)
    app.include_router(story.moved)
    app.include_router(logins.own)
    app.include_router(feedback.public)
    app.include_router(sales.public)
    app.include_router(hooks.results)

    app.add_exception_handler(auth.SignInNeeded, auth.sign_in_needed)

    add_error_pages(app)
    return app


app = create_app()
