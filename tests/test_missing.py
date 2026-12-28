"""Material that has not come: what plain code hears, what the agent offers, and how it ends on The Khabar."""

import re
from datetime import timedelta
from html import unescape

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import missing, round_words, task_call
from app.demo import make_demo
from app.deps import site_now
from app.languages import LANGUAGES, say
from app.models import Answer, PlanLine, Report, Site, TaskCall, Worker
from app.pins import set_pin
from app.same_line import in_other_words
from app.samples import SAYINGS
from tests.conftest import PIN
from tests.test_work_round import ASHA, YES, demo, last, on_day, playing, plays, requests_of, share_a_phone, work  # noqa: F401

OWNERS = "कल करूँगा, पाइप अभी तक नहीं आया"

NOT_COME = {
    "hi-IN": [
        (OWNERS, "Pipe"), ("कल करूंगा अभी पाइप नहीं आई है", "Pipe"), ("टाइल आई ही नहीं", "Tiles"), ("सीमेंट रास्ते में है", "Cement"), ("यहाँ पाइप नहीं है", "Pipe"),
        ("दूसरी मंज़िल का पाइप नहीं पहुँचा", "Pipe"), ("सामान नहीं आया, कल करेंगे", "Material"), ("सरिया कल आएगा", "Steel bars"), ("पेंट का इंतज़ार कर रहे हैं", "Paint"),
        ("पाइप नहीं आया, हेल्पर आ गया", "Pipe"), ("पाइप, अभी तक नहीं आया", "Pipe"), ("पाइप मिल गया लेकिन सीमेंट नहीं आया", "Cement"), ("kal karunga, pipe abhi tak nahi aaya", "Pipe"),
    ],
    "mr-IN": [("उद्या करतो, पाइप अजून आला नाही", "Pipe"), ("सिमेंट अजून पोहोचलं नाही", "Cement"), ("टाइल वाटेत आहेत", "Tiles"), ("सामान आलेलं नाही", "Material")],
    "bn-IN": [("কাল করব, পাইপ এখনও আসেনি", "Pipe"), ("সিমেন্ট এখনো এসে পৌঁছায়নি", "Cement"), ("রড রাস্তায় আছে", "Steel bars"), ("মাল আসেনি", "Material"), ("এখানে বালি নেই", "Sand")],
    "od-IN": [("କାଲି କରିବି, ପାଇପ ଏପର୍ଯ୍ୟନ୍ତ ଆସିନି", "Pipe"), ("ସିମେଣ୍ଟ ଆସି ନାହିଁ", "Cement"), ("ବାଲି ବାଟରେ ଅଛି", "Sand"), ("ପାଇପ ନାହିଁ", "Pipe")],
    "ta-IN": [("நாளைக்கு பண்றேன், பைப் இன்னும் வரல", "Pipe"), ("சிமெண்ட் இன்னும் வரவில்லை", "Cement"), ("டைல்ஸ் வழியில இருக்கு", "Tiles"), ("பொருள் வந்து சேரல", "Material"), ("மணல் இல்லை", "Sand")],
    "te-IN": [("రేపు చేస్తాను, పైపు ఇంకా రాలేదు", "Pipe"), ("సిమెంట్ ఇంకా రాలేదు", "Cement"), ("టైల్స్ దారిలో ఉన్నాయి", "Tiles"), ("ఇసుక ఇక్కడ లేదు", "Sand")],
    "kn-IN": [("ನಾಳೆ ಮಾಡ್ತೀನಿ, ಪೈಪ್ ಇನ್ನೂ ಬಂದಿಲ್ಲ", "Pipe"), ("ಸಿಮೆಂಟ್ ಇನ್ನೂ ತಲುಪಿಲ್ಲ", "Cement"), ("ಮರಳು ದಾರಿಯಲ್ಲಿ ಇದೆ", "Sand"), ("ಸಾಮಗ್ರಿ ಬಂದೇ ಇಲ್ಲ", "Material")],
    "pa-IN": [("ਕੱਲ੍ਹ ਕਰਾਂਗਾ, ਪਾਈਪ ਅਜੇ ਤੱਕ ਨਹੀਂ ਆਈ", "Pipe"), ("ਸੀਮਿੰਟ ਅਜੇ ਨਹੀਂ ਪਹੁੰਚਿਆ", "Cement"), ("ਟਾਈਲਾਂ ਰਸਤੇ ਵਿੱਚ ਹਨ", "Tiles"), ("ਰੇਤ ਆਈ ਨਹੀਂ", "Sand")],
    "gu-IN": [("કાલે કરીશ, પાઇપ હજી આવી નથી", "Pipe"), ("સિમેન્ટ હજી પહોંચ્યો નથી", "Cement"), ("ટાઇલ્સ રસ્તામાં છે", "Tiles"), ("સામાન આવ્યો જ નથી", "Material")],
    "ml-IN": [("നാളെ ചെയ്യാം, പൈപ്പ് ഇതുവരെ വന്നിട്ടില്ല", "Pipe"), ("സിമന്റ് എത്തിയിട്ടില്ല", "Cement"), ("ടൈൽ വഴിയിലാണ്", "Tiles"), ("മണൽ ഇവിടെ ഇല്ല", "Sand")],
    "en-IN": [
        ("I will do it tomorrow, the pipe has not come yet", "Pipe"), ("Pipe didn't come", "Pipe"), ("The tiles are still on the way", "Tiles"), ("The cement is not here", "Cement"),
        ("Waiting for the paint", "Paint"), ("The steel hasn't arrived", "Steel bars"), ("Material not come", "Material"),
    ],
}
SENTENCES = [(language, said, item) for language, ones in NOT_COME.items() for said, item in ones]
NOT_MISSING = [
    "पाइप आ गया, कल से शुरू करूँगा", "पाइप का काम पूरा हो गया", "पाइप यहाँ है", "दूसरी टीम का पाइप नहीं आया", "मेरा हेल्पर नहीं आया", "पाइप आ गया पर हेल्पर नहीं आया",
    "पाइप वाला नहीं आया", "पेंटर नहीं आया", "पाइप में दिक्कत नहीं है", "पाइप कल नहीं आया था, आज आ गया", "पाइप में पानी नहीं आ रहा", "कल करूँगा", "पाइप का काम अभी शुरू नहीं हुआ",
    "पाइप नहीं चाहिए", "the pipe has come, I start tomorrow", "the pipe work is finished", "the pipe is here", "the other team's pipe has not come", "my helper has not come",
    "waiting for the pipe fitter", "I am not waiting for cement", "the pipe has come but my helper has not come", "the pipe is not a problem", "there is no pipe work today", "Water is coming out of the pipe",
    "পাইপ এসে গেছে, কাল শুরু করব", "আমার হেল্পার আসেনি", "অন্য টিমের পাইপ আসেনি", "পাইপের কাজ শেষ",
    "पाइप आला आहे, उद्या सुरू करतो", "माझा मदतनीस आला नाही", "दुसऱ्या टीमचा पाइप आला नाही", "पाइपचं काम झालं",
    "ପାଇପ ଆସିଗଲା, କାଲି ଆରମ୍ଭ କରିବି", "ମୋ ହେଲ୍ପର ଆସିନି", "பைப் வந்துடுச்சு, நாளைக்கு ஆரம்பிக்கிறேன்", "என் ஹெல்பர் வரல", "பைப் வேலை முடிஞ்சிடுச்சு", "வேற டீம் பைப் வரல",
    "పైపు వచ్చింది, రేపు మొదలుపెడతాను", "నా హెల్పర్ రాలేదు", "పైపు పని అయిపోయింది", "వేరే టీమ్ పైపు రాలేదు",
    "ಪೈಪ್ ಬಂದಿದೆ, ನಾಳೆ ಶುರು ಮಾಡ್ತೀನಿ", "ನನ್ನ ಹೆಲ್ಪರ್ ಬಂದಿಲ್ಲ", "ಬೇರೆ ಟೀಮ್ ಪೈಪ್ ಬಂದಿಲ್ಲ", "ਪਾਈਪ ਆ ਗਈ, ਕੱਲ੍ਹ ਸ਼ੁਰੂ ਕਰਾਂਗਾ", "ਮੇਰਾ ਹੈਲਪਰ ਨਹੀਂ ਆਇਆ", "ਦੂਜੀ ਟੀਮ ਦੀ ਪਾਈਪ ਨਹੀਂ ਆਈ",
    "પાઇપ આવી ગઈ, કાલે શરૂ કરીશ", "મારો હેલ્પર આવ્યો નથી", "બીજી ટીમની પાઇપ આવી નથી", "പൈപ്പ് വന്നു, നാളെ തുടങ്ങാം", "എന്റെ ഹെൽപ്പർ വന്നിട്ടില്ല", "മറ്റേ ടീമിന്റെ പൈപ്പ് വന്നിട്ടില്ല",
]


@pytest.mark.parametrize(("language", "said", "item"), SENTENCES)
def test_what_has_not_come_is_missing_in_every_language(language, said, item):
    assert missing.missing_in(said)[0] == item


@pytest.mark.parametrize("said", NOT_MISSING)
def test_what_is_there_or_is_a_person_is_not_missing(said):
    assert missing.missing_in(said) == ("", "")


def test_every_language_has_words_for_it():
    for kind in ("name", "not_come", "on_the_way", "not_here", "came", "small", "not_goods", "of_others"):
        assert set(missing.WORDS[kind]) == set(LANGUAGES), kind


# In the call


PIPE = {"material": "Pipe", "name_said": "पाइप", "quantity": 0, "unit": "", "unit_said": "", "summary": OWNERS, "summary_en": "The pipe has not come"}


@pytest.mark.parametrize(
    ("script", "records", "fails"),
    [
        ({"state": {"stuck": 0.9}, "material": 0.46, "why": 0.94}, [{"items": [PIPE]}], set()),
        ({"state": {"stuck": 0.56, "not_started": 0.4}, "material": 0.46, "why": 0.94}, [{"items": [PIPE | {"material": "", "name_said": ""}]}], set()),
        ({"state": {"not_started": 0.9}, "material": 0.9}, [{"items": []}], set()),
        ({}, [], {"decide", "extract"}),
    ],
)
def test_put_off_because_the_pipe_has_not_come(work, sarvam, script, records, fails):  # noqa: F811
    work.is_asked()
    sarvam.records, sarvam.fail_on = records, fails
    assert work.says(OWNERS, **script) == ("ask", round_words.line("hi-IN", "offer_material", what="पाइप"))
    assert requests_of(work) == [] and work.call().state == "stuck" and work.line().done_at is None
    assert work.says("हाँ") == ("done", last("material_asked", what="पाइप"))
    (report,) = requests_of(work)
    assert (report.topic, report.status, report.item, report.summary) == ("material", "open", "Pipe", OWNERS)


@pytest.mark.parametrize(
    ("said", "named", "offered"),
    [
        ("कल करूँगा, पाइप नहीं आया", [("Pipe", "पाइप"), ("Cement", "सीमेंट")], "पाइप"),
        ("सीमेंट नहीं आया और हेल्पर भी नहीं आया", [("Cement", "सीमेंट"), ("Helper", "हेल्पर")], "सीमेंट"),
        ("स्विच बोर्ड नहीं आए", [("Switch board", "स्विच बोर्ड"), ("Switch board", "स्विच बोर्ड")], "स्विच बोर्ड"),
        ("सामान नहीं आया", [("Not said", "")], ""), ("ड्रिल मशीन नहीं आई", [("Drill machine", "ड्रिल मशीन")], "ड्रिल मशीन"),
    ],
)
def test_only_what_was_said_is_offered(work, sarvam, said, named, offered):  # noqa: F811
    work.is_asked()
    sarvam.records = [{"items": [PIPE | {"material": item, "name_said": word} for item, word in named]}]
    line = round_words.line("hi-IN", "offer_material", what=offered) if offered else round_words.line("hi-IN", "offer_missing")
    assert work.says(said, state={"stuck": 0.9}, material=0.9, why=0.9) == ("ask", line)


def test_it_is_never_done_while_something_has_not_come(work):  # noqa: F811
    work.is_asked()
    assert work.says(OWNERS, state={"done": 0.95}) == ("ask", round_words.line("hi-IN", "again"))
    assert work.line().done_at is None


# What the model said about these words, as measured.
OTHER_PEOPLES_PIPE = "प्लंबर वालों का पाइप नहीं आया, हमारा काम तो चल रहा है"
NOISE, FITTED = "पाइप से आवाज़ आ रही है, बाकी आधा काम हो गया", "पाइप नहीं आया था, अब लग गया, आधा काम हो गया"
TILES_DONE = "The tiles are coming out nice, all finished sir"


@pytest.mark.parametrize(
    ("said", "script"),
    [
        (OTHER_PEOPLES_PIPE, {"state": {"half": 0.78, "stuck": 0.12}, "material": 0.39, "why": 0.91}), (NOISE, {"state": {"half": 0.95}, "material": 0.07, "why": 0.61}),
        (FITTED, {"state": {"half": 0.95}, "material": 0.1}), (TILES_DONE, {"state": {"done": 0.95}, "material": 0.05}),
        ("कल पाइप नहीं था, आज मिल गया, काम चालू है", {"state": {"half": 0.83}, "material": 0.09, "why": 0.62}),
        ("The electricians are waiting for their cable, we are fine", {"state": {"unclear": 0.64}, "material": 0.03, "why": 0.92}),
    ],
)
@pytest.mark.parametrize("has_model", [True, False])
def test_no_offer_where_the_work_goes_on(work, sarvam, said, script, has_model):  # noqa: F811
    work.is_asked()
    sarvam.fail_on = set() if has_model else {"decide", "extract"}
    work.says(said, **script)
    assert not work.call().offer and work.call().state != "stuck" and "extract" not in sarvam.calls


@pytest.mark.parametrize(
    ("said", "found", "item", "spoken"),
    [
        ("पाइप आ गया पर सीमेंट कम पड़ गया", [("Cement", "सीमेंट"), ("Pipe", "पाइप")], "Cement", "सीमेंट"),
        ("bhaiya sariya khatam ho gaya, kal tak ruk jao", [("Steel bars", "सळई")], "Steel bars", "sariya"),
        ("store mein nahi mila woh elbow, isliye ruka hua hai", [("Elbow", "स्टोर में नहीं मिला वह elbow")], "Elbow", "elbow"),
        ("Half finished, waiting for the switch boxes", [("Switch boxes", "switch boxes")], "Switch boxes", "switch boxes"),
        ("आधा हो गया, बाकी के लिए वायर कम पड़ गया", [("", "")], "Wire", "वायर"),
    ],
)
def test_the_missing_thing_keeps_its_name(work, sarvam, said, found, item, spoken):  # noqa: F811
    work.is_asked()
    sarvam.records = [{"items": [PIPE | {"material": one, "name_said": name, "summary": said} for one, name in found]}]
    assert work.says(said, state={"stuck": 0.9}, material=0.96, why=0.94) == ("ask", round_words.line("hi-IN", "offer_material", what=spoken))
    work.says("हाँ")
    assert [report.item for report in requests_of(work)] == [item]


STOP = {
    "hi-IN": "सीमेंट नहीं आया, और अब मुझे फोन मत करना", "en-IN": "The cement is not here, so please don't call me again", "bn-IN": "সিমেন্ট আসেনি, আমাকে আর ফোন করবেন না",
    "mr-IN": "सिमेंट आलं नाही आणि मला फोन करू नका", "gu-IN": "સિમેન્ટ આવ્યો નથી, મને ફોન ના કરતા", "pa-IN": "ਸੀਮਿੰਟ ਨਹੀਂ ਆਇਆ, ਮੈਨੂੰ ਫ਼ੋਨ ਨਾ ਕਰੋ",
    "ta-IN": "சிமெண்ட் வரல, எனக்கு போன் பண்ணாதீங்க", "te-IN": "సిమెంట్ రాలేదు, నాకు ఫోన్ చేయవద్దు", "kn-IN": "ಸಿಮೆಂಟ್ ಬಂದಿಲ್ಲ, ನನಗೆ ಫೋನ್ ಮಾಡಬೇಡಿ",
    "ml-IN": "സിമന്റ് വന്നില്ല, എന്നെ വിളിക്കരുത്", "od-IN": "ସିମେଣ୍ଟ ଆସିନି, ମୋତେ ଫୋନ କରନ୍ତୁ ନାହିଁ",
}


@pytest.mark.parametrize("language", LANGUAGES)
def test_do_not_call_me_as_a_part_of_a_sentence_without_a_model(work, sarvam, db, language):  # noqa: F811
    db.get(Worker, work.asha).language = language
    db.commit()
    work.is_asked()
    sarvam.fail_on = {"decide", "extract"}
    assert work.says(STOP[language]) == ("done", last("no_calls", language))
    assert db.get(Worker, work.asha, populate_existing=True).no_calls and work.call().state == "stuck" and requests_of(work) == []


GO_ON_CALLING = [
    "सीमेंट नहीं आया, सप्लायर को फोन मत करना", "उसने बोला, मुझे फोन मत करो", "The pipe has not come, do not call the supplier", "मुझे फोन करो, सीमेंट नहीं आया",
    # Not now, but later.
    "Don't call me now, call me in the evening", "Do not call me now", "मुझे अभी फोन मत करो, शाम को करना", "পাইপ আসেনি, আমাকে এখন ফোন করবেন না, বিকেলে করুন", "আমাকে এখন ফোন করবেন না",
    "मला आता फोन करू नका, संध्याकाळी करा", "मला आता फोन करू नका", "ਮੈਨੂੰ ਹੁਣ ਫ਼ੋਨ ਨਾ ਕਰੋ, ਸ਼ਾਮ ਨੂੰ ਕਰਨਾ", "મને ફોન ના કરતા, સાંજે કરજો", "எனக்கு போன் பண்ணாதீங்க, சாயங்காலம் பண்ணுங்க",
    "నాకు ఇప్పుడు ఫోన్ చేయకండి, సాయంత్రం చేయండి", "ನನಗೆ ಫೋನ್ ಮಾಡಬೇಡಿ, ಸಂಜೆ ಮಾಡಿ", "എന്നെ ഇപ്പോൾ വിളിക്കരുത്, വൈകിട്ട് വിളിക്കൂ", "ମୋତେ ଏବେ ଫୋନ କରନ୍ତୁ ନାହିଁ, ସନ୍ଧ୍ୟାରେ କରନ୍ତୁ",
    # Somebody else's words.
    "The boss said, do not call me", "Ramesh said the pipe has not come, do not call me", "रमेश बोला, मुझे फोन मत करना", "रमेश बोला पाइप नहीं आया, मुझे फोन मत करना",
    # Only if something happens.
    "पाइप आ जाए तो मुझे फोन मत करना", "पाइप नहीं आया तो मुझे फोन मत करना", "If the pipe has not come, do not call me", "Do not call me, call Ramesh, he has the pipe",
]


@pytest.mark.parametrize("said", GO_ON_CALLING)
def test_calls_go_on_unless_it_is_clear(work, sarvam, db, said):  # noqa: F811
    work.is_asked()
    sarvam.fail_on = {"decide", "extract"}
    work.says(said)
    assert not db.get(Worker, work.asha, populate_existing=True).no_calls and said in work.call().said


@pytest.mark.parametrize("said", STOP.values())
@pytest.mark.parametrize("step", ["who", "asked", "over"])
def test_beside_other_words_the_model_decides_about_the_calls(work, db, said, step):  # noqa: F811
    if step == "who":
        work.presses()
    else:
        work.is_asked()
    if step == "over":
        work.says("आधा हुआ है", state={"half": 0.9})
    work.says(said, state={"unclear": 0.8}, no_calls=0.05)
    assert not db.get(Worker, work.asha, populate_existing=True).no_calls
    if step == "over":
        work.says(said, no_calls=0.95)
        assert db.get(Worker, work.asha, populate_existing=True).no_calls


@pytest.mark.parametrize("said", ["?", "...", "…"])
def test_no_words_are_no_yes(work, sarvam, said):  # noqa: F811
    work.is_asked()
    sarvam.fail_on = {"decide", "extract"}
    assert work.says(OWNERS)[0] == "ask"
    assert work.says(said) == ("done", last("material_not_asked"))
    assert requests_of(work) == []


@pytest.mark.parametrize(("said", "is_yes"), [("हाँ पूछ लो", True), ("haan ji bol do", True), ("Yes, ask him", True), ("हाँ नहीं चाहिए", False), ("पूछ लो?", False), ("हाँ, पाइप आ गया", False), ("हाँ पाइप भेज दो", True), ("ठीक है पूछ लो", True), ("all right ask him", True), ("हाँ, मत भेज", False)])
def test_a_yes_with_go_ahead_without_a_model(sarvam, said, is_yes):
    sarvam.fail_on = {"decide"}
    assert task_call.says_yes(sarvam, said) is is_yes


@pytest.mark.parametrize(
    ("item", "status", "days", "is_offered"),
    [("Pipe elbow", "open", 0, True), ("Pipes", "open", 9, False), ("PVC pipes", "open", 1, True), ("Pipe", "approved", 1, False), ("Pipe", "approved", 5, True), ("Pipe", "refused", 1, True)],
)
def test_what_is_on_its_way_is_not_asked_again(work, sarvam, db, item, status, days, is_offered):  # noqa: F811
    decided = on_day(16) - timedelta(days=days) if status != "open" else None
    db.add(Report(draft_id="d1", said="x", worker_id=work.asha, topic="material", item=item, status=status, source="phone", summary="x", routed_to="manager", decided_at=decided))
    db.commit()
    work.is_asked()
    sarvam.records = [{"items": [PIPE]}]
    assert (work.says(OWNERS, state={"stuck": 0.9}, material=0.97)[0] == "ask") is is_offered


def approved(db, work, item):  # noqa: F811
    when = on_day(16) - timedelta(days=1)
    db.add(Report(draft_id="d1", said="x", worker_id=work.asha, topic="material", item=item, status="approved", source="phone", summary="x", routed_to="manager", decided_at=when))
    db.commit()


@pytest.mark.parametrize(
    ("old", "said", "found"),
    [
        ("Cement", "सीमेंट फिर खत्म हो गया", ("Cement", "सीमेंट")), ("Cement", "जो सीमेंट आया था वह कम पड़ गया, और चाहिए", ("Cement", "सीमेंट")), ("Cement", "The cement ran out again", ("Cement", "cement")),
        ("Cement", "We need more cement", ("Cement", "cement")), ("Material", "सामान नहीं आया", ("Material", "सामान")), ("Floor tiles", "दीवार की टाइल नहीं आई", ("Tiles", "टाइल")),
    ],
)
def test_a_new_need_is_never_hidden_by_what_was_approved(work, sarvam, db, old, said, found):  # noqa: F811
    approved(db, work, old)
    work.is_asked()
    sarvam.records = [{"items": [PIPE | {"material": found[0], "name_said": found[1]}]}]
    assert work.says(said, state={"stuck": 0.9}, material=0.97, why=0.9)[0] == "ask"
    work.says("हाँ")
    assert sorted(report.status for report in requests_of(work)) == ["approved", "open"]


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_worker_hears_that_it_is_approved(work, sarvam, db, language):  # noqa: F811
    db.get(Worker, work.asha).language = language
    approved(db, work, "Pipe")
    work.is_asked()
    sarvam.fail_on = {"decide", "extract"}
    said = round_words.ready(language, "stuck", "Pipe")["says"]
    word = missing.missing_in(said)[1] if language != "en-IN" else "Pipe"
    assert work.says(said) == ("done", last("material_approved", language, what=word))
    assert work.call().state == "stuck" and len(requests_of(work)) == 1
    assert in_other_words(last("material_approved", language, what=word), language, "en-IN", lambda _: "Pipe") == last("material_approved", "en-IN", what="Pipe")


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("kind", ["done", "half", "stuck"])
def test_a_written_answer_is_what_it_says(sarvam, language, kind):
    """The model hears that the cement ran out, and calls it stuck."""
    sarvam.script = {"state": {"half": 0.28, "stuck": 0.69}, "material": 0.0 if kind == "done" else 0.97}
    heard = task_call.understand(sarvam, round_words.ready(language, kind)["says"], language)
    assert (heard.state, heard.unclear) == (kind, False)


@pytest.mark.parametrize(("half", "state"), [(0.6, "half"), (0.28, "stuck")])
def test_a_part_can_be_done_when_something_is_missing(sarvam, half, state):
    sarvam.script = {"state": {"half": half, "stuck": 0.95 - half}, "material": 0.97}
    assert task_call.understand(sarvam, "थोड़ा काम हुआ, बाकी के लिए पाइप नहीं आया", "hi-IN").state == state


def waits(db, work, item):  # noqa: F811
    report = Report(draft_id="d1", said="x", worker_id=work.asha, topic="material", item=item, quantity="50 bags", status="open", source="phone", summary="x", routed_to="manager")
    db.add(report)
    db.commit()
    return report


def test_the_amount_of_now_is_not_said_to_be_with_the_manager(work, sarvam, db):  # noqa: F811
    waits(db, work, "Cement")
    work.is_asked()
    sarvam.records = [{"items": [PIPE | {"material": "Cement", "name_said": "सीमेंट", "quantity": 100, "unit": "bags", "unit_said": "बोरी"}]}]
    assert work.says("सौ बोरी सीमेंट और चाहिए", state={"stuck": 0.9}, material=0.97, why=0.9) == ("done", last("material_waiting", what="सीमेंट"))


@pytest.mark.parametrize(("status", "key"), [("waiting", "stuck"), ("answered", "material_waiting")])
def test_what_waits_for_the_worker_is_not_said_to_wait_for_a_yes(work, sarvam, db, status, key):  # noqa: F811
    report = waits(db, work, "Pipes")
    db.add(Answer(report_id=report.id, worker_id=work.asha, kind="question", words="How many?", language="hi-IN", status=status))
    db.commit()
    # A question about something that is still to be checked has no request.
    db.add(Answer(worker_id=work.asha, kind="question", words="Which one?", language="hi-IN", status="waiting"))
    db.commit()
    work.is_asked()
    sarvam.records = [{"items": [PIPE]}]
    assert work.says(OWNERS, state={"stuck": 0.9}, material=0.9) == ("done", last(key, **({"what": "पाइप"} if key != "stuck" else {})))


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_worker_hears_that_it_waits_for_the_manager(work, sarvam, db, language):  # noqa: F811
    db.get(Worker, work.asha).language = language
    db.add(Report(draft_id="d1", said="x", worker_id=work.asha, topic="material", item="Pipe", status="open", source="phone", summary="x", routed_to="manager"))
    db.commit()
    work.is_asked()
    sarvam.fail_on = {"decide", "extract"}
    said = round_words.ready(language, "stuck", "Pipe")["says"]
    word = missing.missing_in(said)[1] if language != "en-IN" else "Pipe"
    assert work.says(said) == ("done", last("material_waiting", language, what=word))
    assert work.call().state == "stuck" and len(requests_of(work)) == 1
    assert in_other_words(last("material_waiting", language, what=word), language, "en-IN", lambda _: "Pipe") == last("material_waiting", "en-IN", what="Pipe")


@pytest.mark.parametrize(
    ("said", "names"),
    [
        ("We got the pipe but the cement ran out", ("cement", "pipe")), ("We received the pipe, the cement is not here", ("cement", "pipe")), ("पाइप है, सीमेंट नहीं है", ("सीमेंट", "पाइप")),
        ("पाइप है लेकिन सीमेंट नहीं है", ("सीमेंट", "पाइप")), ("পাইপ আছে কিন্তু সিমেন্ট নেই", ("সিমেন্ট", "পাইপ")), ("பைப் இருக்கு, சிமெண்ட் இல்லை", ("சிமெண்ட்", "பைப்")),
    ],
)
def test_what_is_there_is_not_asked_for(work, sarvam, said, names):  # noqa: F811
    work.is_asked()
    sarvam.records = [{"items": [PIPE | {"material": item, "name_said": name} for item, name in zip(("Cement", "Pipe"), names, strict=True)]}]
    work.says(said, state={"stuck": 0.93}, material=0.97, why=0.93)
    assert [fields["item"] for fields in work.call().offer] == ["Cement"]


@pytest.mark.parametrize("said", ["We have not got the pipe", "We did not get the pipe", "पाइप कम है", "पाइप रास्ते में है", "पाइप नहीं है"])
def test_what_is_not_there_is_still_asked_for(said):
    assert not missing.has_come("pipe" if said.isascii() else "पाइप", said)


def test_it_took_long_is_not_that_it_came():
    assert missing.missing_in("पाइप नहीं आया, इसलिए देर लग गई")[0] == "Pipe" and missing.missing_in("पाइप नहीं आया था, अब लग गया") == ("", "")


def test_work_of_another_kind_is_not_of_another_team():
    assert not missing.is_for_others("दूसरे काम के लिए सीमेंट चाहिए") and not missing.is_for_others("दूसरी टीम ने सीमेंट ले लिया, हमें सीमेंट चाहिए")


def test_a_broken_mixer_is_no_missing_material(work):  # noqa: F811
    work.is_asked()
    assert work.says("मिक्सर ख़राब है, चल ही नहीं रहा", state={"stuck": 0.94}, material=0.6, why=0.95) == ("done", last("stuck"))


def test_a_no_asks_for_nothing(work, sarvam):  # noqa: F811
    work.is_asked()
    sarvam.fail_on = {"decide", "extract"}
    work.says(OWNERS)
    assert work.says("नहीं") == ("done", last("material_not_asked"))
    assert requests_of(work) == [] and work.call().state == "stuck"


def test_what_waits_already_is_not_asked_again(work, sarvam, db):  # noqa: F811
    db.add(Report(draft_id="d1", said="पाइप चाहिए", worker_id=work.asha, topic="material", item="Pipes", status="open", source="phone", summary="पाइप चाहिए", routed_to="manager"))
    db.commit()
    work.is_asked()
    sarvam.records = [{"items": [PIPE]}]
    assert work.says(OWNERS, state={"stuck": 0.9}, material=0.9) == ("done", last("material_waiting", what="पाइप"))


@pytest.mark.parametrize("language", LANGUAGES)
def test_material_without_a_name_can_be_asked_for_too(work, sarvam, db, language):  # noqa: F811
    db.get(Worker, work.asha).language = language
    db.commit()
    work.is_asked()
    sarvam.fail_on = {"decide", "extract"}
    said = round_words.has_not_come(language, "Material", "stuck")
    assert work.says(said) == ("ask", round_words.line(language, "offer_missing"))
    work.says(SAYINGS["yes"]["words"][language] if language != "en-IN" else "Yes")
    assert [report.item for report in requests_of(work)] == ["Material"]


def test_a_danger_goes_before_the_pipe(work):  # noqa: F811
    work.is_asked()
    assert "1 1 2" in work.says(f"{OWNERS}, और यहाँ आदमी गिर गया, खून बह रहा है", danger=0.9, hurt=0.9)[1]
    assert requests_of(work) == [] and not work.call().offer


def test_do_not_call_me_beside_the_pipe(work):  # noqa: F811
    work.is_asked()
    assert work.says(f"{OWNERS}, मुझे फ़ोन मत करना", material=0.97, no_calls=0.9)[1] == last("no_calls")
    assert work.call().state == "stuck" and requests_of(work) == []


@pytest.mark.parametrize("said", ["दूसरी टीम का पाइप नहीं आया", "the other team's pipe has not come"])
def test_what_others_wait_for_is_not_offered(work, said):  # noqa: F811
    work.is_asked()
    assert work.says(said, state={"stuck": 0.9}, material=0.7, why=0.9) == ("done", last("stuck"))


# On the pages of the demo


@pytest.mark.parametrize("language", ["en", "hi"])
def test_from_the_yes_to_the_line_in_the_news(demo, language):  # noqa: F811
    demo.post("/language", data={"language": language})
    path = playing(demo, "Imran Ali")
    page = plays(demo, path, act="pick_up")
    plays(demo, path, re.findall(r'name="words" value="([^"]+)"', page)[0])
    assert round_words.line("hi-IN", "offer_material", what="पाइप") in plays(demo, path, OWNERS)
    plays(demo, path, YES)
    news = unescape(demo.get("/khabar").text)
    title = "Still waiting" if language == "en" else "इंतज़ार में"
    waiting = news[news.index(f"<span>{title}</span>") :]
    waiting = waiting[: waiting.index("</details>")]
    assert ("Imran Ali asks for pipe. It came today and waits for your yes." if language == "en" else "पाइप") in waiting


def with_task(demo, language, text="Electrical pipes, first floor", spoken="पाइप"):  # noqa: F811
    """Imran gets this language and this task, and is about to pick up."""
    with Session(demo.app.state.engine) as session:
        imran = session.exec(select(Worker).where(Worker.name == "Imran Ali")).one()
        for call in session.exec(select(TaskCall).where(TaskCall.worker_id == imran.id)).all():
            session.delete(call)
        task = session.exec(select(PlanLine).where(PlanLine.worker_id == imran.id, PlanLine.day == site_now().date())).one()
        task.text, task.spoken, task.done_at = text, spoken, None
        imran.language, imran.no_calls = language, False
        session.commit()
        return f"/work-round/{task.id}"


def sentences(page):
    """The bubbles and the ready answers, each with its meaning."""
    bubbles = re.findall(r'<p [^>]*class="bubble[^>]*>(.*?)</p>', page, re.S)
    buttons = re.findall(r'<button class="min-h-11 w-full[^>]*>(.*?)</button>', page, re.S)
    return [(bool(re.search(r"data-meaning>[^<]+<", one)), re.sub("<[^>]+>", " ", one)) for one in bubbles], [
        (re.search(r'<span class="block[^>]*>([^<]*)<', one)[1], re.search(r"data-meaning>([^<]+)<", one)) for one in buttons
    ]


OTHERS = [language for language in LANGUAGES if language not in ("hi-IN", "en-IN")]


@pytest.mark.parametrize("reader", ["en", "hi"])
@pytest.mark.parametrize("language", [*OTHERS, "hi-IN"])
def test_every_sentence_of_the_call_has_its_meaning(tmp_path, monkeypatch, language, reader):
    if (language, reader) == ("hi-IN", "hi"):
        pytest.skip("They read it as it is")
    monkeypatch.setenv("SARVAM_API_KEY", "")
    yes, no, thanks = (SAYINGS[key]["words"][language] for key in ("yes", "no", "thanks"))

    def tells(kind, goods="Pipe"):
        return round_words.ready(language, kind, goods)["says"]

    talks = [
        [SAYINGS["it_is_me"]["words"][language], no, tells("stuck"), yes], ["1 0 0 3", thanks], ["1 0 0 3", tells("done"), tells("done")], ["1 0 0 3", tells("danger"), yes], ["1 0 0 3", tells("danger"), no],
        ["1 0 0 3", tells("no_calls")], ["1 0 0 3", tells("stuck", "Material"), no], [SAYINGS["other_person"]["words"][language]], ["1 0 0 3", tells("half"), yes],
        ["1 0 0 3", tells("stuck", "Cement"), yes],
    ]
    with TestClient(make_demo(tmp_path)) as visitor:
        visitor.get("/today")
        visitor.post("/language", data={"language": reader})
        for talk in talks:
            path = with_task(visitor, language)
            visitor.post(f"{path}/call")
            pages = [plays(visitor, path, act="pick_up"), *(plays(visitor, path, words) for words in talk)]
            for page in pages:
                bubbles, buttons = sentences(page)
                assert bubbles and [text for has, text in bubbles if not has and not re.fullmatch(r"[\s\d]+", text)] == []
                assert [label for label, meaning in buttons if not meaning and label not in ("My employee ID", "Yes", "No", "Thanks", "मेरी कर्मचारी आईडी", "Yes, it is me", "हाँ, मैं ही हूँ", "हाँ", "नहीं", "धन्यवाद")] == []


@pytest.mark.parametrize("reader", ["en", "hi"])
def test_the_question_for_the_pin_has_its_meaning(demo, reader):  # noqa: F811
    demo.post("/language", data={"language": reader})
    path = with_task(demo, "bn-IN")
    with Session(demo.app.state.engine) as session:
        worker = session.exec(select(Worker).where(Worker.name == "Imran Ali")).one()
        set_pin(worker, PIN)
        session.get(Site, worker.site_id).worker_pins = True
        share_a_phone(session, worker)
    demo.post(f"{path}/call")
    plays(demo, path, act="pick_up")
    asked = plays(demo, path, "1 0 0 3")
    assert say("bn-IN", "ask_pin") in asked
    told = plays(demo, path, PIN)
    for page in (asked, told):
        assert [text for has, text in sentences(page)[0] if not has and not re.fullmatch(r"[\s\d•]+", text)] == []


@pytest.mark.parametrize(
    ("task", "goods"),
    [
        ("Electrical pipes, first floor", "Pipe"), ("Plumbing in the kitchen", "Pipe"), ("Plaster, third floor", "Cement"), ("Brick work, ground floor", "Cement"),
        ("Concrete for the slab", "Cement"), ("Tie the steel for the stairs", "Steel bars"), ("Fix floor tiles, first floor", "Tiles"), ("Paint the walls, first floor", "Paint"),
        ("Fix door frames, second floor", "Material"), ("Carry bricks, ground floor", "Material"),
    ],
)
def test_the_missing_thing_fits_the_work(task, goods):
    assert missing.needed_for(task) == goods


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("goods", ["Pipe", "Steel bars", "Tiles", "Paint", "Material"])
@pytest.mark.parametrize("kind", ["half", "stuck"])
def test_the_ready_answers_are_understood_without_a_model(language, goods, kind):
    said = round_words.ready(language, kind, goods)["says"]
    heard = task_call.stored(round_words.known(said), said, False, missing.missing_in(said))
    assert (heard.state, heard.missing[0]) == (kind, goods)


def test_whoever_lays_pipes_is_not_offered_cement(demo):  # noqa: F811
    path = with_task(demo, "hi-IN")
    demo.post(f"{path}/call")
    plays(demo, path, act="pick_up")
    pages = [plays(demo, path, "1 0 0 3")]
    plays(demo, path, "धन्यवाद")
    demo.post(f"{path}/call")
    plays(demo, path, act="pick_up")
    pages.append(plays(demo, path, "1 0 0 3"))
    for page in pages:
        assert "पाइप अभी तक नहीं आया" in page and "The pipe has not come yet" in page
        assert "सीमेंट" not in page and "रेत" not in page and "cement ran out" not in page


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("moment", ["first", "asked"])
def test_the_whole_answer_do_not_call_me_always_counts(work, db, language, moment):  # noqa: F811
    """Also if the model is not sure. It decides only where something else is said beside it."""
    worker = db.get(Worker, work.asha)
    worker.language = language
    db.add(worker)
    db.commit()
    if moment == "first":
        work.presses()
    else:
        work.is_asked()
    assert work.says(round_words.ready(language, "no_calls")["says"], no_calls=0.05)[0] == "done"
    db.expire_all()
    assert db.get(Worker, work.asha).no_calls


@pytest.mark.parametrize(("said", "ends"), [
    ("पाइप नहीं आया तो, मुझे फोन मत करना", False), ("अगर पाइप नहीं आया, मुझे फोन मत करना", False), ("If the pipe has not come, do not call me", False),
    ("যদি পাইপ আসেনি, আমাকে ফোন করবেন না", False), ("काम हो गया, मुझे फोन मत करो", True), ("The work is done, do not call me", True),
    ("কাজ হয়ে গেছে, আমাকে আর ফোন করবেন না", True), ("काम झालं, मला फोन करू नका", True), ("काम हो गया तो मुझे फोन मत करो", False), ("पाइप नहीं आया, मुझे फोन मत करना", True),
])
def test_a_condition_is_no_wish_and_finished_work_may_stand_beside_it(said, ends):
    assert missing.says_no_calls(said) == ends


@pytest.mark.parametrize(("said", "state"), [
    ("सीमेंट ख़त्म हो गया", {"done": .75, "half": .12, "stuck": .08, "not_started": .05}),
    ("पाइप नहीं आया", {"unclear": .85, "half": .06, "stuck": .05, "not_started": .04}),
    ("पाइप नहीं आया", {"unclear": .3, "half": .36, "stuck": .34}),
])
def test_a_part_is_only_done_if_that_is_likely(sarvam, said, state):
    sarvam.script = {"state": state, "material": .95}
    assert task_call.understand(sarvam, said, "hi-IN").state == "stuck"


def test_a_question_with_the_words_of_a_finished_task_is_no_answer(work):  # noqa: F811
    work.is_asked()
    work.says("हाँ जी, काम हो गया?", state={"done": .9})
    assert work.line().done_at is None and work.call().state != "done"


def test_a_question_is_no_answer_without_a_model_either(sarvam):
    sarvam.fail_on = {"decide"}
    assert task_call.understand(sarvam, "हाँ जी, काम हो गया?", "hi-IN").state != "done"
