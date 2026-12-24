from app.sample_week import fill
from tests.conftest import FRIDAY


def test_sample_week_fills_every_page(client, db):
    fill(db, FRIDAY)
    expected = {
        "/": "2 of 8",
        "/summary": "On 24 December, 8 of 8 workers came",
        "/reports": "200 bricks were laid",
        "/attendance?day=2026-12-24": "Present 8",
        "/requests": "₹2,000 advance",
        "/issues": "Also reported by Imran Ali",
        "/stock": ">Low</span>",
        "/calls": "Ganesh Pawar",
        "/workers/1": "₹1,500",
    }
    for path, text in expected.items():
        assert text in client.get(path).text, path
