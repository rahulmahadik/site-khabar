from app import alarms, morning
from app.models import MorningSummary
from app.sample_week import fill
from app.tour import STEPS
from tests.conftest import FRIDAY


def test_sample_week_fills_every_page(client, db):
    fill(db, FRIDAY)
    expected = {
        "/": "2 of 8",
        "/summary": "On 24 December, 8 of 8 workers came",
        "/reports": "The second floor water line is finished",
        "/attendance?day=2026-12-24": "Present 8",
        "/requests": "₹2,000 advance",
        "/issues": "Also reported by</span> <span>Imran Ali, ID 1003",
        "/review": "The register says full day",
        "/visitors": "had to wait an hour at the gate",
        "/stock": ">Low</span>",
        "/gear": "5 without",
        "/calls": "Ganesh Pawar",
        "/workers/1": "₹1,500",
        "/announcements": "Heard by 2 of 8",
        "/settings/supervisors": "Turn on</button>",
        "/requests?show=approved": "Approved by Anita Rao, manager",
        "/attendance/3/edit?day=2026-12-24": "by Meera Nair, supervisor",
        "/changes": "Meera Nair, supervisor",
    }
    for path, text in expected.items():
        assert text in client.get(path).text, path


def test_the_sample_week_can_be_added_after_the_app_was_started(client, db):
    facts = morning.gather(db, FRIDAY.date())
    db.add(MorningSummary(day=FRIDAY.date(), facts=facts, text=morning.plain_text(facts)))
    db.commit()
    assert "0 of 8 workers came" in client.get("/summary").text
    fill(db, FRIDAY)
    assert "On 24 December, 8 of 8 workers came" in client.get("/summary").text


def test_sample_summary_names_cement_once(client, db):
    fill(db, FRIDAY)
    page = client.get("/").text
    summary = page.split('id="summary-text"')[1].split("</p>")[0]
    assert summary.lower().count("cement") == 1
    assert "Cement is running low, 15 bags left" in summary


def test_the_broken_railing_is_one_story(client, db):
    """Two workers told of it. The danger box, the list below it and the tour say the same."""
    fill(db, FRIDAY)
    words = "The railing on the third floor is broken"
    [told] = alarms.open_dangers(db)
    assert {alert.worker_id for alert in told} == {1, 3} and max(alert.created_at for alert in told) - min(alert.created_at for alert in told) <= alarms.SAME_WITHIN
    box, needs = client.get("/").text.split('id="alerts"')[1].split('id="needs"')
    assert words in box and "2 people said it" in box and words in needs
    assert STEPS[0][0] == "/today" and words.lower() in STEPS[0][1].lower() and STEPS[0][1].startswith("Two workers")
    client.post(f"/issues/alerts/{told[0].id}", data={"decision": "false_alarm"})
    assert words not in client.get("/").text.split('id="needs"')[1].split("</section>")[0]
