"""A buyer's documents. Document AI reads them, the app keeps no picture, and a person confirms every field."""

import re
import secrets
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlmodel import Session

from app.audit import Who, note
from app.auth import not_for_guests, signed_in
from app.budget import LimitReached
from app.deps import Db, Voice
from app.forms import Given
from app.models import Enquiry, Paper
from app.sarvam import SarvamUnavailable
from app.stock import KINDS, MAX_PHOTO_BYTES, SURE_ENOUGH
from app.templating import templates

router = APIRouter(prefix="/sales", dependencies=[Depends(signed_in), Depends(not_for_guests)])

PAN, AADHAAR, ADDRESS = "pan", "aadhaar", "address"
NAMES = {PAN: "PAN card", AADHAAR: "Aadhaar card", ADDRESS: "Address proof"}
FIELDS = {PAN: ("name", "number"), AADHAAR: ("name", "number", "address"), ADDRESS: ("name", "address")}
LABELS = {"name": "Name", "number": "Number", "address": "Address"}
SAMPLES = Path(__file__).parent / "static" / "papers"
LONGEST = 200
# Twelve digits with any spaces or signs between them, in any script.
LONG_NUMBER = re.compile(r"\d(?:[\s\-–.]*\d){11,}")


def without_aadhaar(text: str) -> str:
    """Only the last four digits stay of every number as long as an Aadhaar number, wherever it stands."""
    return LONG_NUMBER.sub(lambda found: f"XXXX XXXX {last_four(found[0])}", text)


def last_four(text: str) -> str:
    return "".join(str(int(sign)) for sign in text if sign.isdecimal())[-4:]


def cleaned(kind: str, field: str, value) -> str:
    text = " ".join(str(value or "").split())[:LONGEST]
    if kind == AADHAAR and field == "number":
        return f"XXXX XXXX {last_four(text)}" if len(last_four(text)) == 4 else ""
    return without_aadhaar(text)


def tidy(kind: str, result: dict, marks: dict) -> dict:
    read = {}
    for field in FIELDS[kind]:
        value, mark = cleaned(kind, field, result.get(field)), marks.get(field)
        read[field] = {"value": value, "sure": bool(value) and isinstance(mark, dict) and (mark.get("confidence") or 0) >= SURE_ENOUGH}
    return read


def find_paper(session: Db, paper_id: str) -> Paper:
    paper = session.get(Paper, paper_id)
    if paper is None:
        raise HTTPException(404, "No such document")
    return paper


Found = Annotated[Paper, Depends(find_paper)]


@router.post("/enquiries/{enquiry_id:int}/documents")
def read_paper(
    request: Request, session: Db, sarvam: Voice, who: Who, enquiry_id: int, kind: Annotated[Literal["pan", "aadhaar", "address"], Form()],
    agreed: Annotated[bool, Form()] = False, photo: UploadFile | None = None,
):
    """The picture goes from the form to the reader and is never written down here."""
    enquiry, demo = session.get(Enquiry, enquiry_id), request.app.state.demo
    if enquiry is None:
        raise HTTPException(404, "No such enquiry")
    if demo and photo:
        raise HTTPException(403, "The demo reads only its own sample documents")
    if not agreed:
        return new_page(request, enquiry, "Ask the buyer first. Nothing was read.")
    content = (SAMPLES / f"{kind}.png").read_bytes() if demo else photo.file.read(MAX_PHOTO_BYTES + 1) if photo else b""
    sort = next((sort for start, sort in KINDS.items() if content.startswith(start)), None)
    if sort is None or len(content) > MAX_PHOTO_BYTES:
        return new_page(request, enquiry, "Choose a JPEG, PNG or PDF file up to 10 MB.")
    try:
        job_id = sarvam.read_paper(content, sort)
    except LimitReached:
        raise
    except SarvamUnavailable:
        return new_page(request, enquiry, "The photo could not be sent for reading. Nothing was saved. Try again.", 503)
    paper = Paper(id=secrets.token_urlsafe(8), enquiry_id=enquiry.id, kind=kind, job_id=job_id, agreed_with=who)
    session.add(paper)
    note(session, who, f"Had the {NAMES[kind]} of {enquiry.name or 'a buyer'} read. The buyer agreed")
    session.commit()
    return RedirectResponse(f"/sales/documents/{paper.id}", 303)


def new_page(request: Request, enquiry: Enquiry, problem: str = "", status: int = 422):
    page = {"enquiry": enquiry, "kinds": NAMES, "problem": problem}
    return templates.TemplateResponse(request, "sales_paper_new.html", page, status_code=status if problem else 200)


@router.get("/enquiries/{enquiry_id:int}/documents/new")
def choose_paper(request: Request, session: Db, enquiry_id: int):
    enquiry = session.get(Enquiry, enquiry_id)
    if enquiry is None:
        raise HTTPException(404, "No such enquiry")
    return new_page(request, enquiry)


def fetch(session: Session, sarvam, paper: Paper) -> None:
    """What was read is cut down before it is saved. The job is forgotten, because its answer holds the full number."""
    try:
        answer = sarvam.challan_result(paper.job_id)
    except SarvamUnavailable:
        return
    if answer is None:
        return
    read = tidy(paper.kind, answer.result, answer.annotations)
    paper.state, paper.job_id = "check" if any(field["value"] for field in read.values()) else "failed", ""
    paper.read = read if paper.state == "check" else None
    session.add(paper)
    session.commit()


@router.get("/documents/{paper_id}")
def paper_page(request: Request, session: Db, sarvam: Voice, paper: Found):
    if paper.state == "reading":
        fetch(session, sarvam, paper)
    return show(request, session, paper)


def show(request: Request, session: Session, paper: Paper, status: int = 200, problem: str = ""):
    enquiry = session.get(Enquiry, paper.enquiry_id)
    read_name = (paper.read or {}).get("name", {}).get("value", "")
    page = {
        "paper": paper, "enquiry": enquiry, "kind": NAMES[paper.kind], "fields": [(field, LABELS[field]) for field in FIELDS[paper.kind]], "problem": problem,
        "other_name": bool(read_name and enquiry.name) and not set(read_name.lower().split()) & set(enquiry.name.lower().split()),
    }
    return templates.TemplateResponse(request, "_sales_paper.html" if "HX-Request" in request.headers else "sales_paper.html", page, status_code=status)


@router.post("/documents/{paper_id}")
def confirm(request: Request, session: Db, who: Who, paper: Found, given: Given):
    if paper.state != "check":
        raise HTTPException(409, "There is nothing to confirm")
    kept = {field: cleaned(paper.kind, field, given.get(field)) for field in FIELDS[paper.kind]}
    if not all(kept.values()):
        problem = "Fill in every field. Of an Aadhaar number only the last four digits are needed." if paper.kind == AADHAAR else "Fill in every field."
        return show(request, session, paper, 422, problem)
    paper.read = {field: {"value": value, "sure": True} for field, value in kept.items()}
    paper.state, paper.checked_by = "kept", who
    session.add(paper)
    note(session, who, f"Checked the {NAMES[paper.kind]} of {session.get(Enquiry, paper.enquiry_id).name or 'a buyer'}")
    session.commit()
    return RedirectResponse(f"/sales/enquiries/{paper.enquiry_id}", 303)


@router.post("/documents/{paper_id}/delete")
def delete_paper(session: Db, who: Who, paper: Found):
    enquiry = session.get(Enquiry, paper.enquiry_id)
    session.delete(paper)
    note(session, who, f"Deleted the {NAMES[paper.kind]} of {enquiry.name or 'a buyer'}")
    session.commit()
    return RedirectResponse(f"/sales/enquiries/{enquiry.id}", 303)
