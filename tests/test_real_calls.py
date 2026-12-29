"""Two calls as they came from the phone line, without names and numbers, and the same cases in every language."""

from datetime import date, timedelta

import pytest
from sqlmodel import select

from app import own_words
from app.languages import LANGUAGES, say
from app.models import Alert, Attendance, Call, Change, Report, Review, Worker
from app.parts import PartShape, exact, joined
from app.site_words import (
    asks_about_pay,
    has_grown,
    is_only_a_number,
    item_named,
    language_in,
    tells_of_a_past_advance,
)
from tests.conftest import OTHER_PHONE
from tests.test_own_words import ADVANCE, FULL, LEAVE, known
from tests.test_tools import rows

HI, MR = "hi-IN", "mr-IN"
# The phone line sent the first one, and three seconds later the whole sentence.
NAILS = [
    "तर साईटवरती आम्ही आता थोडेसे खेळले पाहिजेत, मोळे पाहिजेत.",
    "साईटवरती आम्ही आता थोडेसे खिळे पाहिजेत, मुळे पाहिजेत आणि सिमेंटची पोती लागणार आहेत 5",
]
TOOK = "मला मागच्या आठवड्यामध्ये ३०० रुपये मी ॲडव्हान्स घेतलेले आहे"
PAY = [
    TOOK,
    f"{TOOK} आणि या आठवड्याचा पगार मला मिळणार आहे, तो टोटल १५०० रुपये",
    "मला मागच्या आठवड्यामध्ये ₹300 मी ॲडव्हान्स घेतलेले आणि या आठवड्याचा पगार मला मिळणार आहे टोटल ₹1500, "
    "तर मग त्या ₹300 रुपयातलं मी फक्त 100 कट करायला लावले, तर मग मला किती पगार मिळेल?",
]
PAY_IN_HINDI = [
    "मैंने पिछले हफ़्ते 300 रुपये एडवांस लिया था",
    "मैंने पिछले हफ़्ते 300 रुपये एडवांस लिया था, इस हफ़्ते की पगार 1500 है और सिर्फ़ 100 काटने हैं, कितनी पगार मिलेगी?",
]
NUMBERS = {"pay_rupees": 1500, "advance_taken_rupees": 300, "cut_now_rupees": 100}
PAST = {"wants_money_now": False, "amount_rupees": 300, "summary": "एडवांस लिया था", "summary_en": "Took an advance"}


def material(name, said, quantity=0, unit="", unit_said=""):
    return {
        "material": name, "name_said": said, "quantity": quantity, "unit": unit, "unit_said": unit_said,
        "summary": said, "summary_en": "They need to play a little",
    }


HEARD = [material("Moles", "खेळले"), material("Roots", "मोळे")]
CEMENT = material("Cement", "सिमेंट", 5, "bags", "पोती")


@pytest.fixture
def speaks(db):
    def use(language, verified=True):
        worker = db.get(Worker, 1)
        worker.language, worker.verified = language, verified
        db.add(worker)
        db.commit()

    return use


def test_a_sentence_that_grows_is_one_request_with_one_yes(tell, yes, speaks, db):
    speaks(MR)
    first = tell(NAILS[0], {"items": HEARD}, topic="material")
    assert "खिळे" not in first["say"] and "हो किंवा नाही" not in first["say"]
    whole = tell(NAILS[1], {"items": [material("Nails", "खिळे"), material("Roots", "मुळे"), CEMENT]}, topic="material")
    assert "खिळे; सिमेंट, 5 पोती" in whole["say"]
    done = yes(whole)
    assert done["next_draft_id"] == ""
    assert [(report.item, report.quantity) for report in rows(db, Report)] == [("Nails", ""), ("Cement", "5 bags")]


def test_the_english_name_comes_from_the_list_and_the_words_stay_their_own(tell, yes, db):
    words = "मोळे पाहिजेत आणि खिळे पाहिजेत"
    yes(tell(words, {"items": HEARD[::-1]}, topic="material"))
    [report] = rows(db, Report)
    assert (report.item, report.summary, report.summary_en) == ("Nails", words, "Nails needed")


def test_one_item_can_be_put_right_while_the_others_stay(tell, yes, db):
    nails, sand = material("Nails", "कील", 2, "kg", "किलो"), material("Sand", "रेत", 3, "bags", "बोरी")
    first = tell("दो किलो कील और तीन बोरी रेत चाहिए", {"items": [nails, sand]}, topic="material")
    assert "कील, 2 किलो; रेत, 3 बोरी" in first["say"]
    changed = tell("नहीं, रेत पाँच बोरी", sand | {"quantity": 5}, topic="material", does={"changes": 0.9})
    assert "रेत, 5 बोरी" in changed["say"] and "कील" not in changed["say"]
    yes(changed)
    assert [report.quantity for report in rows(db, Report)] == ["2 kg", "5 bags"]


def test_an_item_asked_for_before_is_changed_and_a_known_one_left_out(tell, yes, db):
    nails, sand = material("Nails", "कील", 2, "kg", "किलो"), material("Sand", "रेत", 3, "bags", "बोरी")
    yes(tell("कील और रेत चाहिए", {"items": [nails, sand]}, topic="material"))
    more = [nails, sand | {"quantity": 9}, CEMENT]
    draft = tell("कील, नौ बोरी रेत और सीमेंट भी", {"items": more}, topic="material", interaction="later")
    assert "कील" not in draft["say"] and "रेत, 3 बोरी की जगह रेत, 9 बोरी" in draft["say"]
    yes(draft, interaction="later")
    assert [(report.item, report.quantity) for report in rows(db, Report)] == [
        ("Nails", "2 kg"), ("Sand", "9 bags"), ("Cement", "5 bags"),
    ]


@pytest.mark.parametrize(
    ("words", "amount"), [("सीमेंट चाहिए", ""), ("एक बोरी सीमेंट चाहिए", "1 bags"), ("1 बोरी सीमेंट", "1 bags"), ("11 नंबर पर सीमेंट", "")]
)
def test_an_amount_of_one_counts_only_if_it_was_said(tell, yes, db, words, amount):
    yes(tell(words, material("Cement", "सीमेंट", 1, "bags", "बोरी"), topic="material"))
    assert [report.quantity for report in rows(db, Report)] == [amount]


def test_danger_stays_first_and_on_its_own(tell, yes, db):
    wire, nails = "तार खुला है", "कील और सीमेंट चाहिए"
    parts = [("material", "कील"), ("safety", wire), ("material", "सीमेंट चाहिए")]
    first = tell(f"{nails} और {wire}", parts=parts, danger=0.9, safety=0.9, material=0.9)
    assert wire in first["say"] and "कील" not in first["say"]
    [alert] = rows(db, Alert)
    assert alert.said == wire
    after = yes(first, {"items": [material("Nails", "कील"), CEMENT]})
    assert "कील; सिमेंट, 5 पोती" in after["say"]


@pytest.mark.parametrize(
    ("language", "sentences", "answer"),
    [(MR, PAY, "1500 मधून 100 वजा करून 1400 रुपये"), (HI, PAY_IN_HINDI, "1500 में से 100 घटाकर 1400 रुपये")],
)
def test_a_past_advance_is_one_question_with_their_own_sum(tell, yes, speaks, db, language, sentences, answer):
    speaks(language, verified=False)
    told = None
    for sentence in sentences:
        parts = [("advance", sentence.split(" आणि ")[0]), ("wages", sentence)]
        told = tell(sentence, NUMBERS, parts=parts, advance=0.9, wages=0.9)
        assert told["status"] == "done"
    assert answer in told["say"] and " 200 " in told["say"] and "मैनेजर" in told["say"].replace("मॅनेजर", "मैनेजर")
    yes()
    [held] = rows(db, Review)
    assert held.topic == "wages" and held.draft["shown"]["By their own numbers"] == "₹1,500 less ₹100 is ₹1,400"
    assert rows(db, Report) == []
    again = tell(f"{sentences[-1]} बताइए", NUMBERS, topic="wages")
    assert again["status"] == "saved" and len(rows(db, Review)) == 1


def test_a_model_that_calls_it_a_request_is_not_enough(tell, db):
    for words, record in ((TOOK, ADVANCE), ("एडवांस में से कितना कटेगा", PAST)):
        draft = tell(words, record, topic="advance", interaction=words)
        assert "2000" not in draft["say"] and "300" not in draft["say"]
        assert [note["topic"] for note in db.exec(select(Call).where(Call.id == words)).one().noted] == ["wages"]


def test_a_wish_for_money_now_is_still_a_request(tell, yes, db):
    words = "पिछले हफ़्ते 300 लिया था, अब 2000 रुपये एडवांस और चाहिए"
    yes(tell(words, ADVANCE, topic="advance"))
    [report] = rows(db, Report)
    assert (report.topic, report.amount_paise) == ("advance", 200_000)


@pytest.mark.parametrize(
    "wrong",
    [{"cut_now_rupees": 0}, {"pay_rupees": 1400}, {"cut_now_rupees": 300, "advance_taken_rupees": 100}, {"advance_taken_rupees": 999}],
)
def test_a_number_nobody_said_makes_no_sum(tell, speaks, wrong):
    speaks(HI, verified=False)
    assert tell(PAY_IN_HINDI[1], NUMBERS | wrong, topic="wages")["say"].startswith(say(HI, "wages_noted"))


def test_someone_who_is_not_approved_hears_nothing_from_the_site(tell, speaks, db):
    db.add(Attendance(worker_id=1, day=date.today(), half_days=2, earned_paise=80_000))
    speaks(HI, verified=False)
    assert tell("मेरी मज़दूरी कितनी बनी है?", topic="wages")["say"].startswith(say(HI, "wages_noted"))


def test_a_corrected_number_changes_the_open_request_and_nothing_else(tell, yes, db):
    tell("मुझे 2000 रुपये एडवांस चाहिए।", ADVANCE, topic="advance")
    draft = tell("नहीं, 3000।", ADVANCE | {"amount_rupees": 3000}, advance=0.9, wages=0.9)
    assert "3000 रुपये" in draft["say"]
    done = yes(draft)
    assert done["next_draft_id"] == "" and "कमाई" not in done["say"]
    [report] = rows(db, Report)
    assert (report.topic, report.amount_paise) == ("advance", 300_000)


def test_pay_is_told_only_when_it_was_asked_for(tell):
    assert "कमाई" in tell("मेरी मज़दूरी कितनी बनी है?", topic="wages")["say"]
    unasked = tell("वो पुराना वाला मामला देख लीजिए", topic="wages", interaction="other")
    assert "कमाई" in unasked["say"]
    unsure = tell("वो पुराना वाला मामला देख लीजिए", parts=[("wages", "वो पुराना वाला मामला देख लीजिए")], wages=0.7, interaction="third")
    assert unsure["say"].startswith(say(HI, "wages_noted"))


def test_that_a_person_looks_at_it_is_said_once_at_the_end(tool, tell, yes, db):
    known(tool)
    for words, record, topic in (("आज पूरा दिन काम किया", FULL, "attendance"), ("2000 रुपये एडवांस चाहिए", ADVANCE, "advance")):
        noted = tell(words, record, topic=topic, phone=OTHER_PHONE)
        assert say(HI, "checked_later") not in noted["say"]
    assert yes(phone=OTHER_PHONE)["say"].count(say(HI, "checked_later")) == 1


def test_nothing_waits_so_nothing_is_said_about_a_check(tell):
    assert tell("बस, इतना ही", finished=0.99)["say"] == say(HI, "goodbye", who=" Ramesh Yadav जी")


def test_the_reply_follows_the_language_of_the_last_full_sentence(tool, tell, yes, speaks, db):
    speaks(MR)
    assert "नमस्कार" in tool("caller", language_name="Hindi")["greeting"]
    draft = tell("मुझे 2000 रुपये एडवांस चाहिए।", ADVANCE, topic="advance", interaction="20261225/abc-10:00:00")
    assert say(HI, "wrote", about=say(HI, "about_advance", amount=2000)) in draft["say"]
    assert say(HI, "all_saved") in yes(draft)["say"]
    assert "आज पूरा दिन" in tool("attendance", part="full", day="today", language_name="Hindi")["say"]
    db.expire_all()
    assert db.get(Worker, 1).language == MR


@pytest.mark.parametrize(
    ("path", "fields"),
    [
        ("attendance", {"day": "today", "part": "full", "words": "आज मैंने पूरा दिन काम किया है"}),
        ("safety", {"summary": "तीसरी मंज़िल की रेलिंग टूटी है, कोई गिर सकता है", "summary_en": "Broken railing"}),
        ("material", {"material": "Cement", "summary": "मुझे सीमेंट की बोरी चाहिए"}),
    ],
)
def test_every_tool_answers_in_the_language_that_was_spoken(tool, speaks, path, fields):
    speaks(MR)
    tool("caller", language_name="Hindi")
    said = tool(path, language_name="Hindi", **fields)["say"]
    assert "लिख लिया" in said or "अलर्ट भेज दूँ" in said


def test_the_manager_is_offered_the_new_language(client, tool, tell, speaks, db):
    speaks(MR)
    assert "In the last call they spoke" not in client.get("/workers/1").text
    tell("आप क्या कर सकते हैं?", help=0.95)
    assert "In the last call they spoke Hindi" in client.get("/workers/1").text
    client.post("/workers/1/language")
    db.expire_all()
    assert db.get(Worker, 1).language == HI
    assert "Changed the language of Ramesh Yadav, ID 1001 to Hindi" in [change.what for change in rows(db, Change)]
    assert "In the last call they spoke" not in client.get("/workers/1").text


def test_another_id_from_a_known_phone_is_asked_about(tool, tell, yes, db):
    tool("caller")
    asked = tool("identity", employee_id="1002")
    assert asked["status"] == "confirm"
    assert asked["say"] == say(HI, "ask_if_other", name="Ramesh Yadav", number="1 0 0 1", other="1 0 0 2")
    done = yes(asked)
    assert (done["status"], done["say"]) == ("identified", say(HI, "for_other", other="1 0 0 2"))
    yes(tool("attendance", day="today", part="full"))
    [held] = rows(db, Review)
    assert (held.worker_id, held.reporter_id) == (2, 1)
    yes(tool("attendance", day="today", part="full"))
    assert [row.worker_id for row in rows(db, Attendance)] == [1]


def test_a_no_keeps_the_reports_for_the_owner_of_the_phone(tool, yes, db):
    asked = tool("identity", employee_id="1002")
    after = tool("confirm", draft_id=asked["draft_id"], answer="no")
    assert say(HI, "for_you") in after["say"]
    yes(tool("attendance", day="today", part="full"))
    assert [row.worker_id for row in rows(db, Attendance)] == [1]


@pytest.mark.parametrize(("words", "answer", "status"), [
    ("मैं उनकी तरफ़ से बोल रहा हूँ", {"yes": 0.9}, "done"), ("मैं तो अपना बता रहा था", {"no": 0.9}, "not_saved"), ("क्या बोला", {"unclear": 1.0}, "confirm"),
])
def test_whose_report_it_is_can_be_answered_in_any_words(tell, db, words, answer, status):
    asked = tell("मेरी आईडी 1002 है")
    assert asked["status"] == "confirm" and asked["say"] == say(HI, "ask_if_other", name="Ramesh Yadav", number="1 0 0 1", other="1 0 0 2")
    reply = tell(words, answer=answer)
    assert reply["status"] == status and rows(db, Attendance) == []
    assert (say(HI, "yes_or_no") in reply["say"]) == (status == "confirm")
    assert (say(HI, "for_other", other="1 0 0 2") in reply["say"]) == (status == "done")
    assert rows(db, Call)[0].speaks_for == (2 if status == "done" else None)


def test_without_a_clear_answer_the_report_stays_ones_own(tell, yes, db):
    tell("मेरी आईडी 1002 है")
    replies = [tell(words) for words in ("क्या बोला", "पता नहीं", "कुछ सुनाई नहीं दिया")]
    assert [reply["status"] for reply in replies] == ["confirm", "confirm", "not_saved"]
    tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    yes()
    assert [(row.worker_id, row.reported_by) for row in rows(db, Attendance)] == [(1, None)]


def test_the_id_can_also_come_in_their_own_words(tell):
    assert tell("मेरी आईडी 1002 है")["say"].endswith("हाँ या नहीं बोलिए।")
    assert tell("मेरी आईडी 1001 है", interaction="other")["status"] == "ask"


def test_a_danger_for_someone_else_is_shown_the_same_everywhere(client, tool, yes, db):
    wire = {"summary": "रेलिंग टूटी है", "summary_en": "The railing is broken"}
    yes(tool("safety", for_another_worker="true", for_employee_id="1002", **wire))
    [alert], [report] = rows(db, Alert), rows(db, Report)
    assert (alert.worker_id, alert.about_id, report.reported_by, report.worker_id) == (1, 2, 1, 2)
    both = f"{db.get(Worker, 1).label}, for {db.get(Worker, 2).label}"
    assert client.get("/").text.count(both) == 3
    assert both in client.get("/live").text
    issues = client.get("/issues").text
    assert "Ramesh Yadav, ID 1001</a>" in issues and f"for {db.get(Worker, 2).label}" in issues


def test_an_issue_that_never_was_one_is_taken_off_the_list(client, tell, yes, db):
    yes(tell("वो पुराना वाला मामला", parts=[("wages", "वो पुराना वाला मामला")], wages=0.7))
    [report] = rows(db, Report)
    client.post(f"/issues/{report.id}/mistake")
    db.expire_all()
    assert db.get(Report, report.id).status == "cancelled"
    assert rows(db, Change)[-1].what.startswith("Cancelled for Ramesh Yadav, ID 1001")
    assert client.post(f"/issues/{report.id}/mistake").status_code == 404


def test_a_danger_is_never_taken_off_as_a_mistake(client, tool, yes, db):
    yes(tool("safety", summary="तार खुला है", summary_en="Open wire"))
    assert client.post(f"/issues/{rows(db, Report)[0].id}/mistake").status_code == 404


def test_an_unusual_daily_wage_has_to_be_ticked(client, db):
    given = {"name": "Ramesh Yadav", "language": HI, "daily_wage": "17000", "overtime_hour": "100", "verified": "true"}
    asked = client.post("/workers/1", data=given)
    assert asked.status_code == 422 and "₹17,000 for one day is unusual" in asked.text and "wage_is_right" in asked.text
    client.post("/workers/1", data=given | {"wage_is_right": "true"})
    db.expire_all()
    assert db.get(Worker, 1).daily_wage_paise == 1_700_000
    assert "A daily wage of ₹17,000 is unusual" in client.get("/workers/1").text


def test_a_sentence_much_later_is_a_new_one(tell, monkeypatch):
    tell("कील चाहिए दो किलो", material("Nails", "कील", 2, "kg", "किलो"), topic="material")
    monkeypatch.setattr(own_words, "STILL_SPEAKING", timedelta(0))
    after = tell("कील चाहिए दो किलो और छुट्टी", LEAVE, parts=[("leave", "छुट्टी")], leave=0.9)
    assert "लिख लिया: 26 दिसंबर की छुट्टी।" in after["say"] and "यह भी कहा: कील" in after["say"]


def test_parts_are_cut_out_of_what_was_said():
    said = "साईटवर खिळे पाहिजेत, आणि सिमेंटची पोती 5 उद्या"
    assert exact("खिळे पाहिजेत", said) == "खिळे पाहिजेत"
    assert exact("सिमेंटची पोती 5 पाहिजेत", said) == "सिमेंटची पोती 5, पाहिजेत"
    assert exact("खेळायला पाहिजेत", said) is None


def test_words_about_one_kind_become_one_part():
    parts = [PartShape(words=words, topic=topic, for_other=False) for topic, words in
             [("material", "कील"), ("advance", "300 एडवांस लिया था"), ("material", "रेत"), ("wages", "कितनी पगार मिलेगी")]]
    assert [(part.topic, part.words) for part in joined(parts)] == [
        ("material", "कील, रेत"), ("wages", "300 एडवांस लिया था, कितनी पगार मिलेगी"),
    ]


@pytest.mark.parametrize("words, is_past", [
    ("पिछले हफ़्ते 1000 एडवांस लिया था, अब 2000 और दे दीजिये", False),
    ("पिछले हफ़्ते 1000 एडवांस लिया था, 2000 और दे देना", False),
    ("पिछले हफ़्ते 1000 एडवांस लिया था, अब 2000 एडवांस मिल जाएगा?", False),
    ("पिछले हफ़्ते 1000 एडवांस लिया था, अब 2000 और मिल सकता है क्या", False),
    ("I took 1000 last week, can I get 2000 more?", False),
    ("I took 1000 last week, could I have 2000 more please", False),
    ("मैंने पिछले हफ़्ते 300 एडवांस लिया था", True),
    ("300 एडवांस लिया था, अब कितना मिलेगा", True),
    ("I took 300 last week, how much could it be now", True),
])
def test_an_advance_from_before_does_not_hide_a_new_request(words, is_past):
    assert tells_of_a_past_advance(words) is is_past


def test_site_material_is_never_a_tool():
    parts = [PartShape(words=words, topic="tools", for_other=False) for words in ("खिळे पाहिजेत", "एक ड्रिल पाहिजे", "ड्रिल खराब आहे")]
    assert [part.topic for part in joined(parts)] == ["material", "tools"]


def test_a_name_is_read_back_without_its_ending(tell):
    cement = CEMENT | {"name_said": "सिमेंटची"}
    assert "सिमेंट, 5 पोती" in tell("सिमेंटची पोती 5 पाहिजेत", {"items": [cement]}, topic="material")["say"]


TOLD = {
    "hi-IN": ("300 रुपये एडवांस लिया था", "300 रुपये एडवांस चाहिए", "मेरी मज़दूरी कितनी है", "नहीं, 3000 रुपये", "आज मैंने पूरा दिन काम किया है"),
    "mr-IN": ("300 रुपये ॲडव्हान्स घेतले होते", "300 रुपये ॲडव्हान्स पाहिजे", "माझा पगार किती झाला", "नाही, 3000 रुपये", "मी आज पूर्ण दिवस काम केले आहे"),
    "bn-IN": ("300 টাকা অগ্রিম নিয়েছি", "300 টাকা অগ্রিম চাই", "আমার মজুরি কত হয়েছে", "না, 3000 টাকা", "আজ পুরো দিন কাজ করেছি"),
    "od-IN": ("300 ଟଙ୍କା ଅଗ୍ରୀମ ନେଇଛି", "300 ଟଙ୍କା ଅଗ୍ରୀମ ଦରକାର", "ମୋର ମଜୁରୀ କେତେ", "ନା, 3000 ଟଙ୍କା", "ଆଜି ପୂରା ଦିନ କାମ କଲି"),
    "ta-IN": ("300 ரூபாய் முன்பணம் வாங்கினேன்", "300 ரூபாய் முன்பணம் வேண்டும்", "என் கூலி எவ்வளவு", "இல்லை, 3000 ரூபாய்", "இன்று முழு நாள் வேலை செய்தேன்"),
    "te-IN": ("300 రూపాయలు అడ్వాన్స్ తీసుకున్నాను", "300 రూపాయలు అడ్వాన్స్ కావాలి", "నా కూలి ఎంత", "కాదు, 3000 రూపాయలు", "ఈ రోజు పూర్తి రోజు పని చేశాను"),
    "kn-IN": ("300 ರೂಪಾಯಿ ಮುಂಗಡ ತೆಗೆದುಕೊಂಡಿದ್ದೆ", "300 ರೂಪಾಯಿ ಮುಂಗಡ ಬೇಕು", "ನನ್ನ ಕೂಲಿ ಎಷ್ಟು", "ಇಲ್ಲ, 3000 ರೂಪಾಯಿ", "ಇಂದು ಪೂರ್ತಿ ದಿನ ಕೆಲಸ ಮಾಡಿದೆ"),
    "pa-IN": ("300 ਰੁਪਏ ਐਡਵਾਂਸ ਲਿਆ ਸੀ", "300 ਰੁਪਏ ਐਡਵਾਂਸ ਚਾਹੀਦਾ ਹੈ", "ਮੇਰੀ ਮਜ਼ਦੂਰੀ ਕਿੰਨੀ ਹੈ", "ਨਹੀਂ, 3000 ਰੁਪਏ", "ਅੱਜ ਪੂਰਾ ਦਿਨ ਕੰਮ ਕੀਤਾ"),
    "gu-IN": ("300 રૂપિયા એડવાન્સ લીધા હતા", "300 રૂપિયા એડવાન્સ જોઈએ છે", "મારી મજૂરી કેટલી થઈ", "ના, 3000 રૂપિયા", "આજે આખો દિવસ કામ કર્યું"),
    "ml-IN": ("300 രൂപ അഡ്വാൻസ് വാങ്ങിയിരുന്നു", "300 രൂപ അഡ്വാൻസ് വേണം", "എന്റെ കൂലി എത്ര", "അല്ല, 3000 രൂപ", "ഇന്ന് മുഴുവൻ ദിവസം ജോലി ചെയ്തു"),
    "en-IN": ("I took 300 rupees advance", "I need 300 rupees advance", "how much is my wage", "No, 3000 rupees", "I have worked the full day today"),
}


@pytest.mark.parametrize("language", LANGUAGES)
def test_plain_code_hears_the_same_in_every_language(language):
    took, wants, pay, number, day = TOLD[language]
    assert tells_of_a_past_advance(took) and not tells_of_a_past_advance(wants)
    assert asks_about_pay(pay) and not asks_about_pay(number)
    assert is_only_a_number(number) and not is_only_a_number(wants) and not is_only_a_number(day)
    before = MR if language == HI else HI
    assert language_in(day, before) == language and language_in(number.split(",")[0], before) == before
    assert has_grown(day, f"{day}, {pay}") and not has_grown(wants, wants.replace("300", "500"))


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_same_rules_hold_in_every_language(tell, yes, speaks, db, language):
    speaks(language, verified=False)
    took, wants, pay, number, _ = TOLD[language]
    whole = f"{took}, 1500, 100, {pay}"
    tell(took, PAST, topic="advance")
    told = tell(whole, NUMBERS, parts=[("advance", took), ("wages", pay)], advance=0.9, wages=0.9)
    assert "300" not in told["say"]
    yes()
    assert [held.topic for held in rows(db, Review)] == ["wages"]
    noted = tell(wants, ADVANCE | {"amount_rupees": 300}, topic="advance")
    assert say(language, "wrote", about=say(language, "about_advance", amount=300)) in noted["say"]
    changed = tell(number, ADVANCE | {"amount_rupees": 3000}, wages=0.9)
    assert say(language, "now_it_is", about=say(language, "about_advance", amount=3000)).lower() in changed["say"].lower()
    yes()
    assert [held.topic for held in rows(db, Review)] == ["wages", "advance"]


def test_the_names_on_the_list():
    assert {item_named(word) for word in ("खिळे", "मोळे", "कील", "खेळले")} == {"Nails"}
    assert item_named("सळई") == item_named("सलाई") == item_named("सरिया") == "Steel bars"
    assert item_named("पाइप") == ""


@pytest.mark.parametrize("said", ["हाँ जी, बिल्कुल सही है", "হ্যাঁ, ঠিক আছে, লিখে নিন", "Yes, all of that is correct"])
def test_a_long_yes_is_only_a_yes(call, said):
    """The scores that the real model gave: a long yes sounds a little like news about the day."""
    phone = call()
    phone.speak("आज पूरा दिन काम किया", FULL, attendance=0.97)
    phone.that_is_all()
    phone.speak(said, answer={"yes": 0.97}, attendance=0.8, beside_yes=0.16)
    assert phone.state == "ended"


def test_a_yes_with_one_more_thing_is_heard_out(call):
    phone = call()
    phone.speak("आज पूरा दिन काम किया", FULL, attendance=0.97)
    phone.that_is_all()
    phone.speak("हाँ सही है, और कल की छुट्टी भी लिख दो", LEAVE, answer={"yes": 0.92}, leave=0.92, beside_yes=0.92)
    assert phone.state != "ended"
