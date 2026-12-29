"""What a caller has told in this call. Each thing is noted in the same breath, without a question, and can be changed at
any time. One yes at the end saves what counts."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from contextvars import copy_context
from datetime import datetime, timedelta
from textwrap import shorten
from uuid import NAMESPACE_URL, uuid5

from sqlmodel import Session, and_, or_, select

from app import alarms, records, rules, two_days, visits
from app import parts as parts_of
from app.languages import ENGLISH, language_of, say_date, say_overtime, ways
from app.leave_answers import names_a_day, read_answer
from app.models import Call, Report, Review, Turn, Worker, utc_now
from app.own_records import as_record
from app.putting_right import only_wrong, plain, things_in
from app.repeats import same_problem
from app.sarvam import SarvamUnavailable
from app.site_words import (
    A_SENTENCE,
    count_said,
    inside_a_sentence,
    is_only_a_number,
    item_named,
    means_everything,
    no_need,
    nothing_more,
    plain_no,
    plain_words,
    plain_yes,
    refuses,
    starts_with_no,
    takes_back,
    to_you,
)
from app.spoken_numbers import one_by_one
from app.topics import (
    CHANGES,
    IN_WORDS,
    LABELS,
    LISTS,
    NEED_ANSWER,
    NEW_AMOUNT,
    ONLY_THE_NEW,
    SHAPES,
    WHO,
    changed,
    in_order,
    instructions,
)

LIKELY = 0.6
SURE = 0.9
MAYBE_MORE = 0.5
MAYBE_BACK = 0.2
# Asked once and then once more in other words. After that it is noted in the caller's own words.
MAX_MISSES = 3
UNCLEAR_TWICE = 2
# A phone call that has been quiet for so long is over, also if nobody told the app.
QUIET_FOR = timedelta(minutes=5)
MOST_AT_ONCE = 4
# After one of these the caller can no longer know what is noted.
NOT_CLEAR = ("what_to_change", "which_to_change", "take_out_it", "ask_leave_out", "unclear", "pass_on", "left_out", "say_again", "not_heard")
ONE_KIND = {"material", "tools"}
# These are read out in the caller's own words.
TOLD_IN_WORDS = ("safety", "tools", "work_update", "wish", "correction")
COUNTS = {"tools": "count", "material": "quantity", "attendance": "overtime_hours"}

REPLY_QUESTION = {
    "type": "choice",
    "instructions": "The phone line has read everything back and asked if it is right. What did the worker answer?",
    "criteria": {
        "yes": "Says a clear yes, or that it is right, or to go ahead",
        "no": "Says that it is not right, or refuses, without saying what is wrong",
        "change": "Says what is wrong or gives another detail, also after a no, such as: no, half day",
        "wait": "Asks to wait a moment",
        "again": "Asks to hear it again, or did not hear it",
        "unclear": "Only a filler sound such as hmm or uh, a question, or no clear answer",
    },
}
# A long yes such as "yes, it is all right" sounds a little like news about the day, so this is asked by itself.
BESIDE_YES_QUESTION = {
    "type": "noul",
    "instructions": "Beside saying yes or that it is right, does the worker also tell a new fact or ask for a new thing, such as: "
    "yes, and I also need a helmet?",
}
DOES = {
    "adds": "Tell something new, ask something, say yes or no, or say that it was all",
    "changes": "Put right a detail of something noted, such as: no, 3000. Or: not cement, sand. Or: make it half a day",
    "removes": "Want something noted taken away and nothing in its place, such as: remove that. Or: leave the leave. Or: no, do not tell the manager",
    "separate": "Say that this is another one, beside a noted one of the same kind, and not a change of it",
}
TURN = {
    "tells": "Tell, ask, wish or complain about something, also if it begins with okay, no or thank you",
    "nothing_more": "Answer that there is nothing else or that it is enough, or say thanks or goodbye, also with a few words "
    "after it that have no clear meaning",
    "will_tell": "Say only that there is something more, or ask the line to listen, without telling yet what it is",
    "wait": "Ask the line to wait, to hold on or to stay on the line, also because somebody calls them or they will be right back",
    "again": "Ask to hear once more what the line has just said, or say that they did not hear or understand it",
    "no_meaning": "Broken or cut off words from which nobody could tell what is meant",
}
WHICH_TO_LEAVE_OUT = "The phone line asked whether to leave out all of the noted things or only one. Which of them does the worker name?"
FINISHED = "Is the worker saying they have nothing more to say, or goodbye?"
ASKED_FOR_MORE = " The phone line has just asked if there is anything else, so a plain no means nothing more."


def id_after(draft: dict, what: str) -> str:
    """The same every time, so nothing sent twice is noted twice."""
    return str(uuid5(NAMESPACE_URL, f"{draft['id']} {what}"))


def without_wording(fields: dict) -> dict:
    return {key: value for key, value in fields.items() if key not in ("summary", "summary_en", "spoken", "unconfirmed")}


def one_by_one_of(draft: dict) -> list[dict]:
    """A note for each thing that was told in one sentence. The first keeps the id."""
    alone = {key: value for key, value in draft.items() if key != "items"} | {"of": draft["id"]}
    items = draft.get("items") or [{"fields": draft["fields"], "shown": draft.get("shown", {})}]
    return [alone | item | ({"id": id_after(draft, f"item {at}")} if at else {}) for at, item in enumerate(items)]


def same_place(new: dict, old: dict) -> bool:
    """Whether a new note takes the place of an old one, because a worker has only one of these."""
    if (new["topic"], new["about"]) != (old["topic"], old["about"]):
        return False
    now, before = new["fields"], old["fields"]
    topic = new["topic"]
    if topic in ("attendance", "times"):
        return now["day"] == before["day"]
    if topic == "transport":
        return now["way"] == before["way"]
    if topic in ("advance", "wages"):
        return True
    if topic == "leave":
        return now["leave_from"] <= before["leave_to"] and before["leave_from"] <= now["leave_to"]
    if topic in ("material", "tools") and (now["item"] or before["item"]):
        return now["item"].lower() == before["item"].lower()
    if topic in ("cancel", "correction"):
        return all(now.get(key) == before.get(key) for key in ("what", "replaces", "day"))
    return parts_of.is_within(now["summary"], before["summary"]) or parts_of.is_within(before["summary"], now["summary"])


def one_source(new: str, old: str | None) -> str:
    """What was told in two ways, such as by voice and typed, counts as told in the browser."""
    return new if old in (None, new) else "browser"


def put_together(new: dict, old: dict) -> dict:
    """The new note in the old place. What was not said again stays as it was."""
    fields, before = new["fields"], old["fields"]
    if new["topic"] == "times":
        fields = fields | {key: before[key] for key in ("came", "left") if fields[key] is None}
    if new["topic"] == "material" and not fields["quantity"]:
        fields = fields | {key: before[key] for key in ("quantity", "spoken", "summary_en")}
    if new["topic"] == "material" and not fields.get("needed_on"):
        fields = fields | {"needed_on": before.get("needed_on", "")}
    if new["topic"] == "tools" and not fields["item_count"]:
        fields = fields | {"item_count": before["item_count"]}
    if new["topic"] == "work_update":
        fields = fields | {"finished_plan_id": fields.get("finished_plan_id") or before.get("finished_plan_id")}
    if new["topic"] in (*IN_WORDS, "message") and parts_of.is_within(fields["summary"], before["summary"]):
        fields = fields | {key: before[key] for key in ("summary", "summary_en")}
    said = [words for words in old["said"] if words not in new["said"]]
    return new | {"id": old["id"], "of": old["of"], "fields": fields, "said": [*said, *new["said"]], "danger": new["danger"] or old["danger"]}


def in_own_words(draft_id: str, said: list[str], about: int | None = None) -> dict:
    """Something no field fits. A person reads the caller's own words."""
    words = " / ".join(dict.fromkeys(said))
    return {
        "id": draft_id, "of": draft_id, "topic": "message", "said": said, "danger": False, "about": about,
        "fields": {"summary": words, "summary_en": ""}, "shown": {"Details": words},
    }


def is_about_a_note(call: Call) -> bool:
    """Whether the open question is about something that stands in the notes already."""
    return bool(call.draft) and any(note["id"] == call.draft["id"] for note in call.noted)


def left_open(call: Call) -> list[dict]:
    """Everything in a call that got no yes, also what a question was still open about."""
    draft, notes = call.draft, [*call.noted]
    # The line went dead before they could say it better. A word or two alone tells nobody anything.
    a_sentence = draft and draft["topic"] == "message" and len(set(" ".join(draft["said"]).split())) >= A_SENTENCE
    if a_sentence:
        notes.append(in_own_words(draft["id"], draft["said"], draft.get("about")))
    elif draft and draft["topic"] not in (*WHO, "all", "message") and draft.get("said") and not is_about_a_note(call):
        whole = draft.get("fields") and draft["topic"] != "visit"
        notes.append(draft if whole else in_own_words(draft["id"], draft["said"], draft.get("about")))
    notes += [in_own_words(id_after({"id": call.id}, item["said"]), [item["said"]]) for item in call.waiting]
    guest = call.guest or {}
    if guest.get("said") and guest.get("why") and not (draft and draft["topic"] in ("visit", "question")):
        # They told what it is about, and the line went dead before it was clear who they are.
        notes.append(in_own_words(id_after({"id": call.id}, "guest"), guest["said"]))
    return notes


def end_call(session: Session, call: Call, now: datetime) -> None:
    """The call is over. What was noted without a last yes goes to a person, so nothing is lost."""
    alarms.leave_open_after(session, call.id)
    call.danger = None
    if call.state == "ended":
        return
    left = left_open(call)
    visit = call.draft if call.draft and call.draft["topic"] in ("visit", "question") and call.draft.get("fields") else None
    if visit:
        visits.keep(session, call, visit, now, follow_up=visit["topic"] == "visit")
    worker = session.get(Worker, call.worker_id) if call.worker_id else None
    for item in left[bool(visit):]:
        about = session.get(Worker, item["about"]) if isinstance(item.get("about"), int) else worker
        reporter_id = worker.id if worker and about is not worker else None
        origin = records.Origin(item.get("source", call.source), call.id, call.phone, reporter_id, call.pin_was_right)
        item = item | {"fields": item["fields"] | {"unconfirmed": True}}
        records.hold_for_review(session, about, item, origin, now)
    # The list of calls still says what was left open.
    call.state, call.draft, call.waiting, call.noted = "ended", None, [], left
    session.add(call)


def go_on(session: Session, call: Call) -> None:
    """The caller speaks again after the call was taken as over. The notes are theirs again and nobody else's to check."""
    held = select(Review).where(Review.call_id == call.id, Review.status == "waiting")
    ids = [note["id"] for note in call.noted]
    for review in session.exec(held.where(Review.draft_id.in_(ids))):
        session.delete(review)
    call.state, call.last_at = "listening" if call.worker_id else "identity", utc_now()
    session.add(call)


def end_quiet_calls(session: Session, now: datetime, phone: str = "", but: str = "") -> None:
    """Calls that went quiet a while ago, or the earlier calls of a phone that rings again. A call in which nothing was
    said yet is not quiet, it has only just begun."""
    going_on = select(Call).where(Call.state != "ended", Call.id != but)
    # A call from an older version has no time of its last words.
    without_time = and_(Call.last_at.is_(None), Call.id.in_(select(Turn.call_id).where(Turn.done)))
    over = going_on.where(Call.phone == phone) if phone else going_on.where(or_(Call.last_at < now - QUIET_FOR, without_time))
    for call in session.exec(over):
        end_call(session, call, now)
    session.commit()


class Notes:
    """The part of a conversation that keeps the notes and puts one reply together from them."""

    def begin_notes(self) -> None:
        self.new, self.changed, self.gone, self.answers = [], [], [], []
        # Things that were told once more and are the same as before.
        self.same = []
        # What the notes in the caller's own words mean, for a visitor of the demo who does not read their language.
        self.in_english = {}
        self.separate = self.saved = self.told_again = self.asks_already = self.asked_what_it_was = False

    # What is said

    def once(self, key: str, **values) -> str:
        """A line in words that were not used yet in this call. Nothing, if all of them were."""
        for at, line in enumerate(ways(self.call.language, key)):
            if f"{key} {at}" not in self.call.told:
                self.call.told = [*self.call.told, f"{key} {at}"]
                return line.format(**values)
        return ""

    def okay(self) -> str:
        """A few ways to say okay, one after the other."""
        said = ways(self.call.language, "okay")
        used = [line for line in self.call.told if line.startswith("okay ")]
        self.call.told = [*self.call.told, f"okay {len(used)}"]
        return said[len(used) % len(said)]

    def question(self, key: str, **values) -> str:
        """One short question. It comes a second time only in other words."""
        return self.once(key, **values) or self.once("say_again") or self.say("tell_that_part")

    def noted_line(self) -> str:
        """What was just noted, changed or taken out, in one breath."""
        lines = []
        wishes = [note for note in self.new if note["topic"] == "wish"]
        others = [note for note in self.new if note["topic"] != "wish"]
        noted = ("wrote", others), ("wrote_for_the_manager", wishes), ("now_it_is", self.changed), ("taken_out", self.gone)
        for key, items in noted:
            told = list(dict.fromkeys(self.phrase(item) for item in items if not item.get("quiet")))
            if told:
                lines.append(self.say(key, about="; ".join(told)))
        return f"{self.okay()}, {inside_a_sentence(' '.join(lines))}" if lines else ""

    def tell(self, question: str = "") -> str:
        """The whole reply: what was noted, an answer, and then a question or the way on."""
        if not question and not self.asks_already:
            question = self.ask_if_right() if self.is_at_the_end else self.once("more")
        text = " ".join(filter(None, [self.noted_line(), *self.answers, question]))
        if not text:
            # Every way to ask for more was used, and nothing is different. The caller still needs an answer.
            self.changed = self.same
            text = self.noted_line() or ways(self.call.language, "more")[-1]
        return text

    def phrase(self, item: dict) -> str:
        """A note in the language that is spoken now, short enough for a list."""
        topic, fields = item["topic"], item["fields"]
        if topic == "wages":
            text = self.say("about_wages")
        elif topic == "message":
            text = self.say("about_message")
        elif topic == "wish":
            text = fields["spoken"].strip(" .।")
        elif topic == "cancel":
            old = records.target(self.session, self.person(item), topic, fields)
            text = self.say("about_cancel", old=self.aloud(old) if old else fields["old"])
        elif topic == "attendance":
            text = self.day_worked(fields)
        elif topic == "times":
            text = self.aloud(as_record(item))
            text = text if fields["day"] == self.shift_day.isoformat() else f"{self.day_name(fields['day'])}: {text}"
        elif topic in ("transport", "advance", "leave", "material"):
            text = self.aloud(as_record(item))
        else:
            text = shorten(fields["summary"], 120, placeholder="").strip(" .।,")
            if fields.get("finished_plan_id"):
                text = f"{text}; {self.say('task_done')}"
        self.keep_the_english(topic, fields, text)
        if topic in IN_WORDS and self.call.language == ENGLISH:
            text = inside_a_sentence(to_you(text))
        if (fields.get("replaces") or (topic == "attendance" and fields.get("old"))) and topic not in ("cancel", "correction"):
            old = records.target(self.session, self.person(item), topic, fields)
            text = self.say("in_place_of", old=self.aloud(old), new=text) if old else text
        other = self.person(item)
        if item.get("about") and other:
            whose = self.say("about_other", name=other.name, number=one_by_one(other.number or "")).rstrip(" ।.")
            text = f"{whose}: {text}"
        return text

    def keep_the_english(self, topic: str, fields: dict, text: str) -> None:
        """The record has it already, so nothing is translated."""
        if not self.demo or topic not in (*TOLD_IN_WORDS, "material"):
            return
        # That the task of the day is done has a line of its own.
        said, english = text.removesuffix(f"; {self.say('task_done')}"), fields.get("summary_en", "")
        if topic == "material":
            said, english = fields["spoken"], rules.with_quantity(fields["item"], fields["quantity"])
        if language_of(english) != ENGLISH:
            # Now and then the model copies the words instead.
            english = fields.get("item", "")
        if english := english.strip(" .।"):
            self.in_english[said] = inside_a_sentence(to_you(english))

    def with_english(self, item: dict) -> dict:
        """Now and then the model gives no English. The demo needs it for its visitors, so there the words are translated once."""
        fields = item["fields"]
        if not self.demo or self.sarvam is None or self.call.language == ENGLISH or item["topic"] not in TOLD_IN_WORDS:
            return item
        english = self.english_of(fields["summary"], fields.get("summary_en", ""))
        return item | {"fields": fields | {"summary_en": english}} if english else item

    def english_of(self, said: str, known: str) -> str:
        """What the model gave already, or one translation. Nothing if neither is in English."""
        if known.strip() and language_of(known) == ENGLISH:
            return known
        with suppress(SarvamUnavailable):
            told = self.sarvam.retell(said, self.call.language, ENGLISH).strip()
            if told and language_of(told) == ENGLISH:
                return told
        return ""

    def day_worked(self, fields: dict) -> str:
        minutes = fields["overtime_minutes"]
        # When a day is changed, "no overtime" is said too.
        extra = f", {say_overtime(self.call.language, minutes)}" if minutes or fields.get("old") or fields.get("taken_back") else ""
        part = self.say("full" if fields["half_days"] == 2 else "half")
        if fields["day"] == self.today.isoformat():
            return self.say("about_today", part=part) + extra
        return f"{self.day_name(fields['day'])}: {part}{extra}"

    def day_name(self, day: str) -> str:
        return say_date(self.call.language, datetime.fromisoformat(day).date())

    def person(self, item: dict) -> Worker | None:
        about = item.get("about")
        return self.session.get(Worker, about) if isinstance(about, int) else self.worker

    # Noting and changing

    def keep_note(self) -> None:
        """Moves the filled draft to the notes. A second word about the same thing takes the place of the first."""
        draft, self.call.draft = self.call.draft, None
        self.call.state, self.call.misses = "listening", 0
        for item in one_by_one_of(draft):
            self.keep_one(item)

    def keep_one(self, item: dict) -> None:
        item = self.with_english({"source": self.source} | item)
        if self.separate:
            item = item | {"beside": True}
        # A leave that was asked about while it changed is still in the notes, and has another day now.
        old = next((note for note in self.call.noted if note["id"] == item["id"] and item["topic"] == "leave"), None)
        old = old or next((note for note in self.call.noted if not self.separate and same_place(item, note)), None)
        old = old or self.told_in_other_words(item)
        if old is None:
            self.call.noted = [*self.call.noted, item]
            self.new.append(item)
            return
        kept = put_together(item, old) | {"source": one_source(item["source"], old.get("source"))}
        self.call.noted = [kept if note is old else note for note in self.call.noted]
        if without_wording(kept["fields"]) != without_wording(old["fields"]) or self.has_new_words(kept, old):
            self.changed.append(kept)
        else:
            (self.changed if self.told_again else self.same).append(kept)

    def has_new_words(self, kept: dict, old: dict) -> bool:
        return kept["topic"] in ("safety", "work_update", "correction") and kept["fields"]["summary"] != old["fields"]["summary"]

    def told_in_other_words(self, item: dict) -> dict | None:
        """The phone agent can pass on one problem twice, with two tools and in other words."""
        alike = [note for note in self.call.noted if (note["topic"], note["about"]) == (item["topic"], item["about"])]
        if self.call.source != "phone" or self.sarvam is None or not alike or item["topic"] not in ("safety", "work_update"):
            return None
        told = {note["id"]: note["fields"]["summary_en"] or note["fields"]["summary"] for note in alike}
        same = same_problem(self.sarvam, item["fields"]["summary_en"] or item["fields"]["summary"], told)
        return next((note for note in alike if note["id"] == same), None)

    def note_words(self, said: list[str], about: int | None = None, quiet: bool = False) -> None:
        """What could not be made out, for the manager, in the caller's own words."""
        note = in_own_words(id_after({"id": self.call.id}, " / ".join(said)), said, about) | {"quiet": quiet, "source": self.source}
        if all(other["id"] != note["id"] for other in self.call.noted):
            self.call.noted = [*self.call.noted, note]
            self.new.append(note)

    def questions_about_notes(self) -> dict:
        """Asked in the same request as the topics, to save time. The notes are only in these questions, so an old danger
        does not make new words sound like one."""
        notes = self.call.noted
        if not notes:
            return {}
        listed = {str(at): self.for_the_model(note) for at, note in enumerate(notes, 1)}
        told = "; ".join(f"{at}: {text}" for at, text in listed.items())
        does = {"type": "choice", "instructions": f"Noted so far for this worker: {told}. What do the new words do?", "criteria": DOES}
        if len(notes) == 1:
            return {"does": does}
        which = f"Which of the noted things do the new words change or take away? If they name none, it is the last one, {len(notes)}."
        return {"does": does, "which": {"type": "choice", "instructions": which, "criteria": listed | {"all": "All of them"}}}

    def for_the_model(self, note: dict) -> str:
        if note["topic"] in (*IN_WORDS, "message", "correction"):
            return f"{LABELS.get(note['topic'], 'Message')}, {shorten(note['fields']['summary'], 160, placeholder='')}"
        return f"{LABELS.get(note['topic'], 'Message')}, {self.phrase(note)}"

    def turn_question(self) -> dict:
        """What the words do, seen together with the last line of the agent. That line is only in this question, so that it
        does not sound like a topic."""
        last = shorten(self.call.last_line, 400, placeholder="") or self.say("ask_topic")
        asked = f"The phone line has just said to the worker: \"{last}\" What do the words of the worker do?"
        return {"type": "choice", "instructions": asked, "criteria": TURN}

    def turn_is(self, answers: dict) -> str:
        """Nothing if the words tell something of their own, or if it is not clear enough."""
        kinds = answers.get("turn") or {}
        best = max(kinds, key=kinds.get, default="tells")
        # "Hold on, I am coming" is a little of both, and both ask the agent to wait for them.
        holds = kinds.get("wait", 0) + kinds.get("will_tell", 0) if best in ("wait", "will_tell") else 0
        return best if best != "tells" and max(kinds[best], holds) >= LIKELY else ""

    def change_asked_for(self, answers: dict | None) -> str:
        """Whether the words change what is noted. A number alone, such as "no, 3000", can do nothing else."""
        if not self.call.noted or self.turn.alerted:
            return ""
        if is_only_a_number(self.turn.said):
            return "changes"
        does = (answers or {}).get("does") or {}
        best = max(does, key=does.get, default="adds")
        if best == "removes" and does[best] < SURE and self.turn_is(answers) == "nothing_more":
            # "Well... let it be" ends the call, and the day of work that was noted stays.
            return ""
        if best == "removes" and self.is_about_something_else():
            return ""
        if best == "removes" and self.names_the_overtime() and any(note["topic"] == "attendance" for note in self.meant(answers)):
            # Without the overtime, the day of work still counts.
            best, does = "changes", does | {"changes": does[best]}
        return best if best != "adds" and does[best] >= LIKELY else ""

    def meant(self, answers: dict | None) -> list[dict]:
        """The notes that the words are about. A thing they name counts more than what a model chose."""
        notes = self.call.noted
        named = item_named(self.turn.said).lower()
        by_name = [note for note in notes if named and note["fields"].get("item", "").lower() == named]
        if by_name:
            return by_name[-1:]
        which = (answers or {}).get("which") or {}
        best = max(which, key=which.get, default="")
        if best == "all":
            return notes
        return [notes[int(best) - 1]] if best.isdecimal() and which[best] >= LIKELY else notes[-1:]

    def to_change(self, answers: dict | None) -> dict | None:
        """The note that a change is about, or nothing if it is something new. "2000 advance, no, 3000" never changes the
        day of work."""
        chosen = self.meant(answers)[-1]
        named = {topic for topic in CHANGES if (answers or {}).get(topic, 0) >= LIKELY}
        named |= ONE_KIND if named & ONE_KIND else set()
        fits = not named or chosen["topic"] in named or chosen["topic"] not in CHANGES or answers[chosen["topic"]] >= LIKELY
        if fits or is_only_a_number(self.turn.said):
            return chosen
        other = next((note for note in reversed(self.call.noted) if note["topic"] in named), None)
        if other or chosen["topic"] != "advance":
            return other
        # "Not that, write 1500" can sound a little like many things, and it is still about the sum.
        surely = ((answers or {}).get("does") or {}).get("changes", 0) >= SURE and not any(answers[topic] >= SURE for topic in named if topic in answers)
        return chosen if surely else None

    def take_out(self, chosen: list[dict]) -> None:
        for note in chosen:
            self.call.noted = [other for other in self.call.noted if other["id"] != note["id"]]
            self.gone.append(note)

    def change(self, chosen: dict, tells_more: bool = False, shape=None) -> str:
        """Only the new words are read, and they change only what they name. What is different is told."""
        before = self.call.noted
        family = [note["id"] for note in before if note["of"] == chosen["of"] and note["id"] != chosen["id"]]
        self.call.noted = [note for note in before if note["id"] != chosen["id"]]
        self.separate = chosen.get("beside", False)
        self.source = one_source(self.source, chosen.get("source"))
        shape, is_same = (shape, True) if shape else self.changed_shape(chosen)
        self.only_new_words = shape is not None
        told, misses = self.call.told, self.call.misses
        asked = self.fill(chosen["topic"], [*chosen["said"], self.turn.said], chosen["id"], chosen["danger"], chosen["about"], shape)
        if asked and shape is None and chosen.get("read"):
            # The new words name no detail, and all of the others are known already.
            asked, self.call.told, self.call.misses, self.call.noted = "", told, misses, before
            self.clear()
        if asked:
            # Something is still missing. The note stays as it was until that is known.
            self.call.noted = before
            return asked
        if chosen["topic"] == "message":
            return ""
        fresh = [note for note in self.new if note["topic"] == chosen["topic"]]
        still = next((note for note in fresh if same_place(note, chosen)), None)
        self.new = [note for note in self.new if note not in fresh]
        if still and without_wording(still["fields"]) == without_wording(chosen["fields"]) and still["topic"] not in IN_WORDS:
            fresh.remove(still)
        self.changed += [note for note in fresh if note["id"] not in family]
        self.keep_places(before)
        if is_same and not self.changed:
            self.changed.append(chosen)
        if self.new or self.changed or self.answers or tells_more:
            return ""
        is_the_only_one = chosen["topic"] == "leave" and chosen.get("read") and sum(note["topic"] == "leave" for note in before) == 1
        if is_the_only_one and (len(before) == 1 or "leave" in things_in(plain(self.turn.said))):
            return self.ask_how_long(chosen)
        question = self.ask_what_to_change()
        if question:
            self.wait_for_the_yes(question, asks_what=True)
        else:
            self.note_words([self.turn.said], chosen["about"])
        return question

    def changed_shape(self, note: dict) -> tuple:
        """The note with its change, and whether the words only tell again what is noted. There is no shape if they name
        no detail at all. Then they are read together with the first ones."""
        topic, before = note["topic"], note.get("read")
        if topic not in CHANGES or before is None or self.sarvam is None:
            return None, False
        asked = (NEW_AMOUNT if topic == "advance" else instructions(topic, self.language_name())) + ONLY_THE_NEW
        new = self.sarvam.extract(asked, self.turn.said, CHANGES[topic][0]).model_dump()
        if topic == "leave" and not names_a_day(new) and not is_only_a_number(self.turn.said):
            # "Not one day, make it two" is too short for the form of a whole request.
            days = read_answer(self.sarvam, self.turn.said)
            if days["number_of_days"] not in (0, before["number_of_days"]):
                new |= {key: days[key] for key in ("number_of_days", "summary", "summary_en")}
        key = COUNTS.get(topic)
        if key and (topic != "attendance" or new["overtime_said"]):
            count = count_said(self.turn.said, new[key], before[key])
            if topic == "tools" and count != new[key]:
                # What the model wrote tells of the wrong count too.
                item = new["item"] or before["item"]
                new |= {"summary": self.turn.said, "summary_en": f"{rules.with_quantity(item, str(count))} needed" if item and count else ""}
            new[key] = count
        if topic == "attendance":
            new = self.with_last_words(self.without_what_is_to_come(new))
        after = changed(topic, before, new)
        is_same = after == before and any(new[key] not in ("", 0, False, "not_said") for fields in CHANGES[topic][1] for key in fields)
        # A note from a tool of its own has no words that could be read once more, only the name of its topic.
        if after == before and not is_same and topic not in note["said"] and not self.to_come:
            return None, False
        return SHAPES[topic](items=[after]) if topic in LISTS else SHAPES[topic](**after), is_same

    def keep_places(self, before: list[dict]) -> None:
        places = {note["id"]: at for at, note in enumerate(before)}
        self.call.noted = sorted(self.call.noted, key=lambda note: places.get(note["id"], len(places)))

    def stands_beside(self, note: dict) -> bool:
        """'Separate, not instead' about a note that was going to take the place of a saved one."""
        if "replaces" not in note["fields"] or note["topic"] == "cancel":
            return False
        fields = {key: value for key, value in note["fields"].items() if key not in ("replaces", "old")}
        shown = {key: value for key, value in note["shown"].items() if key != "In place of"}
        alone = note | {"fields": fields, "shown": shown, "beside": True}
        self.call.noted = [alone if other is note else other for other in self.call.noted]
        self.changed.append(alone)
        return True

    # Reading several things at once

    def read_together(self, waiting: list[dict]) -> dict[int, object]:
        """Several things in one sentence are read at the same time, so the caller waits only once."""
        wanted = [item for item in waiting if item["topic"] in SHAPES and item["topic"] not in ("correction", "my_records")]
        if len(wanted) < 2 or self.sarvam is None or getattr(self.sarvam, "at_once", 1) < 2:
            return {}
        language = self.language_name()

        def read(item: dict):
            try:
                return two_days.of_day(self.sarvam.extract(instructions(item["topic"], language) + two_days.only(item.get("day", ""), item["said"]), in_order([item["said"]]), SHAPES[item["topic"]]), item.get("day", ""))
            except SarvamUnavailable as error:
                return error

        with ThreadPoolExecutor(MOST_AT_ONCE) as pool:
            jobs = [(item, pool.submit(copy_context().run, read, item)) for item in wanted]
            return {id(item): job.result() for item, job in jobs}

    # The end of the call

    @property
    def is_at_the_end(self) -> bool:
        return self.call.state == "listening" and "all_right 0" in self.call.told and bool(self.call.noted)

    def sum_up(self) -> str:
        """Everything that is noted, once, with the one question that saves it."""
        if self.call.waiting and self.worker and self.sarvam and not self.call.danger:
            # Something they told is still in line behind a question.
            return self.go_through()
        if not self.call.noted:
            return self.say_goodbye()
        if all(note["topic"] == "wish" for note in self.call.noted) and not self.maybe_taken_back():
            # It goes on in their own words and was just read back. There is no sum, day or danger that needs a yes.
            reply = f"{self.save_all()} {self.say_goodbye()}"
            # The phone agent hangs up after "done", and would go on listening after "saved".
            self.saved = self.call.source != "phone"
            return reply
        text = self.whole_list() or self.ask_if_right()
        self.wait_for_the_yes(text)
        return text

    def maybe_taken_back(self) -> bool:
        """In doubt, the agent asks before anybody is told."""
        return ((self.heard or {}).get("does") or {}).get("removes", 0) >= MAYBE_BACK

    def take_back(self) -> str:
        """The caller does not want the manager to hear it. That also works a moment after the goodbye."""
        if self.call.noted:
            self.call.noted = []
        for record in self.passed_on():
            if isinstance(record, Review):
                self.session.delete(record)
            else:
                records.cancel(self.session, self.worker, record, self.now, self.worker.label)
        self.clear()
        return self.say("not_told")

    def passed_on(self) -> list[Report | Review]:
        """What has gone to the manager in this call, or waits for a check, and is not answered yet."""
        sent = select(Report).where(Report.call_id == self.call.id, Report.topic == "wish", Report.status == "open")
        held = select(Review).where(Review.call_id == self.call.id, Review.topic == "wish", Review.status == "waiting")
        return [*self.session.exec(sent).all(), *self.session.exec(held).all()]

    def has_wishes(self) -> bool:
        """Whether words for the manager are all that could be taken back."""
        if self.call.noted:
            return all(note["topic"] == "wish" for note in self.call.noted)
        return bool(self.passed_on())

    def whole_list(self, again: bool = False) -> str:
        """Everything that is noted. After something unclear it is read again, also if all ways to say it were used."""
        values = {
            "who": self.say("to_name", name=self.worker.name) if self.worker else "",
            "list": "; ".join(dict.fromkeys(self.phrase(note) for note in self.call.noted)),
        }
        text = self.once("all_right", **values)
        if not text and (self.was_unclear or again):
            self.call.told = [*self.call.told, "all_right again"]
            text = ways(self.call.language, "all_right")[-1].format(**values)
        return text.strip()

    def whole_list_again(self) -> str:
        text = self.whole_list(again=True)
        self.wait_for_the_yes(text)
        return text

    @property
    def was_unclear(self) -> bool:
        """Something was not understood since the list was read the last time."""
        last = next((line for line in reversed(self.call.told) if line.startswith((*NOT_CLEAR, "all_right"))), "all_right")
        return not last.startswith("all_right")

    def ask_if_right(self) -> str:
        if self.was_unclear:
            text = self.whole_list()
            self.wait_for_the_yes(text)
            return text
        text = self.once("still_right") or self.say("say_yes")
        self.wait_for_the_yes(" ".join(filter(None, [self.noted_line_again(), text])))
        return text

    def noted_line_again(self) -> str:
        return "; ".join(self.phrase(note) for note in self.changed or self.new or self.call.noted)

    def wait_for_the_yes(self, read_back: str, asks_what: bool = False) -> None:
        facts = [(note["id"], sorted(without_wording(note["fields"]).items(), key=str)) for note in self.call.noted]
        self.call.draft = {
            "id": str(uuid5(NAMESPACE_URL, repr((self.call.id, "all", self.times_saved, facts)))), "topic": "all", "said": [], "danger": False,
            "about": None, "fields": {"notes": len(facts)}, "shown": {}, "read_back": read_back, "language": self.call.language,
            "asks_what": asks_what,
        }
        self.call.state = "confirming"

    @property
    def times_saved(self) -> int:
        """The same thing told again after a save is a new question with its own yes."""
        return sum(line.startswith("saved ") for line in self.call.told)

    def save_all(self) -> str:
        """The one yes. Only here does anything that was noted become a record."""
        notes, counts = self.call.noted, []
        for note in notes:
            self.call.draft = note
            subject = self.subject
            reporter_id = self.worker.id if self.worker and subject is not self.worker else None
            origin = records.Origin(note.get("source", self.call.source), self.call.id, self.call.phone, reporter_id, self.gave_pin)
            counts.append(self.save_one(note, subject, origin))
            self.forget_unconfirmed(note, subject)
        self.call.noted, self.call.speaks_for, self.saved = [], None, True
        # What is told from here on gets its own summary.
        told = [line for line in self.call.told if not line.startswith(("all_right", "still_right"))]
        self.call.told = [*told, f"saved {self.times_saved}"]
        self.clear()
        lines = [self.say("all_saved")]
        if any(note["topic"] in NEED_ANSWER for note in notes):
            lines.append(self.say("sent"))
        if not all(counts):
            lines.append(self.say("checked_later"))
        return " ".join(lines)

    def forget_unconfirmed(self, note: dict, subject: Worker | None) -> None:
        """The same thing from a call that broke off has its yes now, so it no longer waits for a check."""
        if subject is None:
            return
        waiting = select(Review).where(
            Review.worker_id == subject.id, Review.topic == note["topic"], Review.status == "waiting", Review.phone == self.call.phone
        )
        for review in self.session.exec(waiting).all():
            fields = review.draft["fields"]
            words = (fields.get("summary"), note["fields"].get("summary")) if note["topic"] in (*IN_WORDS, "message") else (1, 1)
            if fields.get("unconfirmed") and without_wording(fields) == without_wording(note["fields"]) and words[0] == words[1]:
                self.session.delete(review)

    def say_goodbye(self) -> str:
        who = self.say("to_name", name=self.worker.name) if self.worker else ""
        # The phone agent hangs up by itself, and the caller may still think of something.
        self.call.state = "listening" if self.call.source == "phone" and self.worker else "ended"
        return self.say("goodbye", who=who)

    def leave_to_a_person(self) -> str:
        """No clear yes came, also after it was asked again. A person looks at the notes."""
        end_call(self.session, self.call, self.now)
        return f"{self.say('kept')} {self.say_goodbye()}"

    def hear_the_end(self) -> str:
        """The answer to 'is everything right?'. It can also be a change, or one more thing."""
        said, draft = self.turn.said, self.call.draft
        if takes_back(said) and self.has_wishes():
            return self.take_back()
        if self.is_refused(said):
            return self.leave_out()
        if plain_yes(said):
            return self.whole_list_again() if self.asks_what_is_wrong else f"{self.save_all()} {self.say_goodbye()}"
        if plain_no(said) or only_wrong(said):
            return self.not_right_yet(is_no=True)
        if asked := self.hear_what_is_wrong():
            return asked
        questions = {**self.topic_questions(), **self.questions_about_notes(), "answer": REPLY_QUESTION, "beside_yes": BESIDE_YES_QUESTION}
        answers = self.ask(questions)
        answer = answers["answer"]
        does = self.change_asked_for(answers)
        put_right = self.put_right(answers)
        if put_right is not None:
            return put_right
        if answer["yes"] >= SURE and does not in ("changes", "removes") and not self.asks_what_is_wrong:
            found = self.topics_in(answers)
            # Better one question too many than something told and lost.
            more = self.trouble or (found and (answers["beside_yes"] >= MAYBE_MORE or answers[found[0]] >= SURE))
            asks = not (more or self.turn.alerted) and answers["asks"] >= LIKELY and answers["beside_yes"] >= MAYBE_MORE
            text = self.save_all()
            if not (more or asks or self.turn.alerted):
                return f"{text} {self.say_goodbye()}"
            self.answers.append(text)
            if asks:
                self.note_words([said], quiet=True)
                self.answers.append(self.say("ask_the_manager"))
                return self.tell()
            self.take_found(answers)
            return self.go_through()
        if answer.get("wait", 0) >= LIKELY:
            return self.say("wait")
        if answer.get("again", 0) >= LIKELY:
            return self.whole_list_again()
        self.call.state, self.call.draft = "listening", None
        misses = self.call.misses
        if does or self.topics_in(answers) or self.turn.alerted or self.trouble or answers["asks"] >= LIKELY:
            return self.hear_among_notes(answers, does)
        self.call.misses = misses
        self.call.draft = draft
        return self.not_right_yet(is_no=answer["no"] >= LIKELY)

    @property
    def asks_what_is_wrong(self) -> bool:
        """A yes to "what shall I change?" is no yes to the list, so the list is read again before anything is saved."""
        return (self.call.draft or {}).get("asks_what", False)

    def is_refused(self, said: str) -> bool:
        """A clear "leave it" to what was read back. After "shall I keep it like this?" that can also be a yes."""
        asked_to_keep = self.call.draft["read_back"].endswith(ways(self.call.draft["language"], "still_right")[-1])
        may_be_a_yes = asked_to_keep and not starts_with_no(said)
        return (refuses(said) and not may_be_a_yes) or (self.call.misses > 0 and no_need(said))

    def leave_out(self, everything: bool = False) -> str:
        """Drops what was read back, so that no later yes can save it. With several things the line asks which. A
        safety report stays."""
        if self.has_wishes():
            return self.take_back()
        refused = [note for note in self.call.noted if note["topic"] != "safety"]
        if not refused:
            return self.not_right_yet(is_no=True)
        if len(refused) > 1 and not (everything or means_everything(self.turn.said)):
            return self.ask_what_to_leave_out(refused)
        self.call.noted = [note for note in self.call.noted if note not in refused]
        # What is told from here on gets its own summary.
        self.call.told = [line for line in self.call.told if not line.startswith(("all_right", "still_right", *NOT_CLEAR))]
        return self.drop_it()

    def drop_it(self) -> str:
        self.clear()
        self.refused = "dropped"
        self.answers.append(self.say("dropped"))
        return self.go_through()

    def ask_what_to_leave_out(self, notes: list[dict]) -> str:
        question = self.once("ask_leave_out") or self.say("ask_leave_out")
        things = [{"id": note["id"], "label": LABELS.get(note["topic"], "Message"), "words": self.phrase(note)} for note in notes]
        self.call.draft = {
            "id": self.call.draft["id"], "topic": "leave_out", "said": [], "danger": False, "about": None, "things": things, "read_back": question,
        }
        self.call.state = "clarifying"
        return question

    def hear_what_to_leave_out(self) -> str:
        """The answer to "which one, or all of them?". Nothing is saved by it."""
        said, things = self.turn.said, self.call.draft["things"]
        if plain_yes(said) or refuses(said) or no_need(said) or means_everything(said):
            return self.leave_out(everything=True)
        named = [thing["id"] for thing in things if plain_words(thing["words"]) == plain_words(said)]
        if named:
            self.take_out([note for note in self.call.noted if note["id"] in named])
            self.clear()
            return self.tell()
        if plain_no(said) or self.is_all():
            return self.not_right_yet(is_no=plain_no(said))
        which = self.questions_about_notes()["which"]
        choices = which["criteria"] | {"none": "None of them, or they want to keep everything"}
        questions = self.topic_questions() | {"which": which | {"instructions": WHICH_TO_LEAVE_OUT, "criteria": choices}}
        self.heard = answers = self.ask(questions, self.call.draft["read_back"])
        if self.call.danger:
            return ""
        best = max(answers["which"], key=answers["which"].get)
        best = best if answers["which"][best] >= LIKELY else "none"
        others = self.told_beside(answers, [note["topic"] for note in self.call.noted])
        if best == "all":
            self.take_new_things(others, answers, ("cancel",))
            return self.leave_out(everything=True)
        if best == "none" and not (others or self.trouble):
            return self.not_right_yet(is_no=False)
        misses = self.call.misses
        self.clear()
        self.call.misses = misses
        return self.hear_among_notes(answers, "" if best == "none" else "removes")

    def not_right_yet(self, is_no: bool) -> str:
        """Asked once what is wrong, and never again in the same words."""
        self.call.misses += 1
        question = self.ask_what_to_change() if is_no else self.whole_list() if self.was_unclear else self.once("say_yes")
        if self.call.misses >= MAX_MISSES or not question:
            return self.leave_to_a_person()
        self.wait_for_the_yes(question, asks_what=is_no)
        return question

    def is_all(self, answers: dict | None = None) -> bool:
        return nothing_more(self.turn.said) if answers is None else answers["finished"] >= SURE

    @staticmethod
    def finished_question(noted: bool) -> dict:
        return {"type": "noul", "instructions": FINISHED + (ASKED_FOR_MORE if noted else "")}

