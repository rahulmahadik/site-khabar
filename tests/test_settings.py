import pytest

from tests.conftest import PASSWORD, PIN, SECRET, SIGNING_SECRET


def test_site_name_and_pay_day(client, call):
    page = client.post("/settings", data={"name": "Neem Tower 2", "pay_day": "20"}).text
    assert 'value="Neem Tower 2"' in page
    assert "Changed settings: Neem Tower 2, pay day 20" in client.get("/changes").text
    assert "Neem Tower 2" in client.get("/wages/1").text


@pytest.mark.parametrize("change", [{"name": ""}, {"pay_day": "32"}, {"pay_day": "x"}])
def test_wrong_settings_are_refused(client, change):
    assert client.post("/settings", data={"name": "A", "pay_day": "7"} | change).status_code == 422


def test_values_of_secrets_are_never_shown(client):
    page = client.get("/settings").text
    assert "WEBHOOK_SIGNING_SECRET" in page and ">On</span>" in page
    assert not any(secret in page for secret in (SECRET, SIGNING_SECRET, PASSWORD, PIN, "+15550109999"))
