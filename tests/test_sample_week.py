from app import morning
from app.models import MorningSummary
from app.sample_week import fill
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
