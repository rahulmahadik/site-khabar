import json
import re
from html import unescape

import pytest
from sqlmodel import SQLModel, select

from app.hindi import DATES, PARTS, PHRASES, in_hindi, page_in_hindi
from app.models import Site
from app.sample_week import MANAGER, SUPERVISOR, fill
from tests.conftest import FRIDAY
from tests.test_sites import PAGES

# Names of files, settings and the hackathon stay as they are.
KEPT = r"Ctrl|Cmd|Mac|Enter|CSV|GitHub|Sarvam key|PDF|MB|PIN|[A-Z]+(_[A-Z]+)+|\.env|Voice Agents|Sarvam Year-End Hackathon|English|[A-Z]{1,2}"
MORE = ["/settings", "/workers/1", "/workers/1/edit", "/workers/new", "/wages/1", "/print/incident/1", "/reports/new", "/announcements/new", "/settings/supervisors", "/suppliers", "/sales/project", "/sales/talk"]


@pytest.fixture
def hindi(client):
    client.post("/language", data={"language": "hi"})
    return client


def strings(value) -> set[str]:
    if isinstance(value, dict | list | tuple):
        inside = value.values() if isinstance(value, dict) else value
        return {text for part in inside for text in strings(part)}
    return {" ".join(value.split())} if isinstance(value, str) else set()


def words_of_people(db) -> re.Pattern:
    """Everything that stands in the records, which stays as it was written."""
    written = {"peepal", "Read in", MANAGER, SUPERVISOR, "Arun Das"}
    for table in SQLModel.metadata.sorted_tables:
        for row in db.connection().execute(select(table)):
            written |= strings([json.loads(json.dumps(value, default=str)) for value in row])
    written |= {f"{line} {unit}" for line in written for unit in ("bags", "bricks")} | {"Stuck:", "bags left"}
    return re.compile("|".join(re.escape(text) for text in sorted(written, key=len, reverse=True) if len(text) > 2))


def left_in_english(page: str, known: re.Pattern) -> list[str]:
    texts = [unescape(part["label"] or part["text"] or "") for part in PARTS.finditer(page)]
    return [text.strip() for text in texts if re.search("[A-Za-z]{3}", re.sub(KEPT, "", known.sub("", text)))]


def test_every_page_is_in_hindi_except_what_people_wrote(hindi, db):
    fill(db, FRIDAY)
    known = words_of_people(db)
    for page in [page for page in PAGES if ".csv" not in page] + MORE:
        response = hindi.get(page)
        assert response.status_code == 200 and '<html lang="hi"' in response.text or page == "/board", page
        assert left_in_english(response.text, known) == [], page


@pytest.mark.parametrize(
    ("english", "expected"),
    [
        ("3 of 8", "8 में से 3"),
        ("Friday, 25 December 2026", "शुक्रवार, 25 दिसंबर 2026"),
        ("Ramesh Yadav, ID 1001", "Ramesh Yadav, आईडी 1001"),
        ("Leave, 26 Dec to 28 Dec", "छुट्टी, 26 दिस से 28 दिस"),
        ("Bring 3 days of food", "Bring 3 days of food"),
        ("On 24 December, 8 of 8 workers came.",) * 2,
        ("Going to the village",) * 2,
        ("Set Imran Ali, ID 1003 on 24 Dec to half day, overtime none", "Imran Ali, आईडी 1003 की 24 दिस की हाज़िरी बदली: आधा दिन, ओवरटाइम नहीं"),
        ("Approved Kamla Sahu, ID 1007: Leave, 26 Dec to 28 Dec", "मंज़ूर किया, Kamla Sahu, आईडी 1007: छुट्टी, 26 दिस से 28 दिस"),
        ("Moved safety issue from Ramesh Yadav, ID 1001 to in progress", "समस्या की स्थिति बदली: सुरक्षा, Ramesh Yadav, आईडी 1001, अब चल रही"),
        ("Changed Imran Ali, ID 1003 on 24 Dec: full day, overtime none. Now: half day, overtime 1 h", "Imran Ali, आईडी 1003 की 24 दिस की हाज़िरी बदली। पहले: पूरा दिन, ओवरटाइम नहीं। अब: आधा दिन, ओवरटाइम 1 घंटे"),
        ("Changed for Imran Ali, ID 1003: ₹2,000 advance. Now: ₹1,000 advance", "Imran Ali, आईडी 1003 के लिए बदला। पहले: ₹2,000 एडवांस। अब: ₹1,000 एडवांस"),
        ("Cancelled for Imran Ali, ID 1003: Leave, 26 Dec to 28 Dec", "Imran Ali, आईडी 1003 के लिए रद्द किया: छुट्टी, 26 दिस से 28 दिस"),
        ("₹1,000 advance, in place of ₹2,000 advance", "₹1,000 एडवांस, इसकी जगह: ₹2,000 एडवांस"),
        ("21 Dec to 27 Dec 2026", "21 दिस से 27 दिस 2026"),
        ("He may come in May", "He may come in May"),
        ("  Save\n", "  सेव करें\n"),
        ("A &lt;b&gt; &amp; c", "A &lt;b&gt; &amp; c"),
    ],
)
def test_phrases(english, expected):
    assert in_hindi(english) == expected


def test_values_in_forms_are_never_changed():
    page = '<input value="Mason" title="Save"><option value="Low">Low</option><textarea>Save</textarea>'
    changed = page_in_hindi(page)
    assert 'value="Mason" title="सेव करें"' in changed
    assert '<option value="Low">कम है</option>' in changed and "<textarea>Save</textarea>" in changed


def test_a_slow_link_says_in_hindi_that_it_opens():
    assert 'data-opening="खुल रहा है"' in page_in_hindi('<a data-opening="Opening">x</a>')


def test_the_button_for_another_site_says_what_it_does(hindi, db):
    db.add(Site(name="Banyan Court"))
    db.commit()
    page = hindi.get("/settings").text
    assert re.search(r'<form method="post" action="/site">.*?<button class="button-quiet">(.*?)<', page)[1] == "यह साइट खोलें"


def test_a_card_does_not_say_its_sentence_again_in_the_other_language(client):
    client.app.state.demo = True
    assert 'name="back" value="/try"' in client.get("/try?say=danger").text


def test_every_phrase_uses_its_places():
    for english, hindi_words in PHRASES.items():
        places = len(re.findall(r"\{n?\}", english))
        assert {int(place) for place in re.findall(r"\{(\d)\}", hindi_words)} == set(range(places)), english
    assert len(DATES) == 37


def test_language_is_remembered_and_only_goes_to_our_pages(visitor):
    page = visitor.post("/language", data={"language": "hi", "back": "/login"})
    assert page.url.path == "/login" and "साइन इन करें" in page.text
    for back in ("//evil.example", "https://evil.example", "/\\evil.example"):
        answer = visitor.post("/language", data={"language": "en", "back": back}, follow_redirects=False)
        assert answer.headers["location"] == "/"
    assert "Sign in" in visitor.get("/login").text
    assert visitor.post("/language", data={"language": "xx"}).status_code == 422


@pytest.mark.parametrize("address", ["/requests?show=approved", "/attendance?day=2026-12-15&show=all", "/search?q=ramesh"])
def test_the_language_changes_on_the_same_page(client, address):
    back = unescape(re.search(r'name="back" value="([^"]*)"', client.get(address).text)[1])
    assert back == address
    assert client.post("/language", data={"language": "hi", "back": back}, follow_redirects=False).headers["location"] == address
