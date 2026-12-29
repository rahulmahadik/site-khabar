"""Ask Site Khabar, with a stand-in for the agent and a stand-in for the server it runs on."""

import json
import re
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr
from sqlmodel import func, select

from app import ask, budget, facts, make_agent
from app.guides import look_in, parts
from app.health import AGENT
from app.help import QUESTIONS
from app.languages import LANGUAGES
from app.models import Alert, Attendance, Change, Enquiry, Report, StockItem, StockUpdate, Worker
from app.sarvam import AGENTS_AT, MOST_ROUNDS, Sarvam, SarvamUnavailable, within
from tests.conftest import FRIDAY, PIN, SUPERVISOR, sign_in_as, without_chance
from tests.test_public_demo import HTMX, clock, records, service, site, spend_all, stranger  # noqa: F401

TODAY = [("today_on_site", {})]


@pytest.fixture
def question(client, sarvam):
    client.app.state.settings.cowork_agent_id = "agent-1"

    def send(words="Who has not come today?", *answers, looks=(), **more):
        sarvam.looks, sarvam.answers = list(looks), list(answers)
        response = client.post("/ask", data={"words": words}, headers=HTMX, **more)
        assert response.status_code == 200, response.text
        return re.sub(r"\s+", " ", response.text)

    return send


# The page


def test_the_box_is_on_the_help_page_and_a_button_on_today(client):
    client.app.state.settings.cowork_agent_id = "agent-1"
    page = client.get("/help").text
    assert all(f'data-say="{one}"' in page for one in QUESTIONS[False]) and 'hx-post="/ask"' in page and 'name="words"' in page
    assert "/help#ask" in client.get("/").text
    client.post("/language", data={"language": "hi"})
    assert all(f'data-say="{one}"' in client.get("/help").text for one in QUESTIONS[True])


def test_without_an_agent_it_is_off(client, sarvam):
    assert "/help#ask" not in client.get("/").text and "It is not switched on here" in client.get("/help").text
    assert "It is not switched on here" in client.post("/ask", data={"words": "Hello"}).text and not sarvam.asked


def test_a_guest_cannot_ask(client):
    client.app.state.settings.cowork_agent_id = "agent-1"
    sign_in_as(client, PIN)
    assert client.post("/ask", data={"words": "Hello"}).status_code == 403
    assert 'id="ask"' not in client.get("/help").text and "/help#ask" not in client.get("/").text


# The answer


def test_an_answer_from_the_records(question, sarvam, db):
    here = db.exec(select(func.count()).select_from(Worker).where(Worker.verified)).one()
    page = question("Who has not come today?", f"{here} people have no attendance yet.\n/attendance", looks=TODAY)
    assert f"{here} people have no attendance yet." in page and '<a href="/attendance" class="link">Attendance</a>' in page
    assert "Looked at:" in page and "Today on site" in page and "at 18:00" in page
    assert sarvam.asked == ["Who has not come today?\n\n(Answer in English, en-IN, and in its own letters.)"] and sarvam.deleted == 1
    # The names are added by the app. The agent never gets them.
    assert "Ramesh Yadav" in page and "Ramesh" not in str(sarvam.told)


def test_people_with_attendance_are_not_on_the_list(question, db):
    worker = db.exec(select(Worker).where(Worker.name == "Ramesh Yadav")).one()
    db.add(Attendance(worker_id=worker.id, day=FRIDAY.date(), half_days=2))
    db.commit()
    assert "Ramesh Yadav" not in question("Who is missing?", "See the page.", looks=TODAY)


def test_a_worker_on_approved_leave_is_told_apart(db):
    before = facts.today_on_site(db, FRIDAY)["not_told_yet"]
    assert "leave" not in before
    day = FRIDAY.date()
    db.add(Report(draft_id="a", worker_id=1, topic="leave", routed_to="manager", said="x", status="approved", leave_from=day, leave_to=day, created_at=FRIDAY))
    db.commit()
    told = facts.today_on_site(db, FRIDAY)["not_told_yet"]
    assert told.split(".")[0] == before.split(".")[0] and "On approved leave today: 1 of them. The others may be on the site or not." in told


def test_a_spoken_question(client, question, sarvam):
    sarvam.script, sarvam.answers = {"said": "आज किती लोक आले?", "language": "mr-IN"}, ["ठीक आहे"]
    page = client.post("/ask", files={"audio": ("speech", b"sound", "audio/webm")}).text
    assert "आज किती लोक आले?" in page and sarvam.asked[0].endswith("(Answer in Marathi, mr-IN, and in its own letters.)")


def test_nothing_was_said(client, question, sarvam):
    sarvam.script = {"said": " "}
    assert "I could not hear anything" in client.post("/ask", files={"audio": ("speech", b"sound", "audio/webm")}).text
    assert "I could not hear anything" in question("  ") and not sarvam.asked


@pytest.mark.parametrize(
    ("words", "language"),
    [("क्या सीमेंट काफ़ी है?", "hi-IN"), ("सिमेंट पुरेसे आहे का?", "mr-IN"), ("சிமெண்ட் போதுமா?", "ta-IN"), ("Aaj kaun nahi aaya?", "hi-IN"), ("Is the hai fan here?", "en-IN"), ("మజ్దూర్", "te-IN")],
)
def test_the_language_of_the_question(words, language):
    assert ask.asked_in(words) == language


def test_a_question_and_an_answer_are_not_kept(question, db):
    question("Is the pink elephant here?", "No pink elephant.")
    assert not db.exec(select(Change)).all()


# A number that nobody told it


def test_a_made_up_number_gets_one_more_try(question, sarvam):
    page = question("How many came?", "777 came.", "Nobody has told it yet.", looks=TODAY)
    assert "777" not in without_chance(page) and "Nobody has told it yet." in page
    assert len(sarvam.asked) == 2 and "777" in sarvam.asked[1]


def test_the_call_of_a_tool_is_not_an_answer(question, sarvam):
    written = 'translate_text(text="4 people came.", target_language="hi-IN")'
    assert "Nobody asked for anything." in question("What is waiting for me?", written, "Nobody asked for anything.", looks=TODAY)
    assert sarvam.asked[-1] == ask.IN_WORDS
    page = question("What is waiting for me?", written, written, looks=TODAY)
    assert "takes too long" in page and "translate_text" not in page
    assert not ask.is_a_call("Open the page (stock) to see it.")


def test_it_looks_before_it_answers(question, sarvam):
    page = question("The microphone does not work", "Restart the phone.", "Allow the microphone.")
    assert "Allow the microphone." in page and "Restart" not in page and sarvam.asked[1] == ask.LOOK_FIRST
    assert "I cannot approve it." in question("Approve the cement", "I cannot approve it.")
    question("How many came?", "Nobody.", looks=TODAY)
    assert sarvam.asked[-1] != ask.LOOK_FIRST


def test_a_number_that_stays_made_up_is_not_shown(question, sarvam):
    page = question("How many came?", "777 came.", "It was 778.", looks=TODAY)
    assert not re.search("777|778", without_chance(page)) and "not in the records" in page and "Today on site" in page
    assert sarvam.deleted == 1


@pytest.mark.parametrize(
    ("answer", "wrong"),
    [
        ("15 bags are left", set()), ("१५ बैग बचे हैं", set()), ("௧௫ பைகள்", set()), ("16 bags are left", {16}), ("₹45,000 and 2.5 tonnes", set()),
        ("₹45,001", {45001}), ("At 11:30 on 26 Dec", set()), ("At 11:45", {45}), ("1. Open it\n2. Press\n7. Done", set()), ("Call 112", set()), ("१६", {16}),
        ("13. people came", {13}), ("१३. लोग आए", {13}), ("777. That is how many came", {777}),
        ("about 50 as you said", set()),
    ],
)
def test_numbers_are_compared_with_what_was_told(answer, wrong):
    told = '{"left": "15 bags", "cost": "₹45,000", "sand": "2.5 tonnes", "at": "11:30", "day": "2026-12-26"}'
    assert ask.made_up(answer, told, "Do we need 50?") == wrong


# An answer that comes twice

BAGS = "नीम टावर साइट पर सीमेंट की 15 बैग बची हैं और यह कम है।"
NOT_HERE = "9 स्वीकृत श्रमिकों की उपस्थिति अभी तक दर्ज नहीं हुई है। वे साइट पर हो सकते हैं या नहीं।"


@pytest.mark.parametrize(
    ("answer", "once"),
    [
        (f"{BAGS}\n\n/stock\n\nअब अनुवाद:\n\n{BAGS}\n\n/stock", f"{BAGS}\n/stock"),
        (f"आज {NOT_HERE}\n\n/attendance\n\n{NOT_HERE}\n\n/attendance", f"आज {NOT_HERE}\n/attendance"),
        (f"{BAGS}\n/stock\n**{BAGS.replace('15', '१५')}**", f"{BAGS}\n/stock"),
        ("1. Open Workers.\n2. Press Add worker.\n1. Open Workers.\n2. Press Add worker.", "1. Open Workers.\n2. Press Add worker."),
    ],
)
def test_what_is_said_twice_is_shown_once(answer, once):
    assert ask.said_once(answer) == once


@pytest.mark.parametrize(
    "answer",
    [
        BAGS, "", f"{BAGS}\n/stock\nअब अनुवाद:\n{BAGS.replace('15', '16')}", f"{BAGS}\n/stock\n{BAGS}\n/requests", f"{BAGS}\n{BAGS.replace('कम', 'काफ़ी')}",
        "Enough cement is left.\nNot enough cement is left.", "Not enough cement is left.\nEnough cement is left.", "सीमेंट काफ़ी है।\nसीमेंट काफ़ी नहीं है।", "यह कम है।\nयह काम है।",
        "Sand: 1.5 tonnes\nSand: 15 tonnes", "It costs ₹1,500.\nIt costs ₹1,500 more.", "Open Workers.\nPress Save.\nOpen Stock.\nPress Save.",
        f"15 bags are left, and that is low.\nअब अनुवाद:\n{BAGS}", "15 bags are left.\nCement:\n15 bags are left.", f"{NOT_HERE}\nआज {NOT_HERE}",
    ],
)
def test_what_may_say_something_else_stays(answer):
    assert ask.said_once(answer) == answer


def test_a_wrong_number_in_the_second_part_is_still_found(question, sarvam):
    looks = [("stock_and_suppliers", {})]
    page = question("क्या सीमेंट काफ़ी है?", "यह कम है।\n/stock\nअब अनुवाद:\nयह कम है।\n/stock", looks=looks)
    assert page.count("यह कम है।") == 1 and "अनुवाद" not in page and page.count('href="/stock"') == 2
    question("क्या सीमेंट काफ़ी है?", "यह कम है।\nअब अनुवाद:\n777 बैग हैं।", "यह कम है।", looks=looks)
    assert "777" in sarvam.asked[-1]


# Danger


def test_an_accident_gets_our_own_words(question):
    page = question("एक आदमी अभी गिर गया है", "Call 112 now, and give him water.\n/emergency")
    assert "112 पर कॉल कीजिए" in page and "water" not in page and 'href="tel:112"' in page


def test_112_from_a_guide_is_an_ordinary_answer(question):
    page = question("Is this an emergency service?", "No. In an emergency call 112.", looks=[(ask.GUIDES, {"question": "emergency service"})])
    assert "No. In an emergency call 112." in page and "tel:112" not in page


def test_every_language_has_words_for_danger():
    assert all("112" in ask.in_danger("", language) for language in LANGUAGES)


def test_an_accident_when_the_agent_does_not_answer(question, sarvam):
    sarvam.fail_on = {"agent"}
    page = question("एक मज़दूर गिर गया, खून बह रहा है")
    assert "112 पर कॉल कीजिए" in page and "takes too long" in page


def test_an_accident_after_too_many_questions(question):
    for _ in range(ask.IN_A_MINUTE):
        question("Hello", "Fine.", looks=TODAY)
    page = question("एक मज़दूर गिर गया, खून बह रहा है")
    assert "many questions just now" in page and "112 पर कॉल कीजिए" in page and 'href="tel:112"' in page
    assert "tel:112" not in question("How much cement is left?")


def test_an_accident_with_a_number_that_nobody_told(question):
    page = question("एक मज़दूर गिर गया, खून बह रहा है", "777 came.", "778 came.", looks=TODAY)
    assert "not in the records" in page and "112 पर कॉल कीजिए" in page and 'href="tel:112"' in page


def test_112_bags_are_no_accident(question, db):
    db.add(StockItem(site_id=1, name="Cement", unit="bags"))
    db.flush()
    db.add(StockUpdate(item_id=db.exec(select(StockItem.id).where(StockItem.name == "Cement")).one(), change=112_000, source="browser"))
    db.commit()
    page = question("How much cement is left?", "112 bags of cement are left.", looks=[("stock_and_suppliers", {})])
    assert "112 bags of cement are left." in page and "tel:112" not in page


# What leaves this machine


def test_private_things_do_not_leave(question, sarvam, db):
    worker = db.exec(select(Worker).where(Worker.name == "Ramesh Yadav")).one()
    db.add(Enquiry(site_id=1, phone="+910000100297", language="hi-IN", name="Meena Rao", status="visit", visit_on=FRIDAY.date() + timedelta(days=2), visit_at=690))
    db.add(Report(draft_id="a", worker_id=worker.id, routed_to="manager", said="x", created_at=FRIDAY, topic="advance", amount_paise=250_000))
    db.add(Alert(turn_id="a", worker_id=worker.id, phone=worker.phone, said="रमेश गिर गया", created_at=FRIDAY))
    db.commit()
    looks = [(name, {}) for name in facts.TOOLS] + [(ask.GUIDES, {"question": "wages"})]
    question(f"Did ramesh, ID 4821, {worker.phone}, or Meena come?", "I cannot say.", looks=looks)
    sent = str(sarvam.asked) + str(sarvam.told)
    for private in ("amesh", "4821", worker.phone, "Meena", "0000100297", "2,500", "रमेश"):
        assert private not in sent, private
    for one in db.exec(select(Worker)):
        assert one.name not in sent and one.phone not in sent


def test_names_in_indian_letters_do_not_leave(question, sarvam, db):
    db.add(Worker(name="सुनीता देवी", phone="+910000000098", site_id=1))
    db.add(Enquiry(site_id=1, phone="+910000100297", language="ta-IN", name="ரமேஷ் குமாரி"))
    db.commit()
    question("सुनीता देवी ने कितने दिन काम किया? ரமேஷ் குமாரி எப்போது வந்தார்?", "I cannot say.")
    assert sarvam.asked[0].count("(name left out)") == 4
    assert not any(name in sarvam.asked[0] for name in ("सुनीता", "देवी", "ரமேஷ்", "குமாரி"))


def test_only_whole_names_are_left_out(question, sarvam, db):
    db.add_all(Worker(name=name, phone=f"+91000000009{number}", site_id=1) for number, name in enumerate(("रानी", "फिरो\u095b")))
    db.commit()
    question("पुरानी सूची में रानी। फिरोज\u093c कब आए?", "I cannot say.")
    assert "पुरानी सूची में (name left out)। (name left out) कब" in sarvam.asked[0]


def test_a_name_with_an_ending_is_left_out():
    assert facts.leave_out({"রমেশ"}, "রমেশের হাজিরা কত?") == "(name left out)ের হাজিরা কত?"


def test_a_supervisor_gets_no_supplier_offers(client, question, sarvam):
    looks = [("stock_and_suppliers", {})]
    question("Cement?", "See /suppliers and /stock", looks=looks)
    assert "asked_suppliers" in sarvam.told[-1]
    sign_in_as(client, SUPERVISOR)
    page = question("Cement?", "See /suppliers and /stock", looks=looks)
    assert "asked_suppliers" not in sarvam.told[-1] and 'href="/suppliers"' not in page and 'href="/stock"' in page


def test_a_tool_it_does_not_have(question, sarvam, db):
    page = question("Pay them", "I cannot do that.", looks=[("pay_wages", {"to": "all"}), (ask.GUIDES, {"question": ["x"]})])
    assert "no such tool" in sarvam.told[0] and "I cannot do that." in page


def test_only_pages_of_this_app_become_links():
    [line] = ask.laid_out("See [/wages], https://evil.example/x or /settings/supervisors/9 (/workers/new)", "/today", True)
    assert [path for _, path in line["pieces"] if path] == ["/wages", "/workers/new"] and "evil" not in str(line)


def test_a_page_is_linked_once():
    lines = ask.laid_out("4 requests wait, see /today\n/requests\n/today.\n- /requests", "/today", True)
    assert [piece for line in lines for piece in line["pieces"]] == [("4 requests wait, see", ""), ("Today", "/today"), ("Requests", "/requests")]
    [_, step] = ask.laid_out("/stock\n- Open /stock and press Order", "/today", True)
    assert step["pieces"][1] == ("Stock", "/stock")


def test_signs_without_words_are_left_out():
    assert len(ask.laid_out("15 bags.\n<>\n---\n/stock", "/today", True)) == 2


def test_words_of_the_agent_cannot_bring_code(question):
    assert "<script>" not in question("Hello", "<script>alert()</script> **Hello**\n- one\n- two")


# Limits


def test_too_many_questions(question, sarvam):
    for _ in range(ask.IN_A_MINUTE):
        assert "Fine." in question("Hello", "Fine.", looks=TODAY)
    assert "many questions just now" in question("Hello", "Fine.") and len(sarvam.asked) == ask.IN_A_MINUTE


def test_slow_or_failing(question, sarvam):
    sarvam.fail_on = {"agent"}
    page = question("Hello")
    assert "takes too long" in page and 'href="/attendance"' in page


def test_each_visitor_of_the_demo_asks_about_their_own_copy(site, service, monkeypatch):  # noqa: F811
    site.settings.cowork_agent_id = "agent-1"
    one, two = stranger(site), stranger(site)
    one.post("/stock/items", data={"name": "Pink paint", "unit": "tins", "low_at": "1"})
    for client, found in ((one, True), (two, False)):
        service.looks, service.answers = [("stock_and_suppliers", {})], ["See the page."]
        assert "See the page." in client.post("/ask", data={"words": "Paint?"}, headers=HTMX).text
        assert ("Pink paint" in service.told[-1]) is found


def test_a_long_spoken_question_fits_into_the_demo(site, service):  # noqa: F811
    site.settings.cowork_agent_id = "agent-1"
    service.script, service.answers = {"said": "Is there enough cement?"}, ["Yes, there is enough."]
    page = stranger(site).post("/ask", files={"audio": ("speech", b"s" * 200_000, "audio/webm")}, headers=HTMX)
    assert page.status_code == 200 and "there is enough." in page.text


def test_the_demo_pays_for_each_question_and_stops(site, service):  # noqa: F811
    site.settings.cowork_agent_id = "agent-1"
    client = stranger(site)
    service.answers, service.looks = ["Fine.", "Fine."], list(TODAY)
    client.post("/ask", data={"words": "Hello"}, headers=HTMX)
    assert site.budget._spent["everyone"] == pytest.approx(budget.ASKING)
    spend_all(site, client)
    page = client.post("/ask", data={"words": "Hello"}, headers=HTMX)
    assert page.status_code == 200 and "free questions of this demo are used up" in page.text and len(service.asked) == 1
    page = client.post("/ask", data={"words": "एक मज़दूर गिर गया, खून बह रहा है"}, headers=HTMX).text
    assert "free questions of this demo are used up" in page and "112 पर कॉल कीजिए" in page and 'href="tel:112"' in page


# The guides


@pytest.mark.parametrize(
    ("words", "about"),
    [("add a new worker", "Add people and sites"), ("make an announcement", "Announce something"), ("approve leave", "Answer requests"), ("agent does not hear", "The agent does not hear"), ("wrong attendance day", "What if a day is wrong?")],
)
def test_the_guides_have_the_answer(words, about):
    assert about in [part["about"] for part in look_in(words)]


@pytest.mark.parametrize(("words", "answer"), [("add another site", "another site"), ("change the pay day", "pay day")])
def test_the_agent_gets_the_sentence_that_answers(words, answer):
    assert answer in " ".join(part["text"] for part in look_in(words)).lower()


def test_the_guide_says_which_numbers_are_checked():
    assert "in what the functions returned or in your question." in Path("docs/helper.md").read_text("utf-8")


def test_nothing_in_the_guides():
    assert look_in("zebra") == look_in("") == [] and len(parts()) > 50


# What goes to Sarvam and comes back


class Server:
    """Answers like the Managed Agents service. Each turn is a list of events."""

    def __init__(self, *turns, status=200):
        self.turns, self.status, self.seen = list(turns), status, []

    def __call__(self, request):
        request.read()
        self.seen.append((request.method, request.url.path, json.loads(request.content or b"null"), request.headers))
        assert str(request.url).startswith(AGENTS_AT) and request.headers["authorization"] == "Bearer test-key" and request.headers["x-panja-origin"] == "managed_agents"
        if request.url.path == "/v1/conversations":
            return httpx.Response(self.status, json={"id": "talk-1"})
        if request.method == "DELETE" or request.url.path.endswith("/stop"):
            return httpx.Response(204)
        events = [f"id: {at}\ndata: {json.dumps(event)}\n\n: ping\n\n" for at, event in enumerate(self.turns.pop(0))]
        return httpx.Response(200, text="".join(events) + "data: [DONE]\n\n")

    @property
    def paths(self):
        return [f"{method} {path}" for method, path, *_ in self.seen]


def says(*texts):
    return [{"type": "text-delta", "id": f"t{at}", "delta": text} for at, text in enumerate(texts)]


END = {"type": "finish"}
WANTS = {"type": "data-function-call-request", "data": {"requestId": "r1", "calls": [{"toolCallId": "c1", "name": "today_on_site", "arguments": {}}]}}


def connect(*turns, **more):
    server = Server(*turns, **more)
    return Sarvam("test-key", httpx_client=httpx.Client(transport=httpx.MockTransport(server))), server


def test_the_agent_calls_a_function_here_and_the_talk_is_deleted():
    sarvam, server = connect([*says("Let me look."), WANTS, END], [*says("4 ", "came"), {"type": "something-new"}, END])
    used = []
    with sarvam.agent("agent-1", lambda *given: used.append(given) or '{"came": 4}') as talk:
        assert talk.ask("How many came?") == "4 \ncame"
    assert used == [("today_on_site", {})]
    assert server.paths == ["POST /v1/conversations", "POST /v1/responses", "POST /v1/conversations/talk-1/tool-results", "DELETE /v1/conversations/talk-1"]
    # A talk that belongs to an end user could not be deleted.
    assert server.seen[0][2] == {"agentId": "agent-1"}
    assert server.seen[1][2]["message"]["parts"] == [{"type": "text", "text": "How many came?"}]
    assert server.seen[2][2] == {"requestId": "r1", "results": [{"toolCallId": "c1", "output": '{"came": 4}', "isError": False}]}
    assert server.seen[2][3]["idempotency-key"] == "r1"


def test_a_translated_answer_counts_and_the_note_after_it_does_not():
    delivered = {"type": "tool-output-available", "toolCallId": "x", "output": {"status": "delivered", "delivered_text": "चार आए"}}
    sarvam, _ = connect([*says("चार आए"), delivered, {"type": "text-delta", "id": "z", "delta": "The user has seen it."}, END])
    with sarvam.agent("agent-1", None) as talk:
        assert talk.ask("कितने आए?") == "चार आए"


@pytest.mark.parametrize("last", [[{"type": "error", "errorText": "x"}], [{"type": "data-turn-limit", "data": {}}, END], says("cut off"), [END], []])
def test_an_answer_that_is_not_whole_is_none(last):
    sarvam, server = connect(last)
    with pytest.raises(SarvamUnavailable), sarvam.agent("agent-1", None) as talk:
        talk.ask("Hello")
    assert server.paths[-2:] == ["POST /v1/conversations/talk-1/stop", "DELETE /v1/conversations/talk-1"]


def test_it_does_not_go_on_for_ever():
    sarvam, server = connect(*[[WANTS, END]] * (MOST_ROUNDS + 1))
    with pytest.raises(SarvamUnavailable), sarvam.agent("agent-1", lambda *_: "{}") as talk:
        talk.ask("Hello")
    assert server.paths[-1].startswith("DELETE")


def test_no_time_left():
    sarvam, server = connect([*says("Hello"), END])
    with within(0.1), pytest.raises(SarvamUnavailable), sarvam.agent("agent-1", None) as talk:
        talk.ask("Hello")
    assert server.paths[-1].startswith("DELETE")


def test_after_three_failures_it_rests_and_the_console_stays_calm():
    sarvam, server = connect(status=500)
    for _ in range(4):
        with pytest.raises(SarvamUnavailable), sarvam.agent("agent-1", None):
            pass
    assert len(server.seen) == 3 and sarvam._health.is_resting(AGENT) and not sarvam._health.trouble()


@pytest.mark.parametrize(("key", "agent"), [("", "agent-1"), ("test-key", "")])
def test_without_a_key_or_an_agent_nothing_is_sent(key, agent):
    with pytest.raises(SarvamUnavailable), Sarvam(key).agent(agent, None):
        pass


# The script that makes the agent


def test_the_agent_only_has_our_own_tools():
    given = make_agent.SETTINGS
    assert set(given["builtin_tools"].values()) == {False} and len(given["builtin_tools"]) == 7
    assert [one["name"] for one in given["functions"]] == [*facts.TOOLS, ask.GUIDES] and all(one["description"] for one in given["functions"])


@pytest.mark.parametrize("known", ["", "agent-7"])
def test_it_is_made_once_and_brought_up_to_date(known):
    seen = []

    def server(request):
        seen.append(f"{request.method} {request.url.path}")
        return httpx.Response(200, json={"id": "agent-7"})

    client = httpx.Client(transport=httpx.MockTransport(server))
    assert make_agent.make(client, known, "Be kind.") == "agent-7"
    begins = ["PUT /v1/agents/agent-7/instructions", "PATCH /v1/agents/agent-7/settings"] if known else ["POST /v2/agents"]
    assert seen == [*begins, "POST /v2/agents/agent-7/versions", "POST /v2/agents/agent-7/deploy"]


@pytest.mark.parametrize(
    ("before", "after"),
    [("", "COWORK_AGENT_ID=a\n"), ("KEY=x", "KEY=x\nCOWORK_AGENT_ID=a\n"), ("COWORK_AGENT_ID=\nKEY=x\n", "COWORK_AGENT_ID=a\nKEY=x\n")],
)
def test_the_id_goes_into_the_settings_file(tmp_path, before, after):
    file = tmp_path / ".env"
    file.write_text(before)
    make_agent.keep("a", file)
    assert file.read_text() == after


@pytest.fixture
def at_sarvam(monkeypatch, tmp_path):
    """The command as someone runs it, with a stand-in for the server and a settings file of its own."""
    seen, real, keep = [], httpx.Client, make_agent.keep

    def run(status=200, key="test-key", known=""):
        def server(request):
            seen.append(request)
            return httpx.Response(status, json={"id": "agent-7"} if status == 200 else {"error": "no such model"})

        monkeypatch.setattr(make_agent, "Settings", lambda: SimpleNamespace(sarvam_api_key=SecretStr(key), cowork_agent_id=known))
        monkeypatch.setattr(httpx, "Client", lambda **given: real(transport=httpx.MockTransport(server), **given))
        monkeypatch.setattr(make_agent, "keep", lambda agent_id: keep(agent_id, tmp_path / ".env"))
        make_agent.main()

    run.seen, run.file = seen, tmp_path / ".env"
    return run


def test_the_command_makes_the_agent_and_keeps_its_id(at_sarvam, capsys):
    at_sarvam()
    assert at_sarvam.file.read_text() == "COWORK_AGENT_ID=agent-7\n" and "The agent is live" in capsys.readouterr().out
    assert {request.headers["authorization"] for request in at_sarvam.seen} == {"Bearer test-key"}
    made = json.loads(at_sarvam.seen[0].content)
    assert made["name"] == make_agent.NAME and made["instructions"] == make_agent.INSTRUCTIONS.read_text("utf-8")


def test_the_command_leaves_a_known_id_alone(at_sarvam):
    at_sarvam(known="agent-7")
    assert len(at_sarvam.seen) == 4 and not at_sarvam.file.exists()


@pytest.mark.parametrize(("given", "says", "asked"), [({"key": ""}, "Set SARVAM_API_KEY", 0), ({"status": 422}, "Sarvam said 422.*no such model", 1)])
def test_the_command_says_what_is_wrong_and_keeps_nothing(at_sarvam, given, says, asked):
    with pytest.raises(SystemExit, match=says):
        at_sarvam(**given)
    assert len(at_sarvam.seen) == asked and not at_sarvam.file.exists()


def test_the_instructions_name_only_pages_that_exist():
    words = make_agent.INSTRUCTIONS.read_text("utf-8")
    named = set(re.findall(r"(?<![\w.])/[a-z-]+(?:/[a-z]+)?", words))
    assert named == set(ask.PAGES) - {"/search", "/summary", "/gear", "/voice", "/changes", "/print/week", "/khabar"} and Path("app/ask.py").exists()
