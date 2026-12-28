"""An announcement spoken in the voice of the manager or supervisor who asks for it.

The recording is both the consent and the sample. It is used while the request runs and never stored, here or as a
saved voice at Sarvam. Only the finished announcement is kept, until it stops playing.
"""

import hmac
import io
import re
import secrets
import wave
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from difflib import SequenceMatcher
from hashlib import sha256
from time import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from sqlmodel import Session, delete, select

from app.audit import Who, note
from app.auth import COOKIE, signed_in, staff_only
from app.budget import LimitReached
from app.deps import Db, Now, Voice
from app.forms import read_recording
from app.models import Notice, OwnVoice, utc_now
from app.notices import find
from app.sarvam import Sarvam, SarvamUnavailable
from app.spoken_numbers import digit_runs
from app.templating import templates

KEY = secrets.token_bytes(32)
# Each code is for one person, one announcement and a few minutes, so an old recording cannot be used.
CODE_SECONDS = 600
SHORTEST, LONGEST = 4, 15
MAX_TEXT = 1000
ALIKE = 0.7
CONSENT = {
    "en-IN": "I am speaking myself, and I agree that my voice may read out this announcement. My code is {code}.",
    "hi-IN": "यह मेरी अपनी आवाज़ है, और मेरी सहमति है कि यह घोषणा मेरी आवाज़ में सुनाई जाए। मेरा कोड है {code}।",
}
REFUSALS = {"not", "no", "never", "don't", "dont", "disagree", "नहीं", "नही", "ना", "मत", "असहमत"}


def not_for_visitors(request: Request) -> None:
    if request.app.state.visitor:
        raise HTTPException(403, "The demo copies nobody's voice")


router = APIRouter(prefix="/announcements/{notice_id}/voice", dependencies=[Depends(signed_in), Depends(staff_only)])
Found = Annotated[Notice, Depends(find)]


def code_for(request: Request, notice: Notice, ago: int = 0) -> str:
    window = int(time() // CODE_SECONDS) - ago
    about = f"{notice.id} {request.cookies.get(COOKIE)} {window}"
    number = int.from_bytes(hmac.digest(KEY, about.encode(), sha256)[:4])
    return "".join(str(number // 9**place % 9 + 1) for place in range(4))


def words_of(text: str) -> list[str]:
    return re.sub(r"[^\w\s']", " ", text.lower()).split()


def agrees(said: str, sentence: str, codes: list[str]) -> bool:
    """The right code, and the words of the sentence without a refusal in them."""
    if "".join(digit_runs(said)) not in codes:
        return False
    spoken = [word for word in words_of(said) if not digit_runs(word)]
    meant = words_of(sentence.format(code=""))
    return not REFUSALS & set(spoken) and SequenceMatcher(None, spoken, meant).ratio() >= ALIKE


def seconds_in(recording: bytes) -> float:
    try:
        with wave.open(io.BytesIO(recording)) as sound:
            return sound.getnframes() / sound.getframerate()
    except (wave.Error, EOFError, ZeroDivisionError):
        return 0


def say_it(sarvam: Sarvam, sample: bytes, texts: dict[str, str]) -> dict[str, bytes]:
    """One recording for each language. Where it fails, the workers hear the usual voice."""

    def one(item):
        language, text = item
        try:
            return language, sarvam.speak_as(sample, text, language)
        except SarvamUnavailable:
            return language, b""

    short = [(language, text) for language, text in texts.items() if len(text) <= MAX_TEXT]
    with ThreadPoolExecutor(4) as workers:
        return {language: sound for language, sound in workers.map(one, short) if sound}


def show(request: Request, notice: Notice, problem: str = "", status: int = 200):
    language = request.state.reader.language
    page = {
        "notice": notice,
        "sentence": CONSENT[language].format(code=" ".join(code_for(request, notice))),
        "sentence_language": language,
        "ready": request.app.state.sarvam.ready,
        "problem": problem,
    }
    return templates.TemplateResponse(request, "own_voice.html", page, status_code=status)


def still_playing(notice: Notice, today: date) -> None:
    if notice.last_day < today:
        raise HTTPException(409, "This announcement has finished")


@router.get("", dependencies=[Depends(not_for_visitors)])
def voice_page(request: Request, now: Now, notice: Found):
    still_playing(notice, now.date())
    return show(request, notice)


@router.post("", dependencies=[Depends(not_for_visitors)])
def make(request: Request, session: Db, sarvam: Voice, now: Now, who: Who, notice: Found, audio: UploadFile):
    still_playing(notice, now.date())
    sample, _ = read_recording(audio)
    if not SHORTEST <= seconds_in(sample) <= LONGEST:
        return show(request, notice, "Read the whole sentence. It takes between 4 and 15 seconds.", 422)
    language = request.state.reader.language
    try:
        said = sarvam.transcribe(sample, "audio/wav", language).text
    except LimitReached:
        raise
    except SarvamUnavailable:
        return show(request, notice, "Your voice could not be heard just now. Try again in a moment.", 503)
    codes = [code_for(request, notice, ago) for ago in (0, 1)]
    if not agrees(said, CONSENT[language], codes):
        return show(request, notice, "I could not hear the whole sentence with the code. Read it once more.", 422)
    made = say_it(sarvam, sample, notice.texts)
    if not made:
        return show(request, notice, "Your voice could not be made just now. Workers hear the usual voice.", 503)
    session.exec(delete(OwnVoice).where(OwnVoice.notice_id == notice.id))
    for code, sound in made.items():
        session.add(OwnVoice(notice_id=notice.id, language=code, sound=sound, who=who, agreed_at=utc_now()))
    note(session, who, f"Agreed to use their own voice for the announcement: {notice.text}")
    session.commit()
    return RedirectResponse("/announcements", 303)


@router.get("/{language}.mp3")
def listen(session: Db, notice: Found, language: str):
    spoken = session.get(OwnVoice, (notice.id, language))
    if spoken is None:
        raise HTTPException(404, "No such recording")
    return Response(spoken.sound, media_type="audio/mpeg")


@router.post("/delete")
def remove(session: Db, who: Who, notice: Found):
    if session.exec(delete(OwnVoice).where(OwnVoice.notice_id == notice.id)).rowcount:
        note(session, who, f"Deleted the own voice of the announcement: {notice.text}")
    session.commit()
    return RedirectResponse("/announcements", 303)


def delete_finished(session: Session, today: date) -> None:
    over = select(Notice.id).where(Notice.last_day < today)
    session.exec(delete(OwnVoice).where(OwnVoice.notice_id.in_(over)))
    session.commit()


def speak_with_own_voice(session: Session, sarvam: Sarvam, text: str, language: str) -> list[str]:
    """The reply as sound clips, with the announcements in it in the voice they were recorded for."""
    pieces = [text]
    for spoken, notice in session.exec(
        select(OwnVoice, Notice).join(Notice, Notice.id == OwnVoice.notice_id).where(OwnVoice.language == language)
    ):
        words = notice.texts.get(language, "").strip(" .।")
        for number, piece in enumerate(pieces):
            if isinstance(piece, str) and words and words in piece:
                before, after = piece.split(words, 1)
                pieces[number : number + 1] = [before, spoken.sound, after.lstrip(" .।")]
                break
    clips = []
    for piece in pieces:
        if isinstance(piece, bytes):
            clips.append(b64encode(piece).decode())
        elif piece.strip(" .।"):
            clips += sarvam.speak(piece.strip(), language)
    return clips

