"""The Khabar: the news of the site for one day, and about a minute of it read aloud.

Plain code puts every line together from the records, and each line keeps the records it comes from. No model writes or
changes a line. What people told is given in their own words, or in the translation that the other pages show as well.
"""

import re
import tomllib
from base64 import b64decode
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from functools import partial
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import and_, exists, or_
from sqlalchemy.orm import aliased
from sqlmodel import Session, select

from app import alarms, alerting, call_back, callers, morning, review, rules, task_call, work_round
from app.attendance import Day, on_leave
from app.auth import not_for_guests, signed_in
from app.config import SITE_TIMEZONE
from app.covered import covered
from app.deps import Db, Now, Phones, Voice
from app.hindi import DATES
from app.languages import HINDI
from app.models import Alert, Answer, Attendance, Call, DailyReport, Emergency, PlanLine, Report, Review, TaskCall, Worker
from app.plan import lines_for
from app.reading import Reader, Words, html
from app.round_words import hindi_of, known
from app.sites import this_site
from app.stock import levels
from app.suppliers import on_order
from app.templating import templates
from app.topics import ISSUES, NEED_ANSWER

router = APIRouter(prefix="/khabar", dependencies=[Depends(signed_in), Depends(not_for_guests)])

TEXTS = tomllib.loads((Path(__file__).resolve().parent / "words" / "khabar.toml").read_text("utf-8"))
DANGER, WAITING, FINISHED, GOING_ON, HELD_UP, TOLD, NEEDS, SILENT, CAME = "danger", "waiting", "done", "half", "stuck", "told", "needs", "silent", "came"
# In the order of the news.
PARTS = {
    DANGER: "Dangers", WAITING: "Still waiting", FINISHED: "Finished work", GOING_ON: "Not finished", HELD_UP: "Stuck, and why",
    TOLD: "Told about the work", NEEDS: "Help and material", SILENT: "No answer", CAME: "Who came",
}
OPENING, MORE = "opening", "more"
# About a minute when it is read aloud.
MOST_LINES, MOST_WORDS, WORDS_A_SECOND = 12, 130, 2.3
# Kept free for the last sentence, which says how many lines more there are.
LAST_WORDS = 8
# Whoever told more than this is read on the page, so that no danger is too long to be heard.
LONGEST = 40
MOST_NAMES, MOST_URGENT = 3, 3
# A part with more lines than this is also told as one number.
FEW = 3
# So many lines of a part are shown on the page. The dangers are always all there.
MOST_SHOWN = 50
# How far back it looks for tasks that were put off.
LOOK_BACK = timedelta(days=14)
CHIPS = 7
NOT_CLOSED = ("open", "in_progress")
NOT_FINISHED = (task_call.HALF, task_call.NOT_STARTED, task_call.STUCK)
# The phone rang and nobody was reached.
UNREACHED = ("no_answer", "busy")
# Everyone who told of the same thing is one issue. A danger has its own part.
ONE_ISSUE = (Report.topic.in_(ISSUES), Report.danger.is_(False), Report.same_as.is_(None))


CanAsk = Callable[[Worker, PlanLine], bool]


@dataclass(frozen=True)
class Source:
    """One record that a line comes from. Like in a line, nobody's phone number or PIN ever gets into it."""

    record: str
    who: str = ""
    # None if nobody said anything. Then the note says where the line comes from.
    words: Words | None = None
    note: str = ""
    at: datetime | None = None
    how: str = ""
    # In the demo: told by the visitor, and not a sample.
    own: bool = False

    def __post_init__(self):
        object.__setattr__(self, "who", covered(self.who))
        object.__setattr__(self, "note", covered(self.note))
        if self.words:
            object.__setattr__(self, "words", self.words._replace(first=covered(self.words.first), original=covered(self.words.original)))


@dataclass(frozen=True)
class Line:
    part: str
    text: str
    sources: tuple[Source, ...] = ()
    # The page where more is to be seen, or where the yes is given.
    href: str = ""
    place: str = ""
    # The worker that the visitor of the demo has played.
    played: str = ""
    # The place is the next step of something that waits, and stands beside the line.
    is_step: bool = False
    # It waits for whoever reads the page.
    is_yours: bool = False
    # What a worker answered in a call about their task.
    is_answer: bool = False
    # What this worker has said is missing, and what was asked for already.
    is_theirs: bool = False
    # How many tasks, people or things it is about.
    counts: int = 1
    # Stays the same when the words change, so that a translation that comes later finds its line.
    name: str = ""
    # A danger, or an urgent thing. It is read first, and if it is left out the news says so.
    is_urgent: bool = False

    def __post_init__(self):
        object.__setattr__(self, "text", covered(self.text))

    @property
    def key(self) -> str:
        """Names the words, so the sound of a line that has changed is never played for the new one."""
        return sha256(self.text.encode()).hexdigest()[:16]

    @property
    def awaited(self) -> bool:
        return any(source.words is not None and source.words.awaited for source in self.sources)


class Part(NamedTuple):
    key: str
    title: str
    lines: list[Line]
    # Lines that there was no room for on the page.
    unseen: int
    # One sentence with the number, if there are more than a few lines.
    summary: Line | None

    @property
    def counts(self) -> int:
        return sum(line.counts for line in self.lines) + self.unseen

    def shown(self, heard: set[str]) -> list[Line]:
        """Everything urgent, and of the rest what there is room for and what is read aloud."""
        return [line for at, line in enumerate(self.lines) if self.key == DANGER or line.is_urgent or at < MOST_SHOWN or line.name in heard]


@dataclass(frozen=True)
class News:
    opening: Line
    parts: list[Part]
    # What is read aloud.
    spoken: list[Line]
    # Read aloud, and shown beside the line, only if the sound of a danger fails.
    unheard: Line
    # Tasks from before the days it looks back to.
    has_older: bool = False

    @property
    def lines(self) -> list[Line]:
        return [line for part in self.parts for line in part.lines]

    @property
    def seconds(self) -> int:
        return round(sum(map(words_in, self.spoken)) / WORDS_A_SECOND / 10) * 10 or 10


def words_in(line: Line) -> int:
    return len(line.text.split())


class Desk:
    """Puts the lines of one day together, for one reader."""

    def __init__(self, session: Session, reader: Reader, day: date, now: datetime, demo: bool, manager: bool, can_ask: CanAsk):
        self.session, self.reader, self.day, self.now, self.demo, self.manager, self.can_ask = session, reader, day, now, demo, manager, can_ask
        self.is_today = day == rules.site_day(now)
        self.workers = {worker.id: worker for worker in session.exec(select(Worker))}
        self.texts = TEXTS[reader.language]
        first = datetime.combine(day, time(), SITE_TIMEZONE)
        self.hours = first, first + timedelta(days=1)
        self.unseen, self.has_older = Counter(), False
        self.tasks, self.calls = lines_for(session, day), task_call.calls_on(session, day)
        self.put_off = self.tasks_put_off() if self.is_today else {}

    def say(self, key: str, **values) -> str:
        return self.texts[key].format(**values)

    def date(self, day: date) -> str:
        month = f"{day:%B}"
        return f"{day.day} {DATES[month] if self.reader.language == HINDI else month}"

    def names(self, workers: list[Worker]) -> str:
        names = [worker.name for worker in workers]
        if len(names) > MOST_NAMES:
            names = [*names[: MOST_NAMES - 1], self.say("and_more", n=len(names) - MOST_NAMES + 1)]
        return f" {self.texts['and']} ".join(filter(None, [", ".join(names[:-1]), names[-1]]))

    def understood(self, words: Words) -> str:
        """The words of a person in the language of the news, or nothing while there is no translation."""
        if words.first_in != html(self.reader.language):
            return ""
        end = "।" if self.reader.language == HINDI else "."
        # What was said in two calls stands with a line between it.
        text = re.sub(r"[\s.।]*\s/\s", f"{end} ", " ".join(words.first.split()))
        text = text if text.endswith((".", "।", "?", "!")) else f"{text}{end}"
        return self.texts["long_words"] if len(text.split()) > LONGEST else text

    def told(self, key: str, words: Words, **values) -> str:
        text = self.understood(words)
        return self.say(key, words=text or self.texts["no_words"], **values)

    def written(self, text: str) -> str:
        """What the app itself or the console has written in English, without its last dot."""
        return self.reader.line(text).first.strip(" .।")

    def on_this_day(self, *columns):
        """That one of these moments was on this day."""
        return or_(*(and_(column >= self.hours[0], column < self.hours[1]) for column in columns))

    def happened(self, moment: datetime | None) -> bool:
        return moment is not None and rules.site_day(moment) == self.day

    def is_own(self, mark: str, at: datetime) -> bool:
        """The samples of today have names such as "request-3". Only what somebody tells in the demo has a number like this."""
        if not self.demo or rules.site_day(at) != rules.site_day(self.now):
            return False
        try:
            return bool(UUID(mark))
        except ValueError:
            return False

    def how(self, source: str, mark: str, at: datetime) -> tuple[str, bool]:
        """How it was told, and whether the visitor of the demo told it."""
        own = self.is_own(mark, at)
        return "In the demo call" if own and source in ("phone", "browser") else rules.SOURCES[source], own

    # What was told to the agent

    def from_report(self, report: Report) -> Source:
        worker = callers.given_by(report, self.workers.get(report.worker_id))
        teller = self.workers.get(report.reported_by)
        words = self.reader.report(report, worker) if report.summary or report.summary_en else None
        note = "" if words else "Nothing was said beside it."
        if report.unproven_phone and not (report.danger and report.decided_by):
            note = "From another phone, please confirm" if report.worker_id else "Unknown caller, please confirm"
        how = self.how(report.source, report.draft_id, report.created_at)
        return Source(f"report {report.id}", callers.names_of(teller, worker), words, note, report.created_at, *how)

    def name(self, report: Report) -> str:
        """Who told it. A name is never translated."""
        name = callers.given_by(report, self.workers.get(report.reported_by) or self.workers.get(report.worker_id)).name
        return self.written(name) if name == callers.UNKNOWN else name

    def reports(self, *rule) -> list[Report]:
        return self.session.exec(select(Report).where(Report.status != "cancelled", *rule).order_by(Report.id)).all()

    def repeats_of(self, reports: list[Report]) -> dict[int, list[Report]]:
        """Everyone else who told of the same things."""
        again = {}
        for one in self.reports(Report.same_as.in_([report.id for report in reports])):
            again.setdefault(one.same_as, []).append(one)
        return again

    def with_repeats(self, report: Report, again: list[Report] | None = None) -> tuple[Source, ...]:
        return tuple(map(self.from_report, [report, *(self.reports(Report.same_as == report.id) if again is None else again)]))

    def played(self, sources: Iterable[Source]) -> str:
        """The worker that the visitor of the demo was. They can have asked for somebody else."""
        return next((source.who.split(",")[0] for source in sources if source.own), "")

    # Dangers

    def dangers(self) -> list[Line]:
        """What is open comes first, whenever it was told, and what was only tried out comes last."""
        (lines, tries), shown, settled = self.emergencies(), set(), []
        # What one unknown number told can be about two things, so each stands alone until somebody has looked.
        unsure = [[alert] for group in callers.to_confirm(self.session) for alert in group]
        # Only the first few are read aloud, so those where somebody is hurt come before the others.
        for group in sorted([*alarms.open_dangers(self.session), *unsure], key=lambda group: not any(alert.hurt for alert in group)):
            reports = alarms.reports_of(self.session, group)
            shown |= {report.id for report in reports}
            # Closed in Issues, while nobody has marked the alert itself. Each of the group needs a closed report.
            if len(reports) == len(group) and all(report.status == "closed" for report in reports):
                if any(self.happened(at) for one in (*group, *reports) for at in (one.created_at, getattr(one, "decided_at", None))):
                    settled.append(self.danger(group, "danger_settled"))
            elif self.is_today or any(self.happened(alert.created_at) for alert in group):
                lines.append(self.danger(group, "" if group[0].state == alarms.LIVE else "danger_unsure"))
        is_first, repair_open = (Report.danger, Report.same_as.is_(None)), alarms.repair_still_open(self.session)
        for report in self.reports(*is_first, Report.status.in_(NOT_CLOSED)):
            if report.id not in shown and (self.is_today or self.happened(report.created_at)):
                key, place = ("danger_handled", "Close in Issues") if report.id in repair_open else ("", "Issues")
                href = "/issues?show=in_progress" if key and report.status == "in_progress" else "/issues"
                line = self.danger_line(self.with_repeats(report), report.created_at, key, href, place)
                lines.append(replace(line, is_step=bool(key)))
        lines += [*(self.danger([alert], "danger_back") for alert in self.taken_back()), *settled]
        for report in self.reports(*is_first, Report.status == "closed", self.on_this_day(Report.created_at, Report.decided_at)):
            if report.id not in shown:
                lines.append(self.danger_line(self.with_repeats(report), report.created_at, "danger_settled", "/issues?show=closed", "Issues"))
        return [*lines, *(self.danger(group, "danger_settled") for group in self.marked_handled()), *tries]

    def marked_handled(self) -> list[list[Alert]]:
        """Dangers that never became a report, and that a person has marked as handled. The others have their report."""
        handled = select(Alert).where(Alert.state.in_(alarms.OPEN), Alert.handled_at.is_not(None), self.on_this_day(Alert.created_at, Alert.handled_at))
        groups = {}
        for alert in self.session.exec(handled.order_by(Alert.id)):
            groups.setdefault(alert.same_as or alert.id, []).append(alert)
        return [group for group in groups.values() if not alarms.reports_of(self.session, group)]

    def taken_back(self) -> list[Alert]:
        if self.is_today:
            return alarms.taken_back(self.session, self.now)
        return self.session.exec(select(Alert).where(Alert.state == alarms.TAKEN_BACK, self.on_this_day(Alert.created_at))).all()

    def emergencies(self) -> tuple[list[Line], list[Line]]:
        """Calls to everybody with what came of them, and those that were only tried out. One that still goes on is in the
        news of today whenever it began."""
        real, tries = [], []
        this_day = self.on_this_day(Emergency.started_at, Emergency.ended_at)
        goes_on = and_(Emergency.state == "calling", Emergency.mode == "", Emergency.started_at < self.hours[1])
        found = self.session.exec(select(Emergency).where(Emergency.started_at.is_not(None), or_(this_day, goes_on) if self.is_today else this_day).order_by(Emergency.started_at)).all()
        for one in sorted(found, key=lambda one: one.state != "calling"):
            calls = alerting.calls_of(self.session, one)
            count = alerting.summary(calls)
            what = one.texts.get(self.reader.language) or self.written(one.text)
            text = self.say("emergency_try" if one.mode else "emergency", what=what.strip(" .।"), safe=count["safe"], help=count["needs_help"], open=count["not_confirmed"])
            if one.state == "calling" and not one.mode:
                text = f"{self.texts['emergency_now']} {text}"
            sources = [Source(f"emergency {one.id}", "Emergency alert", note="Counted from the calls of this alert.", at=one.started_at)]
            for call, worker in calls:
                if call.answer == "needs_help":
                    words = self.reader.read(call.said, spoken=worker.language) if call.said else None
                    sources.append(Source(f"emergencycall {call.id}", worker.label, words, "" if words else "Needs help. Nothing else was said.", call.sent_at))
            (tries if one.mode else real).append(Line(DANGER, text, tuple(sources), f"/emergency/{one.id}", "Emergency alert", is_urgent=not one.mode))
        return real, tries

    def danger(self, group: list[Alert], key: str) -> Line:
        to_check = group[0].state == alarms.TO_CONFIRM
        first = min(alert.created_at for alert in group)
        # Whoever told that somebody is hurt is heard first.
        sources = tuple(self.from_alert(alert) for alert in sorted(group, key=lambda alert: not alert.hurt))
        return self.danger_line(sources, first, key, *(("/review", "To check") if to_check else ("/issues", "Issues")))

    def danger_line(self, sources: tuple[Source, ...], since: datetime, key: str, href: str, place: str) -> Line:
        is_new, (first, *others) = self.happened(since), sources
        text = self.told(key or ("danger" if is_new else "danger_since"), first.words or self.reader.read(""), day=self.date(rules.site_day(since)))
        # A danger can have become worse since the first told of it.
        told = self.understood(first.words).strip(" .।") if first.words else ""
        others = [one for one in others if one.words and self.understood(one.words).strip(" .।") not in ("", told)]
        if others:
            text = f"{text} {self.told('danger_also', max(others, key=lambda one: one.at).words)}"
        return Line(DANGER, text, sources, href, place, self.played(sources), is_urgent=True)

    def from_alert(self, alert: Alert) -> Source:
        worker = self.workers.get(alert.worker_id) or self.workers.get(alert.claimed_by)
        about, call = self.workers.get(alert.about_id), self.session.get(Call, alert.call_id) if alert.call_id else None
        who = callers.names_of(worker, about or worker) if worker else callers.UNKNOWN
        source = call.source if call else "phone" if alert.phone else "page"
        words = self.reader.read(alert.said, spoken=worker.language if worker else "")
        note = "From another phone, please confirm" if alert.claimed_by and not (alert.worker_id or alert.decided_by) else ""
        return Source(f"alert {alert.id}", who, words, note, alert.created_at, *self.how(source, alert.turn_id, alert.created_at))

    # The work

    def work(self) -> list[Line]:
        """The answers of the work round, and what was told about the work in other calls."""
        answers, silent, failed, open_ones, ticked, told_in = [], [], [], [], [], set()
        away = on_leave(self.session, self.day)
        for worker in self.here():
            if (task := self.tasks.get(worker.id)) is None:
                continue
            call = self.calls.get((worker.id, task.text))
            state, source = work_round.state_of(task, call), self.from_task(worker, task, call)
            if state in ANSWERED:
                told_in.add(task.done_in_call)
                answers.append((list(ANSWERED).index(state), self.answer(worker, task, state, source)))
            elif state == work_round.TICKED:
                ticked.append((worker, task, source))
            elif worker.id in away or worker.left_on == self.day:
                continue
            elif state == work_round.NO_ANSWER:
                (failed if all(one["result"] == "failed" for one in call.tries) else silent).append((worker, source))
            else:
                open_ones.append((worker, source))
        lines = [line for _, line in sorted(answers, key=lambda pair: pair[0])]
        lines += self.ticks(ticked) + self.from_daily_reports() + self.progress(told_in - {None})
        for key, group in (("no_answer", silent), ("not_reached", failed), ("not_asked" if self.is_today else "not_asked_then", open_ones)):
            if group:
                workers, sources = zip(*group, strict=True)
                lines.append(Line(SILENT, self.say(key, names=self.names(list(workers))), sources, *self.round_page, counts=len(group)))
        return lines

    def here(self) -> list[Worker]:
        """Who worked here on this day, also if it was their last."""
        return sorted((one for one in self.workers.values() if one.verified and (one.left_on is None or one.left_on >= self.day)), key=lambda one: one.name)

    @property
    def round_page(self) -> tuple[str, str]:
        return f"/work-round?day={self.day}", "Work round"

    def task_of(self, worker: Worker, task: PlanLine) -> str:
        """In Hindi as the worker hears it, if that is Hindi too."""
        in_hindi = self.reader.language == HINDI and worker.language == HINDI and task.spoken
        return in_hindi.strip(" .।") if in_hindi else self.written(task.text)

    def from_task(self, worker: Worker, task: PlanLine, call: TaskCall | None) -> Source:
        said, english, when = work_round.own_words(self.session, task, call)
        words = self.reader.read(said, english, spoken=worker.language, known=hindi_of) if said else None
        # The sample calls have no name behind them. A visitor has pressed a button.
        own = self.demo and bool(task.done_in_call or (call and call.asked_by and said))
        how = "In a call of their own" if task.done_in_call else rules.SOURCES["ready" if known(said) else "typed"] if own else rules.SOURCES["phone"]
        note = "The supervisor ticked it. The worker said nothing about it." if task.done_at else how_called(call)
        return Source(f"planline {task.id}", worker.label, words, "" if words else note, when or (call and call.sent_at), how if words else "", own)

    def answer(self, worker: Worker, task: PlanLine, state: str, source: Source) -> Line:
        call = self.calls.get((worker.id, task.text))
        # Somebody has opened it again after a look. Their own answer was clear.
        key = "opened_after" if state == task_call.TO_CHECK and call and call.state == task_call.DONE else state
        part, text = ANSWERED[state], self.say(key, name=worker.name, task=self.task_of(worker, task))
        if state == task_call.HALF and call and (one := known(call.said)) and one["english"] == NO_CEMENT:
            # The answer of the played day, as one sentence. The words themselves stand below the line.
            small = self.task_of(worker, task)
            text = self.say("half_no_cement", name=worker.name, task=small[:1].lower() + small[1:])
        elif state in WITH_THE_REASON and source.words and (words := self.understood(source.words)):
            text = f"{text} {self.say('in_words', words=words)}"
        if first := self.put_off.get((worker.id, task.text), [None])[0]:
            text = f"{text} {self.waits('open_since', first.day)}"
        return Line(part, text, (source,), *self.round_page, self.played([source]), is_answer=True)

    def ticks(self, ticked: list[tuple[Worker, PlanLine, Source]]) -> list[Line]:
        if not ticked:
            return []
        (worker, task, first), rest = ticked[0], [source for *_, source in ticked[1:]]
        lines = [Line(FINISHED, self.say("ticked", name=worker.name, task=self.task_of(worker, task)), (first,), *self.round_page)]
        if rest:
            lines.append(Line(FINISHED, self.say("ticked_many", n=len(rest)), tuple(rest), *self.round_page, counts=len(rest)))
        return lines

    def from_daily_reports(self) -> list[Line]:
        lines = []
        saved = select(DailyReport).where(DailyReport.day == self.day, DailyReport.saved_at.is_not(None)).order_by(DailyReport.saved_at)
        for report in self.session.exec(saved):
            record = report.record
            words = self.reader.read(record.get("summary") or " ".join(report.said), record["summary_en"], spoken=report.language)
            source = Source(f"dailyreport {report.id}", "The daily report of the supervisor", words, "", report.saved_at, own=self.is_own(report.id, report.saved_at))
            told = [("report_urgent", HELD_UP, text) for text in record["urgent_en"].splitlines()]
            told += [("report_stuck", HELD_UP, text) for text in record["blocked_by_en"]]
            told += [("report", TOLD, text) for text in morning.without_repeats(morning.work_lines(record))]
            for key, part, text in told:
                if text.strip():
                    lines.append(Line(part, self.told(key, self.reader.line(text)), (source,), f"/reports?day={self.day}", "Daily reports", is_urgent=key == "report_urgent"))
        return lines

    def progress(self, told_in: set[str]) -> list[Line]:
        """What was told about the work in a call of their own. It can be done or only half, so it is told in their words."""
        lines = []
        for report in self.reports(Report.topic == "work_update", Report.status == "noted", self.on_this_day(Report.created_at)):
            if report.call_id not in told_in:
                sources = (self.from_report(report),)
                lines.append(self.says("says", TOLD, report, sources, "/calls", "Call log"))
        return lines

    def says(self, key: str, part: str, report: Report, sources: tuple[Source, ...], href: str, place: str) -> Line:
        if key == "says" and report.unproven_phone and report.worker_id:
            key = "says_unproven"
        text = self.told(key, sources[0].words or self.reader.read(""), name=self.name(report))
        return Line(part, text, sources, href, place, self.played(sources))

    # What people need

    def issues(self) -> list[Line]:
        lines, started = [], []
        found = self.reports(*ONE_ISSUE, or_(and_(self.on_this_day(Report.created_at), Report.status.in_((*NOT_CLOSED, "closed"))), Report.status == "in_progress"))
        again = self.repeats_of(found)
        for report in found:
            sources = self.with_repeats(report, again.get(report.id, []))
            newest = max([report, *again.get(report.id, [])], key=lambda one: one.created_at)
            if self.happened(report.created_at) or (self.is_today and self.happened(newest.created_at)):
                key, part = "says_settled" if report.status == "closed" else "says", HELD_UP if report.topic == "work_update" else NEEDS
                href = f"/issues?show={report.status}"
                if not self.happened(report.created_at):
                    # Told again today by somebody. Their words are the news.
                    report, sources = newest, (self.from_report(newest), *(one for one in sources if one.record != f"report {newest.id}"))
                lines.append(self.says(key, part, report, sources, href, "Issues"))
            elif self.is_today:
                started.append(sources[0])
        if started:
            text = self.say("started_one") if len(started) == 1 else self.say("started", n=len(started))
            lines.append(Line(NEEDS, text, tuple(started), "/issues?show=in_progress", "Issues", counts=len(started)))
        return lines

    def low_stock(self) -> list[Line]:
        """Only today, because the list shows what is there now."""
        low = [level for level in levels(self.session) if level["low"]] if self.is_today else []
        if not low:
            return []
        what, sources = [], []
        for level in low:
            item, left = level["item"], f"{level['left'] / 1000:,.10g} {level['item'].unit}"
            orders = [ask.quantity or ask.item for ask in on_order(self.session, item.name)]
            coming = "".join(f", {self.say('ordered', what=self.reader.line(one).first)}" for one in orders)
            what.append(f"{self.written(item.name)}, {self.reader.line(left).first if level['left'] > 0 else self.texts['none_left']}{coming}")
            sources.append(Source(f"stockitem {item.id}", f"{item.name}, {left}", note="Counted from the records. Nobody said this."))
        return [Line(NEEDS, self.say("low", what="; ".join(what)), tuple(sources), "/stock", "Stock", counts=len(low))]

    # What was put off

    def waits(self, key: str, first: date) -> str:
        """How long something waits, counted from a date that is saved."""
        days = (rules.site_day(self.now) - first).days
        if days < 1:
            return self.texts[f"{key}_today"]
        return self.say(key, since=self.texts["since_yesterday"] if days == 1 else self.say("since_days", n=days))

    def still_waiting(self) -> list[Line]:
        """What waits longest comes first, whoever it is about. Only what the page has room for is put into words."""
        found = sorted([*self.requests(), *self.put_off_issues(), *self.unfinished(), *self.to_check()], key=lambda pair: pair[0])
        lines = []
        for at, (_, line) in enumerate(found):
            if isinstance(line, Line) or at < MOST_SHOWN:
                lines.append(line if isinstance(line, Line) else line())
            else:
                self.unseen[WAITING] += 1
        return lines

    def requests(self) -> list[tuple[date, Line]]:
        """Requests that nobody has answered yet, and those where the manager waits for the worker."""
        found, open_ones = [], self.reports(Report.topic.in_(NEED_ANSWER), Report.status == "open")
        asked_back = self.asked_back(open_ones)
        for report in open_ones:
            if self.is_today or self.happened(report.created_at):
                first, sources = rules.site_day(report.created_at), (self.from_report(report),)
                asked = asked_back.get(report.id)
                since = rules.site_day(asked.created_at) if asked else first
                waits = self.waits_answer(asked) if asked else self.waits("waits_yes" if self.manager else "waits_managers_yes", since)
                is_yours = self.manager and not asked
                place = "Answer the request" if is_yours else "Requests"
                text = f"{self.asked(report)} {waits}"
                found.append((since, Line(WAITING, text, sources, "/requests", place, self.played(sources), is_yours, is_yours, is_theirs=self.is_what_is_missing(report))))
        return found

    def is_what_is_missing(self, report: Report) -> bool:
        """The worker that the visitor of the demo played has said that this has run out."""
        task = self.tasks.get(report.worker_id)
        call = self.calls.get((task.worker_id, task.text)) if task else None
        if not (self.demo and self.is_today and report.topic == "material" and call and call.asked_by and call.state in WITH_THE_REASON):
            return False
        return task_call.is_same(task_call.material_word(call.said)[0], report.item)

    def asked_back(self, reports: list[Report]) -> dict[int, Answer]:
        """The questions of the manager that have no answer yet. Only the newest word about a report counts."""
        newest = {}
        for answer in self.session.exec(select(Answer).where(Answer.report_id.in_([report.id for report in reports])).order_by(Answer.id)):
            newest[answer.report_id] = answer
        return {about: answer for about, answer in newest.items() if answer.kind == call_back.QUESTION and answer.status != "answered"}

    def waits_answer(self, asked: Answer) -> str:
        """Nobody is said to owe an answer to a question that they have not heard."""
        has_heard = asked.status == "asked" or asked.told_in_call
        return self.waits("waits_answer" if has_heard else "waits_question", rules.site_day(asked.created_at))

    def asked(self, report: Report) -> str:
        # Whom it is for. Who told it stands beside the words.
        name = callers.given_by(report, self.workers.get(report.worker_id)).name
        name = self.written(name) if name == callers.UNKNOWN else name
        if report.topic != "material":
            return self.say(f"asks_{report.topic}", name=name)
        what = self.written(rules.with_quantity(report.item, report.quantity))
        if what[1:2].islower():
            what = what[0].lower() + what[1:]
        by = {"day": self.date(report.needed_on)} if report.needed_on else {}
        return self.say("material_by" if by else "material", name=name, what=what, **by)

    def put_off_issues(self) -> list[tuple[date, Callable[[], Line]]]:
        """Issues of earlier days that nobody has started on."""
        open_ones = self.reports(*ONE_ISSUE, Report.status == "open", Report.created_at < self.hours[0]) if self.is_today else []
        again, asked_back, found = self.repeats_of(open_ones), self.asked_back(open_ones), []
        for report in open_ones:
            asked = asked_back.get(report.id)
            # Closed and opened again, it waits since then.
            first = rules.site_day(asked.created_at if asked else report.decided_at or report.created_at)
            found.append((first, partial(self.put_off_issue, report, first, again.get(report.id, []), asked)))
        return found

    def put_off_issue(self, report: Report, first: date, again: list[Report], asked: Answer | None) -> Line:
        is_mine = (report.routed_to == "manager") == self.manager
        line = self.says("says", WAITING, report, self.with_repeats(report, again), "/issues", "Open in Issues")
        if asked:
            return replace(line, text=f"{line.text} {self.waits_answer(asked)}", is_step=True)
        waits = self.waits("waits_you" if is_mine else f"waits_{report.routed_to}", first)
        # Otherwise the days here and the age of the issue would not fit together.
        again = f"{self.texts['opened_again']} " if report.decided_at and first < rules.site_day(self.now) else ""
        return replace(line, text=f"{line.text} {again}{waits}", is_step=True, is_yours=is_mine)

    def tasks_put_off(self) -> dict[tuple[int, str], list[TaskCall]]:
        """Tasks that the worker called not finished on an earlier day, and that are still on the plan and not done.
        An answer of today counts too if its task was moved to another day, because it no longer stands with the others."""
        since, told = self.day - LOOK_BACK, {}
        shown = {(task.worker_id, task.text) for task in self.tasks.values()}
        calls = select(TaskCall).where(TaskCall.day <= self.day, TaskCall.state.in_(NOT_FINISHED)).order_by(TaskCall.day)
        lately = [call for call in self.session.exec(calls.where(TaskCall.day >= since)) if call.day < self.day or (call.worker_id, call.text) not in shown]
        texts, recent = {call.text for call in lately}, {(call.worker_id, call.text) for call in lately}
        # A task that is put off for longer keeps its first day.
        for call in [*self.session.exec(calls.where(TaskCall.day < since, TaskCall.text.in_(texts))), *lately]:
            if (call.worker_id, call.text) in recent:
                told.setdefault((call.worker_id, call.text), []).append(call)
        same = and_(PlanLine.worker_id == TaskCall.worker_id, PlanLine.day == TaskCall.day, PlanLine.text == TaskCall.text)
        later = aliased(TaskCall)
        again = exists().where(later.worker_id == TaskCall.worker_id, later.text == TaskCall.text, later.day >= since, later.day <= self.day, later.state.in_(NOT_FINISHED))
        older = select(TaskCall.id).join(PlanLine, same).where(TaskCall.day < since, TaskCall.state.in_(NOT_FINISHED), PlanLine.done_at.is_(None), ~again)
        self.has_older = self.session.exec(older.limit(1)).first() is not None
        self.planned = {}
        first = min((calls[0].day for calls in told.values()), default=self.day)
        for task in self.session.exec(select(PlanLine).where(PlanLine.text.in_(texts), PlanLine.day >= first).order_by(PlanLine.day)):
            self.planned.setdefault((task.worker_id, task.text), []).append(task)
        here, found = {worker.id for worker in self.here() if worker.left_on is None}, {}
        for key, calls in told.items():
            tasks = self.planned.get(key, []) if key[0] in here else []
            # The same work can be done one day and begin again on a later one.
            done = max((task.day for task in tasks if task.done_at), default=date.min)
            calls = [call for call in calls if call.day > done]
            if calls and any(task.day > done for task in tasks):
                found[key] = calls
        return found

    def unfinished(self) -> list[tuple[date, Callable[[], Line]]]:
        """What was told about the task today stands with the other answers of today, and not here again."""
        today = {(task.worker_id, task.text) for task in self.tasks.values()}
        today = {key for key, call in self.calls.items() if call.state and key in today}
        return [(calls[0].day, partial(self.put_off_task, self.workers[key[0]], self.planned[key], calls)) for key, calls in self.put_off.items() if key not in today]

    def put_off_task(self, worker: Worker, tasks: list[PlanLine], calls: list[TaskCall]) -> Line:
        task = next((task for task in tasks if task.day == self.day), tasks[-1])
        sources = tuple(self.from_task(worker, task, call) for call in reversed(calls))
        text = f"{self.say('unfinished', name=worker.name, task=self.task_of(worker, task))} {self.waits('open_since', calls[0].day)}"
        if task.day == self.day and self.can_ask(worker, task):
            return Line(WAITING, text, sources, "/work-round", "Ask again", is_step=True)
        return Line(WAITING, text, sources, f"/plan?day={task.day}", "Open in the plan", is_step=True)

    def to_check(self) -> list[tuple[date, Line]]:
        waiting = self.session.exec(select(Review).where(Review.status == "waiting").order_by(Review.created_at)).all()
        held = [one for one in waiting if self.is_today or self.happened(one.created_at)]
        if not held:
            return []
        first = rules.site_day(held[0].created_at)
        text = f"{self.say('check_one' if len(held) == 1 else 'check', n=len(held))} {self.waits('waits' if len(held) == 1 else 'oldest', first)}"
        return [(first, Line(WAITING, text, tuple(map(self.from_review, held)), "/review", "Check it", is_step=True, counts=len(held)))]

    def from_review(self, held: Review) -> Source:
        worker, (said, english) = self.workers.get(held.worker_id), review.told(held)
        words = self.reader.read(said, english, worker.language if worker else "") if said or english else None
        who = worker.label if worker else callers.UNKNOWN
        return Source(f"review {held.id}", who, words, review.describe(held), held.created_at, *self.how(held.source, held.draft_id, held.created_at))

    def attendance(self) -> list[Line]:
        """One line, counted as in the morning summary."""
        came = self.session.exec(select(Attendance).where(Attendance.day == self.day)).all()
        if not came:
            return []
        total = len({worker.id for worker in self.workers.values() if callers.is_approved(worker)} | {row.worker_id for row in came})
        text = self.say("came_today" if self.is_today else "came", n=len(came), total=total)
        source = Source(f"attendance {came[0].id}", "The attendance of this day", note="Counted from the records. Nobody said this.")
        return [Line(CAME, text, (source,), f"/attendance?day={self.day}", "Attendance")]


# How each answer of the work round is told, in this order.
ANSWERED = {
    task_call.DONE: FINISHED, task_call.HALF: GOING_ON, task_call.TO_CHECK: GOING_ON, task_call.NOT_STARTED: GOING_ON, task_call.STUCK: HELD_UP,
}
WITH_THE_REASON = (task_call.HALF, task_call.STUCK)
NO_CEMENT = "Only half is done, the cement ran out."


def how_called(call: TaskCall | None) -> str:
    """For somebody who has said nothing about their task."""
    if call is None or len(call.tries) < 2:
        return "Nothing was said about it yet."
    results = [one["result"] for one in call.tries]
    if all(result in UNREACHED for result in results):
        return f"Called {len(results)} times, without an answer."
    return "The calls did not go through." if set(results) == {"failed"} else f"Called {len(results)} times. Nothing was said about the work."


def read(
    session: Session, reader: Reader, day: date, now: datetime, demo: bool = False, manager: bool = True, can_ask: CanAsk = lambda *_: False,
) -> News:
    """The whole news of a day. The page and the sound both come from this one list."""
    desk = Desk(session, reader, day, now, demo, manager, can_ask)
    found = [*desk.dangers(), *desk.still_waiting(), *desk.work(), *desk.low_stock(), *desk.issues(), *desk.attendance()]
    names = Counter()
    for at, line in enumerate(found):
        name = f"{line.part} {line.sources[0].record}"
        names[name] += 1
        found[at] = replace(line, name=f"{name} {names[name]}")
    parts = []
    for key, title in PARTS.items():
        # What the visitor has told in the demo is the first of its part.
        if lines := sorted((line for line in found if line.part == key), key=lambda line: (key == DANGER and not line.is_urgent, not line.played, not line.is_theirs, not line.is_urgent)):
            part = Part(key, title, lines, desk.unseen[key], None)
            if key != DANGER and len(lines) + part.unseen > FEW:
                part = part._replace(summary=Line(key, desk.say(f"count_{key}", n=part.counts), name=f"{key} number"))
            parts.append(part)
    weekday = DATES[f"{day:%A}"] if reader.language == HINDI else f"{day:%A}"
    opening = Line(OPENING, desk.say("opening", site=this_site(session).name, day=f"{weekday}, {desk.date(day)}"), name=OPENING)
    unheard = Line(MORE, desk.texts["unheard"], name="unheard")
    return News(opening, parts, [opening, *to_be_heard(desk, parts, MOST_WORDS - words_in(opening))], unheard, desk.has_older)


def to_be_heard(desk: Desk, parts: list[Part], room: int) -> list[Line]:
    """What fits into a minute. Dangers, urgent things and what waits longest for the reader come before all, then something
    from every part before a second line of one. What is left out is counted, and dangers and urgent things on their own."""
    urgent = {part.key: [line for line in part.lines if line.is_urgent] for part in parts}
    # Room for the last sentence, and for one about urgent things that are left out.
    most, room = MOST_LINES - 2, room - LAST_WORDS
    for key, lines in urgent.items():
        if len(lines) > MOST_URGENT or (lines and key != DANGER):
            most, room = most - 1, room - LAST_WORDS
    ranked = []
    for part in parts:
        yours = next((line for line in part.lines if line.is_yours), None)
        first = {line.name for line in urgent[part.key][:MOST_URGENT]}
        if part.summary:
            ranked.append((1, part.summary))
        for turn, line in enumerate(part.lines, 1):
            if line.is_urgent:
                rank = 0 if line.name in first else None
            else:
                rank = 0 if line.played or line is yours else turn + 1 + (yours is not None)
            if rank is not None:
                ranked.append((rank, line))
    chosen = set()
    for _, line in sorted(ranked, key=lambda pair: pair[0]):
        if len(chosen) < most and words_in(line) <= room:
            chosen.add(line.name)
            room -= words_in(line)
    heard, more = [], 0
    for part in parts:
        lines = [line for line in filter(None, [part.summary, *part.lines]) if line.name in chosen]
        heard += lines
        if left := len(urgent[part.key]) - sum(line.is_urgent for line in lines):
            kind = "danger" if part.key == DANGER else "urgent"
            heard.append(Line(MORE, desk.say(f"more_{kind}" if left == 1 else f"more_{kind}s", n=left), name=f"more {part.key}"))
        more += len(part.lines) + part.unseen - len(urgent[part.key]) - sum(line is not part.summary and not line.is_urgent for line in lines)
    if not parts:
        heard.append(Line(MORE, desk.say("nothing"), name="more"))
    elif more:
        heard.append(Line(MORE, desk.say("more_one" if more == 1 else "more", n=more), name="more"))
    return heard


def why_silent(request: Request, news: News, language: str) -> str:
    """Why nothing can be read aloud, or nothing. What was spoken before costs nothing more."""
    state = request.app.state
    if not state.sarvam.ready:
        return "It cannot be read aloud here right now. Everything stands on this page."
    if not (state.visitor and state.visitor.used_up) or all(state.news_sound.get((line.text, language)) for line in news.spoken):
        return ""
    return "The free tries are used up, so it is not read aloud right now. Everything stands on this page."


def news_page(request: Request, session: Session, outbound: Phones, now: datetime, day: date) -> dict:
    """The news of a day with everything that a page needs to show it and to read it aloud."""
    reader, demo = request.state.reader, request.app.state.demo

    def can_ask(worker: Worker, task: PlanLine) -> bool:
        """Only if the button for a call stands beside this task on the work round."""
        reason = work_round.reason_against(request, session, worker, outbound)
        return work_round.can_be_called(request, task, task_call.call_about(session, task), reason, outbound, now)

    news = read(session, reader, day, now, demo, request.state.is_manager, can_ask)
    # Their answer about the work, before anything else they have told or asked for.
    first_played = min((line for line in news.lines if line.played), key=lambda line: (not line.is_answer, line.part == WAITING), default=None)
    return {
        "news": news, "heard": {line.name for line in news.spoken}, "day": day, "language": reader.language, "silent": why_silent(request, news, reader.language),
        "first_played": first_played,
        # What the worker needs waits for the manager, and the visitor can answer that now.
        "your_request": next((line for line in news.lines if line.is_yours and line != first_played and (line.played or line.is_theirs)), None),
    }


@router.get("")
def khabar_page(request: Request, session: Db, outbound: Phones, now: Now, day: Day):
    today = now.date()
    page = news_page(request, session, outbound, now, day) | {
        "most_shown": MOST_SHOWN, "is_today": day == today, "days": [today - timedelta(days=ago) for ago in range(CHIPS)], "demo": request.app.state.demo,
    }
    return templates.TemplateResponse(request, "khabar.html", page)


@router.get("/{day}/{language}/{key}.mp3")
def listen(request: Request, session: Db, sarvam: Voice, now: Now, day: date, language: str, key: str):
    """The sound of one line. Only what stands in the news of this day is ever spoken, and the same words only once. A line
    that a newer one has pushed out of the minute can still be heard, because the page was read before."""
    if language not in TEXTS or day > now.date():
        raise HTTPException(404, "No such news")
    news = read(session, Reader(session, language, ready=False), day, now, request.app.state.demo, request.state.is_manager)
    text = next((line.text for line in [*news.spoken, *news.lines, news.unheard] if line.key == key), None)
    if text is None:
        raise HTTPException(404, "The news has changed")
    kept = request.app.state.news_sound
    if (clips := kept.get((text, language))) is None:
        clips = sarvam.speak(text, language, codec="mp3")
        kept.keep((text, language), clips)
    return Response(b"".join(map(b64decode, clips)), media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=3600"})
