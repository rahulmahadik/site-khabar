"""Six sample weeks for the demo, ending today. The same day always gets the same records, and nothing is asked of a model.

The last week comes from sample_week.py. The calls of the last days are played through the real agent.
"""

import re
import tomllib
from datetime import date, datetime, time, timedelta
from pathlib import Path
from random import Random

from sqlmodel import Session, delete, func, select, update

from app import alarms, alerting, morning, round_words, rules, sample_week, sites, trends
from app.config import SITE_TIMEZONE
from app.conversation import start_call, take_turn
from app.languages import HINDI
from app.models import (
    Ad,
    Alert,
    Attendance,
    Blocked,
    BuyerReview,
    CallEnd,
    Campaign,
    Challan,
    Change,
    DailyReport,
    DayTimes,
    Emergency,
    EmergencyCall,
    Enquiry,
    GearIssue,
    MorningSummary,
    Notice,
    NoticeHeard,
    Partner,
    Payment,
    PlanLine,
    Report,
    Review,
    Ride,
    SalesProject,
    Site,
    StockItem,
    StockUpdate,
    Supplier,
    TaskCall,
    Translation,
    Turn,
    Visit,
    Worker,
)
from app.sample_week import IN_HINDI, MANAGER, SUPERVISOR, TIMES
from app.samples import ANNOUNCEMENT, CHALLAN, SAYINGS, WithSamples
from app.sarvam import SarvamUnavailable
from app.stock import tidy
from app.suppliers import MADE_UP
from app.topics import LABELS, NEED_ANSWER

WORDS = tomllib.loads((Path(__file__).resolve().parent / "words/sample_site.toml").read_text("utf-8"))
IN_HINDI_TOO = IN_HINDI | WORDS["hindi"]
DAYS = 42
WHO = {"manager": f"{MANAGER}, manager", "supervisor": f"{SUPERVISOR}, supervisor"}

RAMESH, IMRAN, GANESH, MURUGAN, VENKAT, SHIVANNA, GURPREET, DINESH = 1, 3, 8, 9, 10, 11, 12, 14
# Days ago: who joined later, who was away for a while, who left, and when a wage went up.
JOINED, AWAY, LEFT, RISE = {MURUGAN: 30}, {VENKAT: range(27, 34)}, {DINESH: 12}, 18
OLD_WAGE = 85_000
# Known from the pages of the last week, so the day has to fit: worker, days ago, how they worked.
FIXED = {(1, 2): "f", (3, 2): "f", (1, 1): "o", (2, 1): "f", (3, 1): "h", (4, 1): "f", (6, 1): "f", (7, 1): "f", (SHIVANNA, 1): "-", (3, 6): "f", (3, 5): "f", (6, 10): "f"}
# Who has told about today already, and who does so in the evening. Ramesh and Bikash are left for the visitor to try.
TOLD_TODAY, IN_THE_EVENING = {2: "f", IMRAN: "f", MURUGAN: "f", 13: "f"}, {6: "o", GANESH: "f", VENKAT: "h"}
MARKS = sample_week.MARKS
SENTENCES = {"f": "full_day", "h": "half_day", "o": "attendance"}
# Two workers share one phone, so they are left out here.
PLAYED_DAYS, CANNOT_BE_PLAYED = 4, (5, 7)


class Nobody:
    """Stands where Sarvam is. The ready sentences never need it."""

    ready = False

    def __getattr__(self, name):
        def refuse(*_given, **_more):
            raise SarvamUnavailable(name)

        return refuse


class Weeks:
    def __init__(self, session: Session, now: datetime):
        self.session, self.now, self.today = session, now, now.date()
        self.workers: dict[int, Worker] = {}
        self.changes: list[tuple[datetime, str, str]] = []
        self.translations: dict[tuple[str, str], str] = {}
        self.site = session.exec(select(Site)).one()

    def day(self, ago: int) -> date:
        return self.today - timedelta(days=ago)

    def at(self, ago: int, hour: int, minute: int = 0) -> datetime:
        """What would still be to come today is put into the last part of the day so far, in the same order."""
        moment = datetime.combine(self.day(ago), time(hour, minute), SITE_TIMEZONE)
        if moment < self.now:
            return moment
        so_far = self.now - datetime.combine(self.today, time(), SITE_TIMEZONE)
        return self.now - so_far * (0.1 * (1 - (hour * 60 + minute) / 1440))

    def noted(self, ago: int, hour: int, what: str, who: str = "manager") -> None:
        self.changes.append((self.at(ago, hour), WHO[who], what))

    def add_workers(self) -> None:
        for number, given in enumerate(WORDS["worker"], 9):
            self.add_worker(given, number, 1000 + number, self.site.id)
        self.workers = {worker.id: worker for worker in self.session.exec(select(Worker))}
        for who, ago in LEFT.items():
            self.workers[who].left_on = self.day(ago)
            self.noted(ago, 18, f"{self.workers[who].label} left the site")
        for who, ago in JOINED.items():
            self.noted(ago, 9, f"Approved the new worker {self.workers[who].label}")
        for who, away in AWAY.items():
            self.noted(away[-1], 18, f"{self.workers[who].label} left the site")
            self.noted(away[0] - 1, 9, f"{self.workers[who].label} came back to the site")
        self.noted(RISE, 10, f"Edited worker {self.workers[GANESH].label}")

    def add_worker(self, given: dict, phone: int, number: int, site_id: int) -> Worker:
        worker = Worker(
            name=given["name"], number=number, phone=f"+91{phone:010d}", language=given["language"], home_state=given["home"], trade=given["trade"],
            site_id=site_id, verified=True, agreed_to_calls=True, daily_wage_paise=given["wage"] * 100, overtime_hour_paise=given["overtime"] * 100,
        )
        self.session.add(worker)
        self.session.flush()
        if "work" in given:
            self.session.add(PlanLine(worker_id=worker.id, day=self.today, text=given["work"], spoken=given["spoken"]))
        return worker

    def mark_of(self, who: int, ago: int) -> str:
        """How someone worked on a day: full, half, with overtime, or not at all. Sunday is quiet."""
        if (who, ago) in FIXED:
            return FIXED[who, ago]
        if ago > JOINED.get(who, DAYS) or ago in AWAY.get(who, ()) or ago < LEFT.get(who, 0) or self.on_leave(who, ago):
            return "-"
        if ago == 0:
            told = TOLD_TODAY | (IN_THE_EVENING if self.now.hour >= 17 else {})
            return told.get(who, "-")
        day = self.day(ago)
        chance = Random(f"{who} {day}").random()
        if day.weekday() == 6:
            return "f" if chance < 0.25 or (who == CANNOT_BE_PLAYED[0] and ago < PLAYED_DAYS) else "-"
        return "-" if chance < 0.06 else "h" if chance < 0.12 else "o" if chance < 0.26 else "f"

    def on_leave(self, who: int, ago: int) -> bool:
        return any(
            asked["topic"] == "leave" and asked["status"] == "approved" and asked["worker"] == who and asked["from"] >= ago >= asked["to"]
            for asked in WORDS["request"]
        )

    def add_attendance(self) -> None:
        """Every day but those that are told in a call later on."""
        before_the_rise = Worker(name="", phone="", daily_wage_paise=OLD_WAGE, overtime_hour_paise=self.workers[GANESH].overtime_hour_paise)
        for ago in range(DAYS - 1, -1, -1):
            for who, worker in self.workers.items():
                mark = self.mark_of(who, ago)
                if mark == "-" or self.is_played(who, ago):
                    continue
                half_days, overtime = MARKS[mark]
                paid_as = before_the_rise if who == GANESH and ago > RISE else worker
                self.session.add(
                    Attendance(
                        worker_id=who, day=self.day(ago), half_days=half_days, overtime_minutes=overtime, source="phone",
                        earned_paise=rules.day_pay(paid_as, half_days, overtime), updated_at=self.at(ago, 17, who * 3),
                    )
                )
                if ago > 1:
                    self.add_hours(who, ago, half_days, overtime)

    def is_played(self, who: int, ago: int) -> bool:
        return ago < PLAYED_DAYS and who not in CANNOT_BE_PLAYED and (who, ago) != (IMRAN, 1)

    def add_hours(self, who: int, ago: int, half_days: int, overtime: int) -> None:
        """Some workers also tell when they came and left, and how the vehicle was."""
        chance = Random(f"hours {who} {self.day(ago)}")
        day, known = self.day(ago), {(worker, days) for worker, days, *_ in TIMES}
        # On the days that are played later nobody else has times here, so these two always tell theirs.
        tells = chance.random() < 0.4 or (ago < PLAYED_DAYS and who in CANNOT_BE_PLAYED)
        if tells and (who, ago) not in known:
            came = 8 * 60 + chance.choice([-15, -10, -5, -5, 0, 0, 5, 20])
            left = 13 * 60 if half_days == 1 else 17 * 60 + overtime + chance.choice([-30, 0, 0, 5, 10])
            told = {"came_told_at": self.at(ago, 8, 30), "left_told_at": self.at(ago, 19)}
            self.session.add(DayTimes(worker_id=who, day=day, came=came, left=left, source="phone", updated_at=told["left_told_at"], **told))
        if chance.random() < 0.2:
            way = chance.choice(["to_site", "from_site"])
            status = "dropped" if way == "from_site" else chance.choice(["picked_up", "picked_up", "waiting", "late"])
            minutes = 18 * 60 if way == "from_site" else 7 * 60 + 20
            ride = Ride(draft_id=f"ride-{who}-{ago}", worker_id=who, day=day, way=way, status=status, source="phone", created_at=self.at(ago, minutes // 60, 40))
            ride.said_at = minutes if status in ("picked_up", "dropped") else None
            self.session.add(ride)

    def add_payments(self) -> None:
        """On each pay day everything earned until the end of the month before, less what was paid already."""
        self.session.flush()
        for ago in range(DAYS - 2, 0, -1):
            day = self.day(ago)
            for who, worker in self.workers.items():
                leaves = ago == LEFT.get(who)
                if not leaves and day.day != self.site.pay_day:
                    continue
                earned = self.sum(Attendance.earned_paise, Attendance.worker_id == who, Attendance.day < (day + timedelta(days=1) if leaves else day.replace(day=1)))
                left = earned - self.sum(Payment.amount_paise, Payment.worker_id == who, Payment.day <= day)
                if left > 0:
                    self.session.add(Payment(worker_id=who, day=day, amount_paise=left))
                    self.noted(ago, 18, f"Recorded {rules.money(left)} paid to {worker.label}")

    def sum(self, column, *rule) -> int:
        return self.session.exec(select(func.coalesce(func.sum(column), 0)).where(*rule)).one()

    def words_of(self, given: dict, language: str = HINDI) -> dict:
        """What was said and its English. A ready sentence is taken in the language of the worker."""
        saying = SAYINGS.get(given.get("sample"))
        said, english = (saying["words"][language], saying["english"]) if saying else (given["said"], given["english"])
        hindi = saying["words"][HINDI] if saying else given.get("hindi", said)
        self.translate(said, hindi, english)
        return {"said": said, "summary": said, "summary_en": english}

    def translate(self, said: str, hindi: str, english: str) -> None:
        for text in {said, english}:
            for language, words in ((HINDI, hindi), ("en-IN", english)):
                if words != text:
                    self.translations[text, language] = words

    def write_translations(self) -> None:
        for part in WORDS["hindi"]:
            self.translate(part, IN_HINDI_TOO[part], part)
        for given in WORDS["day"]:
            for _work, _place, quantity, unit in given["work"]:
                if quantity:
                    self.translate(f"{quantity} {unit}", in_hindi(f"{quantity} {unit}"), f"{quantity} {unit}")
        there = set(self.session.exec(select(Translation.said, Translation.language)))
        self.session.add_all(Translation(said=said, language=language, text=text) for (said, language), text in self.translations.items() if (said, language) not in there)

    def add_issues(self) -> None:
        for number, given in enumerate(WORDS["issue"]):
            who, ago = self.workers[given["worker"]], given["ago"]
            decided, danger = given.get("decided"), given.get("danger", False)
            report = Report(
                draft_id=f"issue-{number}", worker_id=who.id, topic=given["topic"], routed_to="manager" if danger else "supervisor", status=given["status"],
                danger=danger, item=given.get("item", ""), item_count=given.get("count", 0), source="phone", compared=True, created_at=self.at(ago, 11),
                **self.words_of(given, who.language),
            )
            if danger:
                alert = Alert(
                    turn_id=report.draft_id, worker_id=who.id, phone=who.phone, said=report.said, compared=True, decided_by=WHO["supervisor"],
                    created_at=self.at(ago, 11), live_at=self.at(ago, 11), moved_at=self.at(ago, 11), called_at=self.at(ago, 11, 1), handled_at=self.at(ago, 11, 20),
                )
                self.session.add(alert)
                self.session.flush()
                report.draft_id = alarms.report_id_of(alert)
            if decided:
                report.decided_at, report.decided_by = self.at(decided, 15), WHO["supervisor"]
                now = {"closed": "closed", "in_progress": "in progress"}.get(given["status"], "closed")
                about = f"Moved {LABELS[report.topic].lower()} issue from {who.label} to"
                self.noted(decided, 15, f"{about} {now}", "supervisor")
                if given.get("reopened"):
                    report.decided_at = self.at(1, 16)
                    self.noted(1, 16, f"{about} open", "supervisor")
            self.session.add(report)

    def add_dangers(self) -> None:
        """Dangers that did not stay an alarm. All of them are settled, so the first page stays calm."""
        for number, given in enumerate(WORDS["danger"]):
            who, ago = self.workers.get(given.get("worker")), given["ago"]
            words = self.words_of(given)
            state = given["state"]
            by_a_person = state != "taken_back"
            alert = Alert(
                turn_id=f"danger-{number}", worker_id=who.id if who else None, phone=who.phone if who else given["phone"], said=words["said"], state=state,
                reason=given.get("reason", ""), decided_by=WHO["supervisor"] if by_a_person else "", compared=True, created_at=self.at(ago, 14),
                live_at=self.at(ago, 14) if state == "false_alarm" else None, moved_at=self.at(ago, 14, 10), handled_at=self.at(ago, 14, 20),
            )
            self.session.add(alert)
            if state == "not_real":
                self.noted(ago, 14, f"Closed a danger as not real: {words['said']}. Reason: {alert.reason}", "supervisor")
            elif state != "taken_back":
                done = "Closed a danger as a false alarm" if state == "false_alarm" else "Marked a danger report as handled"
                self.noted(ago, 14, f"{done}: {words['said']}", "supervisor")

    def add_requests(self, late: bool) -> None:
        for number, given in enumerate(WORDS["request"]):
            if given.get("late", False) != late:
                continue
            who, decided = self.workers[given["worker"]], given.get("decided")
            report = Report(
                draft_id=f"request-{number}", worker_id=who.id, topic=given["topic"], routed_to="manager", status=given["status"], source="phone", compared=True,
                item=given.get("item", ""), quantity=given.get("quantity", ""), created_at=self.at(given["ago"], 13), spoken=given.get("spoken", ""), needed_on=self.day(-given["needed"]) if "needed" in given else None, **self.words_of(given),
            )
            if given["topic"] == "advance":
                report.amount_paise = given["rupees"] * 100
            if given["topic"] == "leave":
                report.leave_from, report.leave_to = self.day(given["from"]), self.day(given["to"])
            if decided is not None:
                report.decided_at, report.decided_by = self.at(decided, 17), WHO["manager"]
                self.noted(decided, 17, f"{given['status'].capitalize()} {who.label}: {rules.describe_request(report)}")
            if given.get("paid"):
                report.paid_at = self.at(decided, 18)
                self.session.add(Payment(worker_id=who.id, day=self.day(decided), amount_paise=report.amount_paise))
                self.noted(decided, 18, f"Paid {who.label}: {rules.describe_request(report)}")
            self.session.add(report)

    def add_suppliers(self) -> None:
        for given in WORDS["supplier"]:
            part = MADE_UP[given["name"]]
            self.session.add(Supplier(**given, language=part["language"], sells=part["sells"], agreed_to_calls=True, created_at=self.at(20, 12)))
        self.translations["Cement, 50 bags", "mr-IN"] = "सिमेंट, 50 पोती"

    def add_sales(self) -> None:
        """Everyone here is made up, and so are the project's facts."""
        given = WORDS["sales"]
        flats = {kind: rupees * 100 for kind, rupees in given["flats"].items()}
        self.session.add(SalesProject(name=self.site.name, place=given["place"], flats=flats, possession=given["possession"], rera=given["rera"]))
        brings = [Partner(**one, phone=f"+9100001001{number}0", created_at=self.at(21, 12)) for number, one in enumerate(given["partner"], start=1)]
        adverts = [
            Campaign(**{key: one[key] for key in ("name", "company", "place", "language", "code")}, starts=self.day(one["from"]), ends=self.day(one["until"]), cost_paise=one["cost"] * 100)
            for one in given["advert"]
        ]
        self.session.add_all([*brings, *adverts])
        self.session.flush()
        for number, (campaign, one) in enumerate(zip(adverts, given["advert"], strict=True)):
            approved_by = "" if number else WHO["manager"]
            self.session.add(Ad(campaign_id=campaign.id, language=one["language"], text=one["text"][one["language"]], english=one["text"]["english"], approved_by=approved_by))
        for number, one in enumerate(given["enquiry"]):
            for asked in one.get("question", []):
                self.translate(asked["said"], asked["hindi"], asked["english"])
            booked, came, by = one.get("booked", 0), one["status"] not in ("new", "closed"), brings[one["partner"]] if "partner" in one else None
            enquiry = Enquiry(
                name=one["name"], phone=f"+91000010020{number}", language=one["language"], bedrooms=one["bedrooms"], budget_paise=one["budget"] * 100,
                area=one["area"], wants_on=self.day(-one["visit_in"]), wants_at=one["at"] * 60, source=one["source"], status=one["status"],
                questions=[asked["said"] for asked in one.get("question", [])], created_at=self.at(one["ago"], one["hour"], 20),
                visit_on=self.day(-one["visit_in"]) if came else None, visit_at=one["at"] * 60 if came else None, came=one["status"] in ("visited", "booked"),
                partner_id=by.id if by else None, campaign_id=adverts[one["advert"]].id if "advert" in one else None, price_paise=booked * 100 or None, commission_paise=booked * by.commission // 100 if booked else None,
            )
            self.session.add(enquiry)
            if one.get("review"):
                self.session.flush()
                self.add_buyer_review(enquiry, one["review"], -one["visit_in"], one["at"])

    def add_buyer_review(self, enquiry: Enquiry, told: dict, ago: int, hour: int) -> None:
        self.translate(told["said"], told["hindi"], told["english"])
        for part in (told["summary"], told["fix"]):
            if part["mr"]:
                self.translate(part["mr"], part["hindi"], part["english"])
        self.session.add(
            BuyerReview(
                enquiry_id=enquiry.id, name=enquiry.name.split()[0], language=enquiry.language, said=told["said"], summary=told["summary"]["mr"], fix=told["fix"]["mr"],
                feels=told["feels"], agreed=told["agreed"], approved_by=WHO["manager"] if told["approved"] else "", created_at=self.at(ago, hour, 50),
            )
        )

    def add_visits(self) -> None:
        for number, given in enumerate(WORDS["visit"]):
            words, ago = self.words_of(given), given["ago"]
            visit = Visit(
                draft_id=f"visitor-{number}", site_id=self.site.id, name=given["name"], name_en=given["name_en"], about=given["about"], rating=given.get("rating"),
                language=given["language"], phone=f"+91000010008{number}", status=given["status"], created_at=self.at(ago, 12), **words,
            )
            self.session.add(visit)
            self.session.flush()
            if visit.status == "open":
                continue
            visit.decided_by, visit.decided_at = WHO["supervisor"], self.at(ago, 16)
            if given.get("issue"):
                report = Report(
                    draft_id=f"visitor-issue-{number}", topic="work_update", routed_to="supervisor", status="closed", from_outside=visit.name_en, site_id=self.site.id,
                    source="phone", decided_by=WHO["supervisor"], decided_at=self.at(ago - 2, 16), compared=True, created_at=self.at(ago, 16), **words,
                )
                self.session.add(report)
                self.session.flush()
                visit.report_id = report.id
            if given.get("delivered"):
                visit.delivery_noted_at = visit.decided_at
            done = "Noted a delivery from" if given.get("delivered") else "Made an issue of what" if given.get("issue") else "Closed what"
            self.noted(ago, 16, f"{done} visitor {visit.id}{'' if given.get('delivered') else ' told'}", "supervisor")

    def add_reviews(self, waiting: bool) -> None:
        for number, given in enumerate(WORDS["review"]):
            if (given["status"] == "waiting") != waiting:
                continue
            who, ago, topic = self.workers[given["worker"]], given["ago"], given["topic"]
            fields = given["fields"] | ({"day": self.day(ago + 1 if given["fields"].get("late") else ago).isoformat()} if topic == "attendance" else {})
            review = Review(
                draft_id=f"checked-{number}", topic=topic, draft={"id": f"checked-{number}", "topic": topic, "said": [""], "danger": False, "fields": fields},
                worker_id=who.id, reporter_id=given.get("reporter"), source="phone", status=given["status"], created_at=self.at(ago, 9),
                phone=given.get("phone") or self.workers[given.get("reporter", who.id)].phone,
            )
            if not waiting:
                review.decided_at, review.decided_by = self.at(given["decided"], 16), WHO["supervisor"]
                if topic == "attendance":
                    what = f"{rules.day_text(fields['half_days'])} on {self.day(ago):%d %b}"
                else:
                    what = f"{rules.money(fields['amount_rupees'] * 100)} advance"
                self.noted(given["decided"], 16, f"{given['status'].capitalize()} a report for {who.label}: {what}", "supervisor")
            self.session.add(review)

    def add_old_notice(self) -> None:
        """A safety meeting two weeks ago. Nearly everyone heard it."""
        text = ANNOUNCEMENT[HINDI]
        languages = {worker.language for worker in self.workers.values()}
        notice = Notice(
            draft_id="notice-meeting", text=text, language=HINDI, texts={code: words for code, words in ANNOUNCEMENT.items() if code in languages},
            last_day=self.day(15), created_at=self.at(17, 17),
        )
        self.session.add(notice)
        self.session.flush()
        self.noted(17, 17, f"Announced to everyone: {text}", "supervisor")
        for who in self.workers:
            if who not in (7, DINESH, 13):
                self.session.add(NoticeHeard(notice_id=notice.id, worker_id=who, call_id=f"meeting-{who}", at=self.at(16, 17, who * 3)))

    def add_practice(self) -> None:
        """A finished emergency alert. It says that it is a practice, and its mode says that nobody was called."""
        languages = {worker.language for worker in self.workers.values()}
        texts = {code: words for code, words in WORDS["practice"].items() if code in languages}
        ago = 16
        practice = Emergency(
            text=texts["en-IN"], texts=texts, state="ended", mode="demo", created_at=self.at(ago, 15), started_at=self.at(ago, 15, 2), ended_at=self.at(ago, 15, 30),
        )
        self.translate(practice.text, texts[HINDI], practice.text)
        self.session.add(practice)
        self.session.flush()
        for who, worker in self.workers.items():
            result = {5: "no_answer", 9: "answered"}.get(who, "safe")
            self.session.add(
                EmergencyCall(
                    emergency_id=practice.id, worker_id=who, language=worker.language, status="answered" if result == "safe" else result,
                    answer="safe" if result == "safe" else "", here=self.mark_of(who, ago) != "-", sent_at=self.at(ago, 15, 3),
                    sends=alerting.MOST_CALLS_EACH if result == "no_answer" else 1,
                )
            )
        self.noted(ago, 15, f"Started the emergency alert: {practice.text}")
        self.noted(ago, 15, f"Ended the emergency alert: {practice.text}")

    def add_reports(self) -> None:
        """The people in a daily report are those on the register of that day."""
        self.session.flush()
        for given in [*WORDS["day"], None]:
            ago = given["ago"] if given else 1
            came = self.session.exec(select(Worker.trade).join(Attendance, Attendance.worker_id == Worker.id).where(Attendance.day == self.day(ago))).all()
            helpers = came.count("Helper")
            people = [{"trade_en": "Skilled", "count": len(came) - helpers}, {"trade_en": "Helper", "count": helpers}]
            if given:
                record = self.record_of(given)
                self.session.add(
                    DailyReport(id=f"day-{ago}", day=self.day(ago), said=[given["hindi"]], record=record | {"people": people}, saved_at=self.at(ago, 18))
                )
                self.noted(ago, 18, f"Saved the daily report for {self.day(ago):%d %b}", "supervisor")
            else:
                yesterday = self.session.get(DailyReport, "week")
                yesterday.said = [words.replace("8 लोग", f"{len(came)} लोग") for words in yesterday.said]
                english = yesterday.record["summary_en"].replace("8 people", f"{len(came)} people")
                yesterday.record = yesterday.record | {"people": people, "summary": yesterday.said[0], "summary_en": english}
                self.session.add(yesterday)

    def record_of(self, given: dict) -> dict:
        work = [{"work_en": work, "place_en": place, "quantity": quantity, "unit_en": unit} for work, place, quantity, unit in given["work"]]
        stuck, stuck_hindi = given.get("stuck", ["", ""])
        english = ". ".join(filter(None, [*morning.work_lines({"work": work}), stuck])) + "."
        record = {"summary": given["hindi"], "summary_en": english, "work": work, "blocked_by_en": [stuck] if stuck else [], "urgent_en": ""}
        self.translate(given["hindi"], given["hindi"], english)
        if stuck:
            self.translate(stuck, stuck_hindi, stuck)
        for line in (*morning.work_lines(record), "; ".join(morning.work_lines(record)), ". ".join(morning.work_lines(record))):
            self.translate(line, in_hindi(line), line)
        return record

    def add_stock(self) -> None:
        """One material is used up, and one came with a challan that was read from a photo."""
        for name, unit, low_at, received, used, ago in [("Binding wire", "kg", 10, 50, 50, 33), ("PVC pipes", "pieces", 10, 80, 35, 27)]:
            item = StockItem(name=name, unit=unit, low_at=low_at * 1000)
            self.session.add(item)
            self.session.flush()
            for change, days in ((received, ago), (-used, 4)):
                self.session.add(StockUpdate(item_id=item.id, change=change * 1000, source="console", at=self.at(days, 11)))
                self.noted(days, 11, f"{'Received' if change > 0 else 'Used'} {abs(change)} {unit} of {name}", "supervisor")
        tiles = StockItem(name="Floor tiles", unit="boxes", low_at=10_000)
        read = {"supplier": "Sample Tiles", "number": "ST-218", "day": self.day(10).isoformat(), "items": [{"name": "Floor tiles", "quantity": 60, "unit": "boxes"}]}
        challan = Challan(
            id="tiles", job_id="sample", state="saved", read=tidy(read, {}), supplier=read["supplier"], number=read["number"], day=self.day(10), created_at=self.at(10, 12),
        )
        self.session.add_all([tiles, challan])
        self.session.flush()
        self.session.add(StockUpdate(item_id=tiles.id, change=60_000, source="challan", challan_id=challan.id, at=self.at(10, 12)))
        self.session.add(StockUpdate(item_id=tiles.id, change=-22_000, source="console", at=self.at(3, 17)))
        self.noted(10, 12, "Added a delivery from Sample Tiles to stock, 1 line", "supervisor")
        waiting = tidy(CHALLAN | {"number": "DC-103", "day": self.day(1).isoformat()}, {})
        self.session.add(Challan(id="waiting", job_id="sample", state="ready", read=waiting, created_at=self.at(1, 16)))

    def add_gear(self) -> None:
        """Nearly everyone has a helmet and shoes. One belt came back and one helmet broke."""
        have = {"Helmet": (4, 5, 7, 8, 9, 10, 11, 12, 13), "Safety shoes": (2, 3, 5, 6, 8, 9, 10, 11, 12)}
        for item, people in have.items():
            self.session.add_all(GearIssue(worker_id=who, item=item, given_on=self.day(JOINED.get(who, 35))) for who in people)
        for who, item, status, given, closed in [(DINESH, "Helmet", "back", 40, 12), (VENKAT, "Safety belt", "back", 25, 11), (GANESH, "Helmet", "lost", 40, 20)]:
            self.session.add(GearIssue(worker_id=who, item=item, status=status, given_on=self.day(given), closed_on=self.day(closed)))
            self.noted(closed, 17, f"{'Returned' if status == 'back' else 'Lost or damaged'}: 1 {item} from {self.workers[who].label}", "supervisor")

    def add_plan(self) -> None:
        """Yesterday is done, two are done today, and tomorrow goes on with the same work."""
        self.session.flush()
        for line in self.session.exec(select(PlanLine).where(PlanLine.day == self.today)).all():
            same = {"worker_id": line.worker_id, "text": line.text, "spoken": line.spoken}
            self.session.add(PlanLine(**same, day=self.day(1), done_at=None if line.worker_id == 5 else self.at(1, 17)))
            if line.worker_id not in (2, 7):
                self.session.add(PlanLine(**same, day=self.day(-1)))
            if line.worker_id in (2, 13):
                line.done_at = self.at(0, 12)
        self.add_round()
        self.noted(1, 18, f"Changed the plan for {self.day(-1):%d %b}, 9 lines", "supervisor")

    def add_round(self) -> None:
        """What came of the two calls about the work of today. Some tasks are left for the visitor to play."""
        answers = {2: ("done", 0), 6: ("half", 0), SHIVANNA: ("stuck", 0), GANESH: ("not_started", 1), MURUGAN: ("unclear", 1)}
        lines = {line.worker_id: line for line in self.session.exec(select(PlanLine).where(PlanLine.day == self.today))}
        for line in lines.values():
            self.translate(line.text, IN_HINDI_TOO.get(line.text, line.spoken), line.text)
        for minute, who in enumerate((2, IMRAN, 6, GANESH, MURUGAN, VENKAT, SHIVANNA)):
            line, first, second = lines[who], self.at(0, 9, 10 + 3 * minute), self.at(0, 12 if who == 2 else 16, 3 * minute)
            call = TaskCall(worker_id=who, day=self.today, text=line.text, spoken=line.spoken, language=self.workers[who].language, mode="demo", step="over", sent_at=first)
            call.told, call.status = who != VENKAT, "no_answer" if who == VENKAT else "told"
            call.tries = [{"at": first.isoformat(), "result": call.status}]
            if who in answers:
                kind, place = answers[who]
                known = [[one for one in round_words.WORDS[language]["answers"] if one["is"] == kind][place] for language in (call.language, HINDI)]
                call.kind, call.status, call.state = "ask", "answered", "to_check" if kind == "unclear" else kind
                call.said, call.said_at = known[0]["says"], second
                self.translate(known[0]["says"], known[1]["says"], known[0]["english"])
            if who != IMRAN:
                call.tries, call.sent_at = [*call.tries, {"at": second.isoformat(), "result": call.status}], second
            if call.state == "done":
                line.done_at = second
            self.session.add(call)
        for language in round_words.WORDS:
            # The ready answers of the played call, which the pages show in English and in Hindi, also as an alert.
            for kind in round_words.OFFERED:
                one = round_words.ready(language, kind)
                self.translate(one["says"], round_words.ready_in_hindi(language, kind), one["english"])
        self.add_yesterday()

    def add_yesterday(self) -> None:
        """Most workers said themselves that their work was done, and one had not begun. The supervisor ticked the others."""
        for number, line in enumerate(self.session.exec(select(PlanLine).where(PlanLine.day == self.day(1), PlanLine.done_at.is_not(None)).order_by(PlanLine.id)).all()):
            if number % 4 == 3:
                continue
            language, at = self.workers[line.worker_id].language, self.at(1, 16, 3 * number)
            said, line.done_at = round_words.ready(language, "done")["says"], at
            tries = [{"at": self.at(1, 9, 10 + 3 * number).isoformat(), "result": "told"}, {"at": at.isoformat(), "result": "answered"}]
            self.session.add(TaskCall(
                worker_id=line.worker_id, day=line.day, text=line.text, spoken=line.spoken, language=language, mode="demo", step="over", kind="ask",
                told=True, status="answered", state="done", said=said, said_at=at, sent_at=at, tries=tries,
            ))

        line = self.session.exec(select(PlanLine).where(PlanLine.day == self.day(1), PlanLine.done_at.is_(None))).one()
        said, at = next(one["says"] for one in round_words.WORDS[HINDI]["answers"] if one["is"] == "not_started"), self.at(1, 16, 40)
        tries = [{"at": self.at(1, 9, 50).isoformat(), "result": "told"}, {"at": at.isoformat(), "result": "answered"}]
        self.session.add(TaskCall(
            worker_id=line.worker_id, day=line.day, text=line.text, spoken=line.spoken, language=HINDI, mode="demo", step="over", kind="ask",
            told=True, status="answered", state="not_started", said=said, said_at=at, sent_at=at, tries=tries,
        ))

    def add_blocked(self) -> None:
        self.session.add(Blocked(phone="+910000100088", blocked_by=WHO["manager"], created_at=self.at(21, 12)))
        self.noted(21, 12, f"Blocked the number {rules.mask_phone('+910000100088')}")

    def finish_notices(self) -> None:
        """The announcement for everyone gets the languages that the smaller sample does not have."""
        notice = self.session.exec(select(Notice).where(Notice.draft_id == "notice-0")).one()
        notice.texts = notice.texts | WORDS["playing"]
        self.translate(notice.text, notice.text, WORDS["playing"]["en-IN"])
        self.session.add(notice)

    def play_calls(self) -> None:
        """What the workers say and what the agent answers is real, only the workers are not."""
        # The agent does not know the site of a caller before they say who they are.
        sites.any_site(self.session)
        line = WithSamples(Nobody())
        for ago in range(PLAYED_DAYS - 1, -1, -1):
            for number, who in enumerate(self.workers):
                mark = self.mark_of(who, ago)
                if mark != "-" and self.is_played(who, ago):
                    keys = ["todays_work"] if number % 4 == 1 and ago < 2 else []
                    self.play(line, self.workers[who], [*keys, SENTENCES[mark], "done", "yes"], self.at(ago, 17, 5 + number * 3))
        sites.work_in(self.session, self.site.id)

    def play(self, line: WithSamples, worker: Worker, keys: list[str], began: datetime) -> None:
        session, lasts = self.session, timedelta(seconds=14 + 13 * len(keys))
        began = min(began, self.now - lasts)
        call, _greeting = start_call(session, worker.phone, began)
        call.source = "phone"
        for number, key in enumerate(keys):
            take_turn(session, line, call, f"{call.id}-{number}", [], began, SAYINGS[key]["words"][worker.language], demo=True)
        ended = began + lasts
        for number in range(len(keys)):
            session.get(Turn, f"{call.id}-{number}").started_at = began + timedelta(seconds=12 + 13 * number)
        # The worker hangs up.
        call.state, call.last_at = "ended", ended
        session.add(CallEnd(call_id=call.id, seconds=(ended - began).seconds, ended_at=ended))
        session.exec(update(Attendance).where(Attendance.call_id == call.id).values(updated_at=ended))
        session.exec(update(NoticeHeard).where(NoticeHeard.call_id == call.id).values(at=began))

    def add_summaries(self) -> None:
        """One for each of the last mornings, with what was open on that day."""
        reports = self.session.exec(select(Report).where(Report.status != "noted", Report.same_as.is_(None))).all()
        asked = [report for report in reports if report.topic in NEED_ANSWER]
        issues = [report for report in reports if report.topic not in NEED_ANSWER]
        for ago in range(13, -1, -1):
            facts = morning.gather(self.session, self.day(ago))
            if ago:
                before = self.day(ago + 1)
                still = [issue for issue in issues if trends.open_at_the_end_of(before, [issue], ("closed", "cancelled"))]
                shown = sorted(still, key=lambda issue: (not issue.danger, issue.created_at))[:5]
                facts |= {
                    "low_stock": [], "open_issues": len(still),
                    "oldest_and_dangerous_issues": [
                        {"issue": issue.summary_en, "danger": issue.danger, "days_open": (self.day(ago) - rules.site_day(issue.created_at)).days} for issue in shown
                    ],
                    "requests_waiting_for_an_answer": trends.open_at_the_end_of(before, asked, ("approved", "refused", "cancelled")),
                }
            for text in [*facts["work_done"], *facts["stuck"], *facts["urgent"], *facts["low_stock"]]:
                self.translate(text, in_hindi(text), text)
            self.session.add(MorningSummary(day=self.day(ago), facts=facts, text=morning.plain_text(facts), text_hi=self.summary_in_hindi(facts, ago)))

    def summary_in_hindi(self, facts: dict, ago: int) -> str:
        day = self.day(ago + 1)
        lines = [f"ज़रूरी: {in_hindi(news)}" for news in facts["urgent"]]
        for issue in facts["oldest_and_dangerous_issues"]:
            if issue["danger"]:
                known = self.translations.get((issue["issue"], HINDI)) or in_hindi(issue["issue"])
                since = f"{issue['days_open']} दिन से खुला" if issue["days_open"] else "नया"
                lines.append(f"ख़तरा, {since}: {known.strip(' .।')}")
        lines.append(f"{day:%d} {MONTHS[day.month - 1]} को {facts['workers_on_the_list']} में से {facts['workers_who_came']} मज़दूर आए")
        lines += [in_hindi(work) for work in facts["work_done"]]
        lines += [f"रुका हुआ: {in_hindi(reason)}" for reason in facts["stuck"]]
        lines += [f"स्टॉक कम है: {in_hindi(item)}" for item in facts["low_stock"]]
        lines += [f"खुली समस्याएँ: {facts['open_issues']}", f"जवाब बाकी: {facts['requests_waiting_for_an_answer']}"]
        return "। ".join(lines) + "।"

    def add_other_site(self) -> None:
        """A second, smaller site with its own people and records."""
        given, session = WORDS["other_site"], self.session
        site = Site(name=given["name"], pay_day=7, starts_at=8 * 60, ends_at=17 * 60)
        session.add(site)
        session.flush()
        sites.work_in(session, site.id)
        people = [self.add_worker(worker, 30 + number, 2001 + number, site.id) for number, worker in enumerate(given["worker"])]
        for ago in range(20, 0, -1):
            for worker in people:
                mark = "-" if self.day(ago).weekday() == 6 else Random(f"{worker.number} {self.day(ago)}").choice("ffffffffoh-")
                if mark != "-":
                    half_days, overtime = MARKS[mark]
                    pay = rules.day_pay(worker, half_days, overtime)
                    session.add(
                        Attendance(worker_id=worker.id, day=self.day(ago), half_days=half_days, overtime_minutes=overtime, earned_paise=pay, source="phone", updated_at=self.at(ago, 17, 30))
                    )
        item = StockItem(name="Bricks", unit="pieces", low_at=500_000)
        session.add(item)
        session.flush()
        session.add(StockUpdate(item_id=item.id, change=3_000_000, source="console", at=self.at(9, 11)))
        session.add(GearIssue(worker_id=people[0].id, item="Helmet", given_on=self.day(20)))
        facts = morning.gather(session, self.today)
        session.add(MorningSummary(day=self.today, facts=facts, text=morning.plain_text(facts), text_hi=self.summary_in_hindi(facts, 0)))
        session.add(Change(who=WHO["manager"], what=f"Added {item.name} to stock", at=self.at(9, 11)))
        session.flush()
        sites.work_in(session, self.site.id)

    def write_changes(self) -> None:
        """The log is read from the end, so its rows have to be in the order of time."""
        self.session.flush()
        everything = [(row.at.astimezone(SITE_TIMEZONE), row.who, row.what) for row in self.session.exec(select(Change))] + self.changes
        self.session.exec(delete(Change))
        self.session.add_all(Change(at=moment, who=who, what=what) for moment, who, what in sorted(everything))


MONTHS = "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split()


def not_later_than_now(session: Session, weeks: Weeks) -> None:
    """The last week is written for a whole day. Early in the morning some of it would still be to come."""
    for table, columns in ((DayTimes, ("came_told_at", "updated_at")), (Ride, ("created_at",)), (Alert, ("created_at",)), (Visit, ("created_at",))):
        for column in columns:
            late = getattr(table, column) > weeks.now
            session.exec(update(table).where(late).values({column: weeks.at(0, 9)}))


def in_hindi(line: str) -> str:
    """Puts a line of work together from its parts, such as: Plaster, Second floor, 50 square metres."""
    if line in IN_HINDI_TOO:
        return IN_HINDI_TOO[line]
    if left := re.fullmatch(r"([\d.]+ .+) of (.+) left", line):
        return f"{in_hindi(left[2])}, {in_hindi(left[1])} बचा"
    for between in ("; ", ". ", ", "):
        if between in line:
            return between.join(in_hindi(part) for part in line.split(between))
    number, _, unit = line.partition(" ")
    return f"{number} {IN_HINDI_TOO.get(unit, unit)}" if number[:1].isdigit() else line


def fill(session: Session, now: datetime) -> None:
    weeks = Weeks(session, now)
    today, site_id = weeks.today, weeks.site.id
    sites.work_in(session, site_id)
    weeks.add_workers()
    weeks.add_issues()
    weeks.add_dangers()
    weeks.add_requests(late=False)
    weeks.add_visits()
    weeks.add_reviews(waiting=False)
    weeks.add_old_notice()
    weeks.add_practice()
    weeks.add_attendance()
    session.flush()

    sample_week.add_times(session, today)
    sample_week.add_stock(session, today)
    sample_week.add_issues(session, today, weeks.workers)
    sample_week.add_requests(session, today)
    sample_week.add_gear(session, today)
    sample_week.add_reviews(session, today, weeks.workers)
    sample_week.add_visits(session, today)
    sample_week.add_newcomers(session, today)
    sample_week.add_notices(session, today)
    sample_week.add_translations(session)
    sample_week.add_daily_report(session, today)
    sample_week.add_logins(session, today)
    session.flush()

    not_later_than_now(session, weeks)
    weeks.finish_notices()
    weeks.add_requests(late=True)
    weeks.add_reviews(waiting=True)
    weeks.add_stock()
    weeks.add_suppliers()
    weeks.add_sales()
    weeks.add_gear()
    weeks.add_blocked()
    weeks.add_plan()
    weeks.play_calls()
    sample_week.add_changes(session, today, weeks.workers)
    weeks.add_payments()
    weeks.add_reports()
    session.flush()
    weeks.add_summaries()
    weeks.add_other_site()
    weeks.write_changes()
    weeks.write_translations()
    session.commit()
