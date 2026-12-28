"""Ask Site Khabar. The manager asks in any language, and a Sarvam Managed Agent of Cowork answers from the records and the guides.

The agent thinks at Sarvam. Its tools are functions that run here: they only read, and leave out what is private. See docs/helper.md."""

import json
import re
from collections.abc import Callable
from datetime import datetime
from time import monotonic
from typing import Annotated
from unicodedata import digit

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request, UploadFile
from sqlmodel import Session

from app import facts, rules
from app.auth import signed_in, staff_only
from app.budget import LimitReached
from app.deps import Db, Now, Voice
from app.feedback import WORDS as OUTSIDE
from app.forms import read_parts
from app.guides import look_in
from app.languages import ENGLISH, HINDI, NAMES, language_of, names_a_danger, supported
from app.sarvam import SarvamUnavailable, hear_parts, within
from app.templating import MENU, ask_is_on, templates, today_at

router = APIRouter(prefix="/ask", dependencies=[Depends(signed_in), Depends(staff_only)])

LONGEST = 300
# Someone waits in front of the page.
SECONDS = 20
IN_A_MINUTE, IN_A_DAY = 6, 200
AN_EMERGENCY = "112"
GUIDES = "look_in_guides"
# What stands under an answer: the page where the same can be seen.
LOOKED_AT = {
    "today_on_site": ("Today on site", "/attendance"), "open_requests": ("Open requests", "/requests"), "open_dangers": ("Open dangers", "/today"),
    "stock_and_suppliers": ("Stock and supplier offers", "/stock"), "sales_enquiries": ("Flat enquiries", "/sales"), GUIDES: ("Guides", "/help"),
}
PAGES = {path: name for _, pages in MENU for path, name, _ in pages if path != "/"} | {
    "/today": "Today", "/workers/new": "Add worker", "/suppliers": "Suppliers", "/emergency": "Emergency alert", "/help": "Help",
}
# Words that Marathi has and Hindi has not. Both have the same letters.
MARATHI = set("आहे आहेत नाही नाहीत काय कोण किती कसा कशी कसे कुठे माझे माझ्यासाठी आला आले पुरेसे पुरेसा झाले करायचा करायचे".split())
# Hindi typed in English letters, which is common on a phone. It is answered in Hindi.
TYPED_HINDI = set("aaj kaun kya nahi nahin hai hain kaise kitna kitne kitni mera mere mujhe kab kahan aaya aaye chahiye karna karu karun".split())
# For an answer that comes twice: a line that is only a page, the line in front of the second one, and words that may be missing there.
A_PAGE, A_TRANSLATION = re.compile(r"\s*/\S*\s*"), re.compile(r"^\W*(\w+\s+){0,3}(अनुवाद|translation)\W*$", re.IGNORECASE)
SIGNS = ".,:;!?।*_\"'()[]•"
OPENINGS = ("आज", "अभी", "today", "now")
AGAIN = "Your answer had a number that is in no tool result: {numbers}. Write the answer again, in the same language, only with numbers from the results."
IN_WORDS = "That was the call of a tool, not an answer. Write the answer itself, in the same language, as plain sentences."
SHORT = "Only the steps for what was asked, at most five short lines and 50 words. Leave out everything else that stands here."
LOOK_FIRST = (
    "You looked up nothing. If your answer says that you cannot or will not do it, or that you only know this site and this app, call no tool and "
    "write the same answer again, word for word. Only if it explains something or tells how the site is doing, call the tool that fits and answer from its result."
)


# The tools of the agent


def functions() -> list[dict]:
    """How the tools are described to the agent. None of them can change anything."""
    nothing = {"type": "object", "properties": {}, "additionalProperties": False}
    asked = {"type": "object", "properties": {"question": {"type": "string", "description": "Three to six English words, such as: add a worker"}}, "required": ["question"]}
    return [{"name": name, "description": tool.__doc__, "parameters": nothing} for name, tool in facts.TOOLS.items()] + [
        {"name": GUIDES, "description": "Looks into the guides of the app: how to do something, what a page is for, what the app cannot do.", "parameters": asked}
    ]


class Looking:
    """Runs what the agent asks for, for the site that is open, and keeps what it was told."""

    def __init__(self, session: Session, now: datetime, site: str, is_manager: bool):
        self.session, self.now, self.site, self.is_manager = session, now, site, is_manager
        self.looked: list[tuple[str, str]] = []
        self.told = ""

    def use(self, name: str, given: dict) -> str:
        if name == GUIDES:
            parts = look_in(str(given.get("question", ""))[:LONGEST])
            found = {"parts": parts, "how_to_answer": SHORT}
            self.looked += [(f"{part['guide']}: {part['about']}", "/help") for part in parts[:1]]
        elif name in facts.TOOLS:
            found = facts.TOOLS[name](self.session, self.now)
            # What suppliers offered is only for the manager.
            if not self.is_manager:
                found.pop("asked_suppliers", None)
            found = {"as_of": f"{self.now:%d %b %Y, %H:%M}", "site": self.site} | found
            self.looked.append(LOOKED_AT[name])
        else:
            found = {"problem": "There is no such tool"}
        text = json.dumps(found, ensure_ascii=False)
        self.told += text
        return text


# The answer is checked before anyone sees it


def in_our_digits(text: str) -> str:
    return "".join(str(digit(letter)) if letter.isdecimal() else letter for letter in text)


def numbers_in(text: str) -> set[float]:
    """Every number, in the digits of any language. 8,500 is one number, and 11:30 is two."""
    return {float(found) for found in re.findall(r"\d+(?:\.\d+)?", re.sub(r"(?<=\d),(?=\d{2,3}\b)", "", in_our_digits(text)))}


def asked_in(question: str, heard: str | None = None) -> str:
    """The language to answer in. For spoken words Sarvam says which one it was."""
    found = language_of(question, heard or "")
    words = set(re.split(r"[\s?!.,।]+", question.lower()))
    if found == HINDI and MARATHI & words:
        return "mr-IN"
    return HINDI if found == ENGLISH and len(TYPED_HINDI & words) > 1 else found


def with_language(question: str, language: str) -> str:
    return f"{question}\n\n(Answer in {NAMES[language]}, {language}, and in its own letters.)"


def made_up(answer: str, told: str, question: str) -> set[float]:
    """Numbers that stand in no tool result and not in the question. The numbering of steps does not count."""
    steps = re.compile(r"^\s*\d[.)]\s", re.MULTILINE)
    return numbers_in(steps.sub("", answer)) - numbers_in(f"{told} {question} {AN_EMERGENCY}")


def is_a_call(answer: str) -> bool:
    """Now and then the agent writes down the call of a tool instead of its answer, such as translate_text(text="...")."""
    return bool(re.match(r"\W*[a-z]+(_[a-z]+)+\s*[({]", answer))


def in_danger(question: str, language: str = "") -> str:
    return OUTSIDE[supported(language or asked_in(question))]["danger"]


def is_emergency(answer: str, looked: list) -> bool:
    """The agent names 112 without looking anything up when something is happening now. The words shown for it are ours."""
    return float(AN_EMERGENCY) in numbers_in(answer) and not looked


def says_the_same(line: str, again: str) -> bool:
    """Word for word and with the same numbers. Only a "today" or "now" in front may be missing the second time."""
    words, repeated = ([word for one in in_our_digits(part).lower().split() if (word := one.strip(SIGNS)) not in ("", "-")] for part in (line, again))
    return numbers_in(line) == numbers_in(again) and repeated in (words, words[1:] if words[:1] and words[0] in OPENINGS else words)


def said_once(answer: str) -> str:
    """Now and then the agent gives its whole answer twice. The second one is only left out when it says nothing else."""
    lines = [line for line in answer.splitlines() if re.search(r"\w", line)]
    for cut in range(1, len(lines)):
        first, again = lines[:cut], lines[cut + bool(A_TRANSLATION.search(lines[cut])):]
        texts, repeated = ([line for line in part if not A_PAGE.fullmatch(line)] for part in (first, again))
        no_new_page = {line.strip() for line in again} - set(repeated) <= {line.strip() for line in first}
        if texts and len(texts) == len(repeated) and no_new_page and all(map(says_the_same, texts, repeated, strict=True)):
            return "\n".join(first)
    return answer


def laid_out(answer: str, today: str, is_manager: bool) -> list[dict]:
    """Lines of text and links. Only pages of this app become a link, and any other address is left out."""
    lines, linked = [], set()
    for line in (line.strip() for line in answer.replace("**", "").splitlines() if re.search(r"\w", line)):
        pieces = []
        for at, piece in enumerate(re.split(r"\s*[(\[]?((?:https?://|(?<![\w.])/)[^\s()\[\]|।,;]*[\w/])[)\]]?", line.lstrip("-•* "))):
            if at % 2 == 0:
                pieces.append((piece, ""))
            elif piece in PAGES and (is_manager or piece != "/suppliers"):
                pieces.append((PAGES[piece], today if piece == "/today" else piece))
        # A line that only names pages again says nothing new.
        if linked.issuperset(piece for piece in pieces if re.search(r"\w", piece[0])):
            continue
        linked.update(piece for piece in pieces if piece[1])
        lines.append({"step": line[0] in "-•*", "pieces": [piece for piece in pieces if piece[0]]})
    return lines


# The page


def shown(request: Request, question: str = "", language: str = "", **page):
    page |= {"question": question, "asked_in": language or asked_in(question)}
    if page.get("problem") and names_a_danger(question):
        page["danger"] = in_danger(question, language)
    return templates.TemplateResponse(request, "_answer.html", page)


@router.post("")
def ask(
    request: Request, session: Db, sarvam: Voice, now: Now, background: BackgroundTasks,
    words: Annotated[str, Form(max_length=LONGEST)] = "", audio: Annotated[list[UploadFile] | None, Form()] = None,
):
    """Nothing that is asked or answered is kept here."""
    state = request.app.state
    if not ask_is_on(request):
        return shown(request, problem="off")
    if state.asked_now.is_too_many("", monotonic()) or state.asked_today.is_too_many("", monotonic()):
        return shown(request, " ".join(words.split()), problem="often")
    question, spoken = " ".join(words.split()), None
    try:
        if not question and audio:
            heard = hear_parts(sarvam.dictate, read_parts(audio))
            question, spoken = heard.text[:LONGEST].strip(), heard.language
        if not question:
            return shown(request, problem="silent")
        language = asked_in(question, spoken)
        looking = Looking(session, now, request.state.site.name, request.state.is_manager)
        answer = answered(sarvam, state.settings.cowork_agent_id, facts.cleaned(session, question), language, looking, background.add_task)
    except LimitReached:
        return shown(request, question, problem="limit")
    except SarvamUnavailable:
        return shown(request, question, problem="slow")
    if answer and is_emergency(answer, looking.looked):
        return shown(request, question, language, danger=in_danger(question, language))
    page = {"looked": list(dict.fromkeys(looking.looked)), "now": now}
    if answer is None:
        return shown(request, question, language, problem="unsure", **page)
    if LOOKED_AT["today_on_site"] in looking.looked:
        page["not_marked"] = facts.not_marked(session, rules.site_day(now))
    return shown(request, question, language, lines=laid_out(said_once(answer), today_at(request), request.state.is_manager), **page)


def answered(sarvam, agent_id: str, question: str, language: str, looking: Looking, afterwards: Callable) -> str | None:
    """The answer, or nothing when it still has a number that nobody told the agent. It has to look before it answers."""
    with within(SECONDS), sarvam.agent(agent_id, looking.use, afterwards) as talk:
        answer = talk.ask(with_language(question, language))
        if is_a_call(answer):
            answer = talk.ask(IN_WORDS)
        if not looking.looked and not is_emergency(answer, looking.looked):
            answer = talk.ask(LOOK_FIRST)
        if is_a_call(answer):
            raise SarvamUnavailable("The agent gave no answer")
        if wrong := made_up(answer, looking.told, question):
            answer = talk.ask(AGAIN.format(numbers=", ".join(f"{number:g}" for number in sorted(wrong))))
        return None if made_up(answer, looking.told, question) else answer
