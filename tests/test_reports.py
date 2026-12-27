import re
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlmodel import select

from app.models import DailyReport, Report
from app.report_lines import checked, numbers_said, read
from app.samples import REPORT
from app.sarvam import SarvamUnavailable
from app.topics import DailyReportShape
from tests.conftest import FRIDAY, PIN, sign_in_as

RECORD = {
    "summary": "तीसरी मंज़िल पर 200 ईंटें लगीं", "summary_en": "200 bricks were laid on the third floor",
    "work": [{"work_en": "Brick laying", "place_en": "Third floor", "quantity": 200, "unit_en": "bricks"}],
    "people": [{"trade_en": "Mason", "count": 2}, {"trade_en": "Helper", "count": 3}],
    "blocked_by_en": ["No cement"], "urgent_en": "",
}
SAID = "तीसरी मंज़िल पर 200 ईंटें लगीं। दो मिस्त्री और तीन हेल्पर आए। सीमेंट नहीं है।"


def work(work_en, said, place_en="", place_said="", quantity=0, unit_en="", quantity_said=""):
    return dict(work_en=work_en, said=said, place_en=place_en, place_said=place_said, quantity=quantity, unit_en=unit_en, quantity_said=quantity_said)


def came(trade_en, count, said):
    return dict(trade_en=trade_en, count=count, said=said)


def heard(work=(), people=(), blocked_by=(), urgent=("", "")):
    """What the model answers: every line with the words it quotes."""
    stuck = [{"en": en, "said": said} for en, said in blocked_by]
    return {"work": list(work), "people": list(people), "blocked_by": stuck, "urgent_en": urgent[0], "urgent_said": urgent[1]}


BRICKS = work("Brick laying", "200 ईंटें लगीं", "Third floor", "तीसरी मंज़िल पर", 200, "bricks", "200 ईंटें")
TEAM = [came("Mason", 2, "दो मिस्त्री"), came("Helper", 3, "तीन हेल्पर")]
HEARD = heard([BRICKS], TEAM, [("No cement", "सीमेंट नहीं है")])


def report_of(said, *answers):
    """The record after each recording, with one answer of the model for each."""
    record, said = None, [said] if isinstance(said, str) else said
    for turn, answer in enumerate(answers):
        record = checked(DailyReportShape(**answer), said[: turn + 1], record)
    return record


def lines(record):
    return [(line["work_en"], line["place_en"], line["quantity"]) for line in record["work"]]


def people(record):
    return {line["trade_en"]: line["count"] for line in record["people"]}


@pytest.fixture
def speak(client, sarvam):
    def send(said=SAID, record=HEARD, turn_id=None, draft_id=None, again=None):
        sarvam.script, sarvam.records = {"said": said}, [record, again or heard()]
        data = {"turn_id": turn_id or str(uuid4())} | ({"draft_id": draft_id} if draft_id else {})
        audio = {"audio": ("speech", b"sound", "audio/webm")}
        return client.post("/reports/drafts", data=data, files=audio)

    return send


def draft_of(page):
    return re.search(r'name="draft_id" value="([\w-]+)"', page)[1]


def saved(db):
    db.expire_all()
    return db.exec(select(DailyReport).where(DailyReport.saved_at.is_not(None))).all()


def test_report_is_saved_only_after_the_check(client, db, speak):
    page = speak().text
    assert "Brick laying" in page and "200 bricks" in page and "सेव दबाइए" in page
    assert saved(db) == []
    assert "No daily report yet" in client.get("/reports").text
    page = client.post(f"/reports/{draft_of(page)}").text
    [report] = saved(db)
    assert report.people == 5
    assert "Brick laying, Third floor, 200 bricks. Mason: 2, Helper: 3. No cement." in page and SAID in page
    assert "counts 5 people. The attendance register has 0" in page


def test_speaking_again_corrects_the_same_draft(client, db, sarvam, speak):
    draft_id = draft_of(speak().text)
    page = speak("राजमिस्त्री चार थे", heard(people=[came("Mason", 4, "राजमिस्त्री चार थे")]), draft_id=draft_id).text
    assert draft_of(page) == draft_id and "Mason: 4" in page and "200 bricks" in page and "Helper: 3" in page
    assert sarvam.said_to_extract == "राजमिस्त्री चार थे"
    client.post(f"/reports/{draft_id}")
    [report] = saved(db)
    assert report.people == 7
    assert report.record["summary"] == f"{SAID} राजमिस्त्री चार थे"


def test_resent_recording_is_heard_once(sarvam, speak):
    turn_id = str(uuid4())
    draft_id = draft_of(speak(turn_id=turn_id).text)
    sarvam.calls.clear()
    speak(turn_id=turn_id, draft_id=draft_id)
    speak(turn_id=turn_id)
    assert "dictate" not in sarvam.calls


def test_silence_and_failure_save_nothing(db, sarvam, speak):
    assert "could not hear" in speak("").text
    sarvam.fail_on = {"dictate"}
    assert speak().status_code == 503
    assert db.exec(select(DailyReport)).all() == []


def test_urgent_news_is_on_the_front_page(client, speak):
    page = speak(f"{SAID} क्रेन आज ठीक करो।", HEARD | {"urgent_en": "Repair the crane today", "urgent_said": "क्रेन आज ठीक करो"}).text
    client.post(f"/reports/{draft_of(page)}")
    assert "Repair the crane today" in client.get("/").text


def test_a_second_urgent_matter_is_added_and_the_same_one_is_replaced(client, speak):
    page = speak("कल सीमेंट भेजो।", heard(urgent=("Send cement tomorrow", "कल सीमेंट भेजो"))).text
    page = speak("क्रेन आज ठीक करो", heard(urgent=("Repair the crane today", "क्रेन आज ठीक करो")), draft_id=draft_of(page)).text
    assert "Send cement tomorrow" in page and "Repair the crane today" in page and "into no line" not in page
    page = speak("सीमेंट आज भेजो", heard(urgent=("Send cement today", "सीमेंट आज भेजो")), draft_id=draft_of(page)).text
    assert "Send cement today" in page and "Repair the crane today" in page and "Send cement tomorrow" not in page


def test_an_urgent_matter_without_a_material_can_be_corrected():
    said = ["Repair the crane today.", "Not today, repair the crane tomorrow.", "Repair the lift today."]
    lines_en = ("Repair the crane today", "Repair the crane tomorrow", "Repair the lift today")
    answers = [heard(urgent=(line, words.strip("."))) for line, words in zip(lines_en, ("Repair the crane today", "repair the crane tomorrow", "Repair the lift today"), strict=True)]
    assert report_of(said[:2], *answers[:2])["urgent_en"] == "Repair the crane tomorrow"
    record = report_of(said, *answers)
    assert record["urgent_en"].splitlines() == ["Repair the crane tomorrow.", "Repair the lift today"]
    assert "crane today" not in record["told"]


def test_the_page_says_that_a_new_number_replaces_the_old_one(client):
    assert "A new number replaces the old one, so say the total." in client.get("/reports/new").text


def test_day_filter_and_export(client, speak):
    client.post(f"/reports/{draft_of(speak().text)}")
    assert "Brick laying, Third floor, 200 bricks" in client.get("/reports?day=2026-12-25").text
    assert "No report was saved for this day" in client.get("/reports?day=2026-12-24").text
    text = client.get("/reports/export.csv").text
    assert "2026-12-25,Brick laying,Third floor,200,bricks,5,No cement" in text


def test_guests_cannot_report(client, speak):
    sign_in_as(client, PIN)
    assert client.get("/reports").status_code == 200
    assert client.get("/reports/new").status_code == 403
    assert speak().status_code == 403


def test_progress_of_an_older_day_is_found_among_many(client, db):
    day = FRIDAY - timedelta(days=3)
    for number in range(40):
        db.add(
            Report(
                draft_id=str(number), worker_id=1, topic="work_update", routed_to="supervisor", status="noted",
                said="", summary_en=f"Wall {number}", created_at=FRIDAY if number else day,
            )
        )
    db.commit()
    assert "Wall 0" in client.get(f"/reports?day={day.date()}").text


def test_a_line_that_nobody_said_is_not_shown(client, db, speak):
    """What the model really wrote for these words: the work a second time as one day, the people as work, and a stop."""
    invented = [
        work("Brick laying", "", "Third floor", "तीसरी मंज़िल पर", 1, "day", ""), work("Masonry", "दो मिस्त्री और तीन हेल्पर आए", "Third floor", "", 2, "masons", "दो मिस्त्री"),
        work("Plaster", "200 ईंटें लगीं", "Third floor", "तीसरी मंज़िल पर"), work("Painting", "पहली मंज़िल पर पेंट हुआ", "First floor", "पहली मंज़िल"),
    ]
    page = speak(record=heard([BRICKS, *invented], [*TEAM, came("Carpenter", 1, "एक बढ़ई")], [("No cement", "सीमेंट नहीं है"), ("Work has stopped", "काम रुका है")])).text
    assert page.count("Brick laying") == 1 and "200 bricks" in page and "Mason: 2" in page and "Helper: 3" in page and "No cement" in page
    for nobody_said in ("day", "Masonry", "Plaster", "Painting", "First floor", "Carpenter", "has stopped", "into no line"):
        assert nobody_said not in page.split('class="grid', 1)[1]
    client.post(f"/reports/{draft_of(page)}")
    assert [line["work_en"] for line in saved(db)[0].record["work"]] == ["Brick laying"]


@pytest.mark.parametrize(
    ("said", "answer", "work_lines", "who", "stuck"),
    [
        (
            "இன்று முதல் மாடியில் 200 செங்கல் வைத்தோம். மூன்று மேஸ்திரி வந்தார்கள். மணல் குறைவாக இருக்கிறது.",
            heard(
                [work("Brick work", "200 செங்கல் வைத்தோம்", "First floor", "முதல் மாடி", 200, "bricks", "200 செங்கல்"), work("Brick work", "மூன்று மேஸ்திரி வந்தார்கள்"), work("Wiring", "வயரிங் நடந்தது", "Third floor", "மூன்றாவது மாடியில்")],
                [came("Mason", 3, "மூன்று மேஸ்திரி"), came("Helper", 4, "மூன்று மேஸ்திரி")], [("Sand is low", "மணல் குறைவாக இருக்கிறது"), ("Cement is low", "மணல் குறைவாக இருக்கிறது")],
            ),
            [("Brick work", "First floor", 200)], {"Mason": 3}, ["Sand is low", "மணல் குறைவாக இருக்கிறது"],
        ),
        (
            "আজ দোতলায় প্লাস্টার হয়েছে। দুজন মিস্ত্রি আর ছয়জন হেল্পার এসেছিল।",
            heard([work("Plaster", "দোতলায় প্লাস্টার হয়েছে", "Third floor", "দোতলায়", 1, "day", "আজ")], [came("Mason", 2, "দুজন মিস্ত্রি"), came("Helper", 6, "ছয়জন হেল্পার")]),
            [("Plaster", "", 0)], {"Mason": 2, "Helper": 6}, [],
        ),
        (
            "आज चौथ्या मजल्यावर विटांचं काम केलं, साडेचारशे विटा लागल्या. वाळू संपली आहे.",
            heard([work("Brick work", "विटांचं काम केलं", "Fourth floor", "चौथ्या मजल्यावर", 450, "bricks", "साडेचारशे विटा")], blocked_by=[("Sand is running low", "वाळू संपली आहे")]),
            [("Brick work", "Fourth floor", 450)], {}, ["वाळू संपली आहे"],
        ),
    ],
)
def test_only_what_has_its_words_stays_in_other_languages(said, answer, work_lines, who, stuck):
    record = report_of(said, answer)
    assert (lines(record), people(record), record["blocked_by_en"]) == (work_lines, who, stuck)


def test_an_amount_goes_to_the_work_it_was_said_with():
    said = "दूसरी मंज़िल पर गिलावा हुआ और नीचे फर्श लगा, 40 वर्ग मीटर"
    record = report_of(said, heard([work("Plaster", "गिलावा हुआ", quantity=40, unit_en="square metres", quantity_said="40 वर्ग मीटर"), work("Flooring", "नीचे फर्श लगा")]))
    assert lines(record) == [("Plaster", "", 0), ("Flooring", "", 40)]


@pytest.mark.parametrize(
    ("said", "amount", "unit", "shown"),
    [
        ("पहली मंज़िल पर 200 स्क्वेयर फ़ुट टाइल लगाई", "200 स्क्वेयर फ़ुट", "square metres", ""),
        ("पहली मंज़िल पर 200 स्क्वेयर फ़ुट टाइल लगाई", "200 स्क्वेयर फ़ुट", "square feet", "square feet"),
        ("முதல் மாடியில் 200 சதுர அடி டைல் போட்டோம்", "200 சதுர அடி", "square metres", ""),
        ("200 ചാക്ക് സിമന്റ് ടൈൽ പണിക്ക്", "200 ചാക്ക്", "bags", "bags"),
    ],
)
def test_another_unit_than_said_is_left_out(said, amount, unit, shown):
    [line] = report_of(said, heard([work("Tiling", said, quantity=200, unit_en=unit, quantity_said=amount)]))["work"]
    assert (line["quantity"], line["unit_en"]) == (200, shown)


def test_a_floor_that_is_quoted_wrong_is_found_beside_the_work():
    quoted = [work("Brick laying", "तीसरी मंज़िल पर 200 ईंटें लगीं", floor, "तिसरी मंजल") for floor in ("Third floor", "Second floor")]
    assert [lines(report_of(SAID, heard([one])))[0][1] for one in quoted] == ["Third floor", ""]


def test_what_is_missing_is_no_work():
    said = f"{SAID} कल सुबह तक चाहिए"
    answer = heard([BRICKS, work("Supplies", "सीमेंट नहीं है। कल सुबह तक चाहिए")], TEAM, [("No cement", "सीमेंट नहीं है")], ("Cement is needed by tomorrow", "कल सुबह तक चाहिए"))
    assert lines(report_of(said, answer)) == [("Brick laying", "Third floor", 200)]


def test_a_total_is_not_counted_again():
    team = [came("People", 8, "eight people"), came("Plumber", 2, "two plumbers"), came("Helper", 6, "six helpers")]
    assert people(report_of("Today eight people came, two plumbers and six helpers.", heard(people=team))) == {"Plumber": 2, "Helper": 6}


def test_each_trade_has_the_number_next_to_it():
    whole = "दो मिस्त्री और तीन हेल्पर आए"
    assert people(report_of(SAID, heard(people=[came("Mason", 3, whole), came("Helper", 3, whole)]))) == {"Helper": 3}


FIRST = "तीसरी मंज़िल पर ईंट का काम हुआ, तीन सौ ईंटें लगीं। छह मिस्त्री और चार हेल्पर आए।"
FIRST_HEARD = heard(
    [work("Brick work", "ईंट का काम हुआ", "Third floor", "तीसरी मंज़िल पर", 300, "bricks", "तीन सौ ईंटें लगीं")], [came("Mason", 6, "छह मिस्त्री"), came("Helper", 4, "चार हेल्पर")]
)


@pytest.mark.parametrize(
    ("later", "answer", "work_lines", "who"),
    [
        # The model often finds nothing in such short words, so plain code looks as well.
        ("नहीं, मिस्त्री छह नहीं, पाँच थे", heard(), [("Brick work", "Third floor", 300)], {"Mason": 5, "Helper": 4}),
        ("ईंटें तीन सौ नहीं, ढाई सौ थीं", heard(), [("Brick work", "Third floor", 250)], {"Mason": 6, "Helper": 4}),
        ("तीसरी नहीं, दूसरी मंज़िल पर", heard(), [("Brick work", "Second floor", 300)], {"Mason": 6, "Helper": 4}),
        ("और एक इलेक्ट्रीशियन भी था", heard(people=[came("Electrician", 1, "एक इलेक्ट्रीशियन")]), [("Brick work", "Third floor", 300)], {"Mason": 6, "Helper": 4, "Electrician": 1}),
        (
            "पहली मंज़िल पर भी सौ ईंटें लगीं", heard([work("Brick work", "सौ ईंटें लगीं", "First floor", "पहली मंज़िल पर", 100, "bricks", "सौ ईंटें")]),
            [("Brick work", "Third floor", 300), ("Brick work", "First floor", 100)], {"Mason": 6, "Helper": 4},
        ),
    ],
)
def test_later_words_put_one_line_right_and_leave_the_others(later, answer, work_lines, who):
    record = report_of([FIRST, later], FIRST_HEARD, answer)
    assert (lines(record), people(record), record["left_out"]) == (work_lines, who, [])


def test_a_new_number_is_only_taken_for_the_old_one():
    later = "मिस्त्री ने पाँच दरवाज़े लगाए"
    record = report_of([FIRST, later], FIRST_HEARD, heard())
    assert people(record) == {"Mason": 6, "Helper": 4} and record["left_out"] == [later]


def at_a_place(quantity, place, said=None, work_en="Brick laying"):
    unit_en = "tiles" if work_en == "Tiling" else "bricks"
    said = said or f"{quantity} {unit_en}"
    return work(work_en, said, place.capitalize(), place, quantity, unit_en if quantity else "", said if quantity else "")


TILES = [at_a_place(40, "block A", "Tiles in block A, 40", "Tiling"), at_a_place(60, "block B", "Tiles in block B, 60", "Tiling")]


@pytest.mark.parametrize(
    ("said", "answers", "places"),
    [
        ("200 bricks on the first floor and 300 bricks on the second floor.", [heard([at_a_place(200, "first floor"), at_a_place(300, "second floor")])], [("First floor", 200), ("Second floor", 300)]),
        (
            "Plaster is done on the first floor and on the second floor.",
            [heard([at_a_place(0, "first floor", "Plaster is done", "Plaster"), at_a_place(0, "second floor", "Plaster is done", "Plaster")])],
            [("First floor", 0), ("Second floor", 0)],
        ),
        ("Tiles in block A, 40. Tiles in block B, 60.", [heard(TILES)], [("Block a", 40), ("Block b", 60)]),
        (["Tiles in block A, 40.", "Tiles in block B, 60."], [heard([one]) for one in TILES], [("Block a", 40), ("Block b", 60)]),
        (
            ["Tiles in block A third floor, 40.", "Tiles in block B third floor, 60."],
            [heard([at_a_place(40, "block A third floor", "Tiles in block A third floor, 40", "Tiling")]), heard([at_a_place(60, "block B third floor", "Tiles in block B third floor, 60", "Tiling")])],
            [("Block a third floor", 40), ("Block b third floor", 60)],
        ),
        (
            ["300 bricks on the third floor.", "100 bricks on the first floor and 50 bricks on the third floor."],
            [heard([at_a_place(300, "third floor")]), heard([at_a_place(100, "first floor"), at_a_place(50, "third floor")])], [("Third floor", 50), ("First floor", 100)],
        ),
    ],
)
def test_the_same_work_at_two_places_is_two_lines(said, answers, places):
    record = report_of(said, *answers)
    assert [(place, quantity) for _, place, quantity in lines(record)] == places and record["left_out"] == []


def test_work_told_twice_in_one_recording_is_one_line():
    """Once with its amount and once with its floor."""
    said = "300 bricks laid. The brick work is on the third floor."
    record = report_of(said, heard([work("Brick laying", "300 bricks laid", quantity=300, unit_en="bricks", quantity_said="300 bricks"), work("Brick work", "The brick work", "Third floor", "third floor")]))
    assert lines(record) == [("Brick laying", "Third floor", 300)]


def test_a_second_look_adds_the_other_floor():
    answers = [heard([at_a_place(200, "first floor")]), heard([at_a_place(300, "second floor")])]
    record = read(lambda _: DailyReportShape(**answers.pop(0)), ["200 bricks on the first floor. Then 300 bricks on the second floor."])
    assert lines(record) == [("Brick laying", "First floor", 200), ("Brick laying", "Second floor", 300)]


def test_a_block_that_was_wrong_is_put_right():
    record = report_of(["Tiles in block A, 40.", "Not in block A, the tiles are in block B."], heard(TILES[:1]), heard([at_a_place(0, "block B", "tiles", "Tiling")]))
    assert lines(record) == [("Tiling", "Block b", 40)]


def test_a_wrong_floor_is_put_right_beside_other_work_on_that_floor():
    said = ["300 bricks on the third floor.", "The bricks were on the second floor, not on the third floor. Plaster is done on the third floor."]
    plaster = work("Plaster", "Plaster is done", "Third floor", "third floor")
    record = report_of(said, heard([at_a_place(300, "third floor")]), heard([at_a_place(0, "second floor"), plaster]))
    assert lines(record) == [("Brick laying", "Second floor", 300), ("Plaster", "Third floor", 0)]


def test_a_place_said_with_other_small_words_is_put_right():
    said = ["बालकनी में 40 टाइल लगी।", "बालकनी नहीं, टाइल छत पर लगी।"]
    first = work("Tiling", "टाइल लगी", "Balcony", "बालकनी में", quantity=40, unit_en="tiles", quantity_said="40 टाइल")
    assert lines(report_of(said, heard([first]), heard([work("Tiling", "टाइल", "Roof", "छत पर")]))) == [("Tiling", "Roof", 40)]


def test_what_stands_in_no_line_is_shown(speak):
    page = speak(f"{SAID} लिफ्ट वाला आदमी आज नहीं आया।").text
    assert "I put this into no line of the report" in page and ">लिफ्ट वाला आदमी आज नहीं आया</p>" in page
    assert "into no line" not in speak().text


def test_the_model_looks_a_second_time_at_what_it_read_over():
    asked, answers = [], [heard([BRICKS]), heard(people=TEAM, blocked_by=[("No cement", "सीमेंट नहीं है")])]

    def ask(words):
        asked.append(words)
        if not answers:
            raise SarvamUnavailable("chat")
        return DailyReportShape(**answers.pop(0))

    record = read(ask, [SAID])
    assert asked == [SAID, "दो मिस्त्री और तीन हेल्पर आए। सीमेंट नहीं है"]
    assert (lines(record), people(record), record["blocked_by_en"]) == ([("Brick laying", "Third floor", 200)], {"Mason": 2, "Helper": 3}, ["No cement"])
    answers.append(heard([BRICKS]))
    assert lines(read(ask, [SAID])) == [("Brick laying", "Third floor", 200)]


def test_the_ready_example_shows_only_what_its_words_say():
    record = report_of(REPORT["said"], REPORT["record"])
    assert (lines(record), people(record)) == ([("Brick work", "Third floor", 300)], {"Mason": 6, "Helper": 4})
    assert record["blocked_by_en"] == ["Cement is running low"] and record["urgent_en"] == "Cement is needed by tomorrow morning"
    assert record["summary"] == REPORT["said"] and record["left_out"] == []


@pytest.mark.parametrize(
    ("words", "number"), [("ढाई सौ", 250), ("साढ़े चार मीटर", 4.5), ("सवा दो सौ", 225), ("पौने दो सौ", 175), ("साडेचारशे", 450), ("2,500 bricks", 2500), ("ছয়জন", 6), ("eighteen metres", 18), ("ముగ్గురు", 3), ("two and a half", 2.5), ("two hundred and fifty bricks", 250)]
)
def test_numbers_in_words(words, number):
    assert number in numbers_said(words)
