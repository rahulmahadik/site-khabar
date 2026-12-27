"""The Khabar: the news of the site for one day, and about a minute of it read aloud.

Plain code puts every line together from the records, and each line keeps the records it comes from. No model writes or
changes a line. What people told is given in their own words, or in the translation that the other pages show as well.
"""

import re
import tomllib
from base64 import b64decode
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlmodel import Session, select

from app import alarms, callers, morning, review, rules, task_call, work_round
from app.attendance import Day, on_leave
from app.auth import not_for_guests, signed_in
from app.deps import Db, Now, Phones, Voice
from app.hindi import DATES
from app.languages import HINDI
from app.models import Alert, Attendance, Call, DailyReport, PlanLine, Report, Review, TaskCall, Worker
from app.plan import lines_for
from app.reading import Reader, Words, html
from app.round_words import hindi_of, known
from app.sites import this_site
from app.stock import levels
from app.templating import templates
from app.topics import ISSUES, NEED_ANSWER

router = APIRouter(prefix="/khabar", dependencies=[Depends(signed_in), Depends(not_for_guests)])

TEXTS = tomllib.loads((Path(__file__).resolve().parent / "words" / "khabar.toml").read_text("utf-8"))
DANGER, FINISHED, GOING_ON, HELD_UP, NEEDS, SILENT, WAITING, CAME = "danger", "done", "half", "stuck", "needs", "silent", "waiting", "came"
# In the order of the news.
PARTS = {
    DANGER: "Dangers", FINISHED: "Done", GOING_ON: "Not finished", HELD_UP: "Stuck, and why", NEEDS: "Help and material",
    SILENT: "No answer", WAITING: "Still waiting", CAME: "Who came",
}
OPENING, MORE = "opening", "more"
# About a minute when it is read aloud.
MOST_LINES, MOST_WORDS, WORDS_A_SECOND = 12, 130, 2.3
# Kept free for the last sentence, which says how many lines more there are.
LAST_WORDS = 8
# Whoever told more than this is read on the page, so that no danger is too long to be heard.
LONGEST = 40
MOST_NAMES, MOST_DANGERS = 3, 3
CHIPS = 7
NOT_CLOSED = ("open", "in_progress")
NOT_FINISHED = (task_call.HALF, task_call.NOT_STARTED, task_call.STUCK)
# Everyone who told of the same thing is one issue. A danger has its own part.
ONE_ISSUE = (Report.topic.in_(ISSUES), Report.danger.is_(False), Report.same_as.is_(None))


CanAsk = Callable[[Worker, PlanLine], bool]


class Source(NamedTuple):
    """One record that a line comes from."""

    record: str
    who: str = ""
    # None if nobody said anything. Then the note says where the line comes from.
    words: Words | None = None
    note: str = ""
    at: datetime | None = None
    how: str = ""
    # In the demo: told by the visitor, and not a sample.
    own: bool = False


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

    @property
    def key(self) -> str:
        """Names the words, so the sound of a line that has changed is never played for the new one."""
        return sha256(self.text.encode()).hexdigest()[:16]

    @property
    def awaited(self) -> bool:
        return any(source.words is not None and source.words.awaited for source in self.sources)


@dataclass(frozen=True)
class News:
    opening: Line
    lines: list[Line]
    # What is read aloud, in the order of the page.
    spoken: list[Line]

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
        return Source(
            f"report {report.id}", callers.names_of(teller, worker), words, "" if words else "Nothing was said beside it.", report.created_at, *self.how(report.source, report.draft_id, report.created_at),
        )

    def name(self, report: Report) -> str:
        """Who told it. A name is never translated."""
        name = callers.given_by(report, self.workers.get(report.reported_by) or self.workers.get(report.worker_id)).name
        return self.written(name) if name == callers.UNKNOWN else name

    def reports(self, *rule) -> list[Report]:
        return self.session.exec(select(Report).where(Report.status != "cancelled", *rule).order_by(Report.id)).all()

    def with_repeats(self, report: Report) -> tuple[Source, ...]:
        """Everyone who told of the same thing."""
        return tuple(map(self.from_report, [report, *self.reports(Report.same_as == report.id)]))

    def played(self, sources: Iterable[Source], worker: Worker | None) -> str:
        return worker.name if worker and any(source.own for source in sources) else ""

    # Dangers

    def dangers(self) -> list[Line]:
        """What is open comes first, whenever it was told."""
        lines, shown = [], set()
        for group in [*alarms.open_dangers(self.session), *callers.to_confirm(self.session)]:
            shown |= {report.id for report in alarms.reports_of(self.session, group)}
            if self.is_today or any(self.happened(alert.created_at) for alert in group):
                lines.append(self.danger(group, "" if group[0].state == alarms.LIVE else "danger_unsure"))
        is_first = (Report.danger, Report.same_as.is_(None))
        for report in self.reports(*is_first, Report.status.in_(NOT_CLOSED)):
            if report.id not in shown and (self.is_today or self.happened(report.created_at)):
                sources = self.with_repeats(report)
                lines.append(self.danger_line(sources, report.created_at, "", "/issues", "Issues"))
        if self.is_today:
            lines += [self.danger([alert], "danger_back") for alert in alarms.taken_back(self.session, self.now)]
        for report in self.reports(*is_first, Report.status == "closed"):
            if self.happened(report.created_at):
                lines.append(self.danger_line(self.with_repeats(report), report.created_at, "danger_settled", "/issues?show=closed", "Issues"))
        return lines

    def danger(self, group: list[Alert], key: str) -> Line:
        to_check = group[0].state == alarms.TO_CONFIRM
        first = min(alert.created_at for alert in group)
        return self.danger_line(tuple(map(self.from_alert, group)), first, key, *(("/review", "To check") if to_check else ("/issues", "Issues")))

    def danger_line(self, sources: tuple[Source, ...], since: datetime, key: str, href: str, place: str) -> Line:
        is_new = self.happened(since)
        text = self.told(key or ("danger" if is_new else "danger_since"), sources[0].words or self.reader.read(""), day=self.date(rules.site_day(since)))
        own = next((source for source in sources if source.own), None)
        return Line(DANGER, text, sources, href, place, own.who.split(",")[0] if own else "")

    def from_alert(self, alert: Alert) -> Source:
        worker = self.workers.get(alert.worker_id) or self.workers.get(alert.claimed_by)
        about, call = self.workers.get(alert.about_id), self.session.get(Call, alert.call_id) if alert.call_id else None
        who = callers.names_of(worker, about or worker) if worker else callers.UNKNOWN
        source = call.source if call else "phone" if alert.phone else "page"
        words = self.reader.read(alert.said, spoken=worker.language if worker else "")
        return Source(f"alert {alert.id}", who, words, "", alert.created_at, *self.how(source, alert.turn_id, alert.created_at))

    # The work

    def work(self) -> list[Line]:
        """The answers of the work round, and what was told about the work in other calls."""
        answers, silent, open_ones, ticked, told_in = [], [], [], [], set()
        tasks, calls, away = lines_for(self.session, self.day), task_call.calls_on(self.session, self.day), on_leave(self.session, self.day)
        for worker in self.session.exec(rules.working().order_by(Worker.name)).all():
            if (task := tasks.get(worker.id)) is None:
                continue
            call = calls.get((worker.id, task.text))
            state, source = work_round.state_of(task, call), self.from_task(worker, task, call)
            if state in ANSWERED:
                told_in.add(task.done_in_call)
                answers.append((list(ANSWERED).index(state), self.answer(worker, task, state, source)))
            elif state == work_round.TICKED:
                ticked.append((worker, task, source))
            elif state == work_round.NO_ANSWER:
                silent.append((worker, source))
            elif worker.id not in away:
                open_ones.append((worker, source))
        lines = [line for _, line in sorted(answers, key=lambda pair: pair[0])]
        lines += self.ticks(ticked) + self.from_daily_reports() + self.progress(told_in - {None})
        for key, group in (("no_answer", silent), ("not_asked" if self.is_today else "not_asked_then", open_ones)):
            if group:
                workers, sources = zip(*group, strict=True)
                lines.append(Line(SILENT, self.say(key, names=self.names(list(workers))), sources, *self.round_page))
        return lines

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
        note = "The supervisor ticked it. The worker said nothing about it." if task.done_at else f"Called {len(call.tries)} times, without an answer." if call and len(call.tries) > 1 else "Nothing was said about it yet."
        return Source(f"planline {task.id}", worker.label, words, "" if words else note, when or (call and call.sent_at), how if words else "", own)

    def answer(self, worker: Worker, task: PlanLine, state: str, source: Source) -> Line:
        part, text = ANSWERED[state], self.say(state, name=worker.name, task=self.task_of(worker, task))
        if state in WITH_THE_REASON and source.words and (words := self.understood(source.words)):
            text = f"{text} {self.say('in_words', words=words)}"
        return Line(part, text, (source,), *self.round_page, self.played([source], worker))

    def ticks(self, ticked: list[tuple[Worker, PlanLine, Source]]) -> list[Line]:
        if not ticked:
            return []
        (worker, task, first), rest = ticked[0], [source for *_, source in ticked[1:]]
        lines = [Line(FINISHED, self.say("ticked", name=worker.name, task=self.task_of(worker, task)), (first,), *self.round_page)]
        if rest:
            lines.append(Line(FINISHED, self.say("ticked_many", n=len(rest)), tuple(rest), *self.round_page))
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
            told += [("report", FINISHED, text) for text in morning.without_repeats(morning.work_lines(record))]
            for key, part, text in told:
                if text.strip():
                    lines.append(Line(part, self.told(key, self.reader.line(text)), (source,), f"/reports?day={self.day}", "Daily reports"))
        return lines

    def progress(self, told_in: set[str]) -> list[Line]:
        """Work that was told as finished in a call of their own. What the work round has already is left out."""
        lines = []
        for report in self.reports(Report.topic == "work_update", Report.status == "noted"):
            if self.happened(report.created_at) and report.call_id not in told_in:
                sources = (self.from_report(report),)
                lines.append(self.says("says", FINISHED, report, sources, "/calls", "Call log"))
        return lines

    def says(self, key: str, part: str, report: Report, sources: tuple[Source, ...], href: str, place: str) -> Line:
        text = self.told(key, sources[0].words or self.reader.read(""), name=self.name(report))
        return Line(part, text, sources, href, place, self.played(sources, self.workers.get(report.worker_id)))

    # What people need

    def issues(self) -> list[Line]:
        lines, started = [], []
        for report in self.reports(*ONE_ISSUE, Report.status.in_((*NOT_CLOSED, "closed"))):
            if self.happened(report.created_at):
                key, part = "says_settled" if report.status == "closed" else "says", HELD_UP if report.topic == "work_update" else NEEDS
                href = "/issues?show=closed" if report.status == "closed" else "/issues"
                lines.append(self.says(key, part, report, self.with_repeats(report), href, "Issues"))
            elif self.is_today and report.status == "in_progress":
                started.append(self.from_report(report))
        if started:
            text = self.say("started_one") if len(started) == 1 else self.say("started", n=len(started))
            lines.append(Line(NEEDS, text, tuple(started), "/issues?show=in_progress", "Issues"))
        return lines

    def low_stock(self) -> list[Line]:
        """Only today, because the list shows what is there now."""
        low = [level for level in levels(self.session) if level["low"]] if self.is_today else []
        if not low:
            return []
        what, sources = [], []
        for level in low:
            item, left = level["item"], f"{level['left'] / 1000:,.10g} {level['item'].unit}"
            what.append(f"{self.written(item.name)}, {self.reader.line(left).first if level['left'] > 0 else self.texts['none_left']}")
            sources.append(Source(f"stockitem {item.id}", f"{item.name}, {left}", note="Counted from the records. Nobody said this."))
        return [Line(NEEDS, self.say("low", what="; ".join(what)), tuple(sources), "/stock", "Stock")]

    # What was put off

    def since(self, first: date) -> str:
        """How long something waits, counted from a date that is saved."""
        days = (rules.site_day(self.now) - first).days
        return self.texts["since_today"] if days < 1 else self.texts["since_yesterday"] if days == 1 else self.say("since_days", n=days)

    def still_waiting(self) -> list[Line]:
        """What waits longest comes first, whoever it is about."""
        found = [*self.requests(), *self.put_off_issues(), *self.unfinished(), *self.to_check()]
        return [line for _, line in sorted(found, key=lambda pair: pair[0])]

    def requests(self) -> list[tuple[date, Line]]:
        """Requests that nobody has answered yet."""
        found = []
        for report in self.reports(Report.topic.in_(NEED_ANSWER), Report.status == "open"):
            if self.is_today or self.happened(report.created_at):
                first, sources = rules.site_day(report.created_at), (self.from_report(report),)
                text = f"{self.asked(report)} {self.say('waits_yes' if self.manager else 'waits_managers_yes', since=self.since(first))}"
                played = self.played(sources, self.workers.get(report.worker_id))
                place, step = ("Answer the request", True) if self.manager else ("Requests", False)
                found.append((first, Line(WAITING, text, sources, "/requests", place, played, step, self.manager)))
        return found

    def asked(self, report: Report) -> str:
        if report.topic != "material":
            return self.say(f"asks_{report.topic}", name=self.name(report))
        what = self.written(rules.with_quantity(report.item, report.quantity))
        if what[1:2].islower():
            what = what[0].lower() + what[1:]
        by = {"day": self.date(report.needed_on)} if report.needed_on else {}
        return self.say("material_by" if by else "material", name=self.name(report), what=what, **by)

    def put_off_issues(self) -> list[tuple[date, Line]]:
        """Issues of earlier days that nobody has started on."""
        found = []
        for report in self.reports(*ONE_ISSUE, Report.status == "open") if self.is_today else []:
            if not self.happened(report.created_at):
                first, is_mine = rules.site_day(report.created_at), (report.routed_to == "manager") == self.manager
                line = self.says("says", WAITING, report, self.with_repeats(report), "/issues", "Mark it done")
                whom = "waits_you" if is_mine else f"waits_{report.routed_to}"
                found.append((first, replace(line, text=f"{line.text} {self.say(whom, since=self.since(first))}", is_step=True, is_yours=is_mine)))
        return found

    def unfinished(self) -> list[tuple[date, Line]]:
        """Tasks that the worker called not finished on an earlier day, and that are still on the plan and not done."""
        told: dict[tuple[int, str], list[TaskCall]] = {}
        earlier = select(TaskCall).where(TaskCall.day < self.day, TaskCall.state.in_(NOT_FINISHED)).order_by(TaskCall.day)
        for call in self.session.exec(earlier) if self.is_today else []:
            told.setdefault((call.worker_id, call.text), []).append(call)
        here, found = {worker.id: worker for worker in self.session.exec(rules.working())}, []
        for (who, text), calls in told.items():
            same = select(PlanLine).where(PlanLine.worker_id == who, PlanLine.text == text, PlanLine.day >= calls[0].day).order_by(PlanLine.day)
            tasks = self.session.exec(same).all() if who in here else []
            # The same work can be done one day and begin again on a later one.
            done = max((task.day for task in tasks if task.done_at), default=date.min)
            calls, tasks = [call for call in calls if call.day > done], [task for task in tasks if task.day > done]
            if calls and tasks:
                found.append((calls[0].day, self.put_off_task(here[who], tasks, calls)))
        return found

    def put_off_task(self, worker: Worker, tasks: list[PlanLine], calls: list[TaskCall]) -> Line:
        task = next((task for task in tasks if task.day == self.day), tasks[-1])
        sources = tuple(self.from_task(worker, task, call) for call in reversed(calls))
        text = f"{self.say('unfinished', name=worker.name, task=self.task_of(worker, task))} {self.say('open_since', since=self.since(calls[0].day))}"
        if self.can_ask(worker, task):
            return Line(WAITING, text, sources, "/work-round", "Ask again", is_step=True)
        return Line(WAITING, text, sources, f"/plan?day={task.day}", "Mark it done", is_step=True)

    def to_check(self) -> list[tuple[date, Line]]:
        waiting = self.session.exec(select(Review).where(Review.status == "waiting").order_by(Review.created_at)).all()
        held = [one for one in waiting if self.is_today or self.happened(one.created_at)]
        if not held:
            return []
        first = rules.site_day(held[0].created_at)
        text = self.say("check_one" if len(held) == 1 else "check", n=len(held), since=self.since(first))
        return [(first, Line(WAITING, text, tuple(map(self.from_review, held)), "/review", "Check it", is_step=True))]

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


def read(
    session: Session, reader: Reader, day: date, now: datetime, demo: bool = False, manager: bool = True, can_ask: CanAsk = lambda *_: False,
) -> News:
    """The whole news of a day. The page and the sound both come from this one list."""
    desk = Desk(session, reader, day, now, demo, manager, can_ask)
    found = [*desk.dangers(), *desk.work(), *desk.low_stock(), *desk.issues(), *desk.still_waiting(), *desk.attendance()]
    order = list(PARTS)
    # What the visitor has told in the demo is the first of its part.
    lines = sorted(found, key=lambda line: (order.index(line.part), not line.played))
    weekday = DATES[f"{day:%A}"] if reader.language == HINDI else f"{day:%A}"
    opening = Line(OPENING, desk.say("opening", site=this_site(session).name, day=f"{weekday}, {desk.date(day)}"))
    spoken = to_be_heard(lines, MOST_WORDS - words_in(opening))
    left = len(lines) - len(spoken)
    ending = [] if lines and not left else [Line(MORE, desk.say("nothing") if not lines else desk.say("more_one") if left == 1 else desk.say("more", n=left))]
    return News(opening, lines, [opening, *spoken, *ending])


def to_be_heard(lines: list[Line], room: int) -> list[Line]:
    """What fits into a minute: something from every part before a second line of one, and before all the dangers and what waits longest for the reader."""
    # Room for the first and the last sentence of the news.
    most, room, turn = MOST_LINES - 2, room - LAST_WORDS, {}
    ranked = []
    for line in lines:
        kind = line.part, line.is_yours
        turn[kind] = turn.get(kind, 0) + 1
        is_first = turn[kind] <= MOST_DANGERS if line.part == DANGER else line.is_yours and turn[kind] == 1
        ranked.append((0 if is_first or line.played else turn[kind], line))
    chosen = []
    for _, line in sorted(ranked, key=lambda pair: pair[0]):
        if len(chosen) < most and words_in(line) <= room:
            chosen.append(line)
            room -= words_in(line)
    return [line for line in lines if any(line is one for one in chosen)]


def why_silent(request: Request, news: News, language: str) -> str:
    """Why nothing can be read aloud, or nothing. What was spoken before costs nothing more."""
    state = request.app.state
    if not state.sarvam.ready:
        return "It cannot be read aloud here right now. Everything stands on this page."
    if not (state.visitor and state.visitor.used_up) or all(state.news_sound.get((line.text, language)) for line in news.spoken):
        return ""
    return "The free tries are used up, so it is not read aloud right now. Everything stands on this page."


@router.get("")
def khabar_page(request: Request, session: Db, outbound: Phones, now: Now, day: Day):
    reader, today, demo = request.state.reader, now.date(), request.app.state.demo

    def can_ask(worker: Worker, task: PlanLine) -> bool:
        """Only if the button for a call stands beside this task on the work round."""
        reason = work_round.reason_against(request, session, worker, outbound)
        return work_round.can_be_called(request, task, task_call.call_about(session, task), reason, outbound, now)

    news = read(session, reader, day, now, demo, request.state.is_manager, can_ask)
    page = {
        "news": news, "parts": [(title, lines) for part, title in PARTS.items() if (lines := [line for line in news.lines if line.part == part])],
        "day": day, "is_today": day == today, "days": [today - timedelta(days=ago) for ago in range(CHIPS)], "demo": demo, "language": reader.language,
        "silent": why_silent(request, news, reader.language), "first_played": next((line for line in news.lines if line.played), None),
    }
    return templates.TemplateResponse(request, "khabar.html", page)


@router.get("/{day}/{language}/{key}.mp3")
def listen(request: Request, session: Db, sarvam: Voice, now: Now, day: date, language: str, key: str):
    """The sound of one line. Only what stands in the news of this day is ever spoken, and the same words only once."""
    if language not in TEXTS or day > now.date():
        raise HTTPException(404, "No such news")
    news = read(session, Reader(session, language, ready=False), day, now, request.app.state.demo, request.state.is_manager)
    text = next((line.text for line in news.spoken if line.key == key), None)
    if text is None:
        raise HTTPException(404, "The news has changed")
    kept = request.app.state.news_sound
    if (clips := kept.get((text, language))) is None:
        clips = sarvam.speak(text, language, codec="mp3")
        kept.keep((text, language), clips)
    return Response(b"".join(map(b64decode, clips)), media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=3600"})
