"""Runs the real SDK against a fake server to check what goes over the wire."""

import json

import httpx
import pytest

from app.sarvam import Sarvam, SarvamUnavailable, plain_schema
from app.topics import AttendanceShape, DailyReportShape, NoteShape

RECORD = {"day": "today", "part": "half", "overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0, "overtime_later": False}


def connect(answer, status=200):
    seen = []

    def server(request):
        request.read()
        seen.append(request)
        return httpx.Response(status, json=answer)

    client = httpx.Client(transport=httpx.MockTransport(server))
    return Sarvam("test-key", httpx_client=client), seen


def test_transcribe():
    sarvam, seen = connect({"request_id": "1", "transcript": " नमस्ते ", "language_code": "hi-IN"})
    heard = sarvam.transcribe(b"sound", "audio/webm", "unknown")
    assert (heard.text, heard.language) == ("नमस्ते", "hi-IN")
    assert seen[0].url == "https://api.sarvam.ai/speech-to-text"
    assert seen[0].headers["api-subscription-key"] == "test-key"
    assert seen[0].extensions["timeout"]["read"] == 8
    for part in (b"saaras:v4", b"codemix", b'["attendance", "overtime"', b"unknown", b"audio/webm", b"sound"):
        assert part in seen[0].content


def test_decide():
    sarvam, seen = connect(
        {
            "model": "sarvam-prism",
            "answers": {
                "danger": {"type": "noul", "noul": 0.9},
                "answer": {
                    "type": "choice", "choice": "yes", "confidence": 0.8,
                    "probabilities": {"yes": 0.9, "no": 0.1},
                },
            },
            "usage": {"input_tokens": 1, "output_tokens": 0},
        }
    )
    questions = {"danger": {"type": "noul", "instructions": "Danger?"}}
    answers = sarvam.decide({"worker_said": "हाँ"}, questions)
    assert answers == {"danger": 0.9, "answer": {"yes": 0.9, "no": 0.1}}
    assert seen[0].url == "https://api.sarvam.ai/v2/systemone"
    assert json.loads(seen[0].content) == {
        "model": "sarvam-prism", "state": {"worker_said": "हाँ"}, "questions": questions,
    }


def chat_answer(content):
    message = {"role": "assistant", "content": content, "refusal": None}
    choice = {"index": 0, "finish_reason": "stop", "message": message, "logprobs": None}
    return {"id": "1", "object": "chat.completion", "created": 1, "model": "sarvam-105b", "choices": [choice]}


def test_extract():
    sarvam, seen = connect(chat_answer(json.dumps(RECORD)))
    assert sarvam.extract("rules", "आधा दिन", AttendanceShape).part == "half"
    body = json.loads(seen[0].content)
    assert seen[0].url == "https://api.sarvam.ai/v2/chat/completions"
    assert body["model"] == "sarvam-105b"
    assert "reasoning_effort" in body and body["reasoning_effort"] is None
    assert "overtime_minutes" in body["messages"][0]["content"]
    schema = body["response_format"]["json_schema"]["schema"]
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(RECORD)


@pytest.mark.parametrize("content", ["not json", "{}", "[]", None])
def test_unusable_record_is_an_error(content):
    sarvam, _ = connect(chat_answer(content))
    with pytest.raises(SarvamUnavailable):
        sarvam.extract("rules", "आधा दिन", AttendanceShape)


def test_a_summary_of_only_dots_is_not_kept():
    sarvam, _ = connect(chat_answer(json.dumps({"summary": "...", "summary_en": "..."})))
    with pytest.raises(SarvamUnavailable):
        sarvam.extract("rules", "गड्ढा खुला है", NoteShape)


def test_speak():
    sarvam, seen = connect({"request_id": "1", "audios": ["UklGRg=="]})
    assert sarvam.speak("ନମସ୍କାର", "od-IN") == ["UklGRg=="]
    body = json.loads(seen[0].content)
    assert seen[0].url == "https://api.sarvam.ai/text-to-speech"
    assert body == {
        "text": "ନମସ୍କାର", "language_code": "od-IN", "model": "bulbul:v4-flash",
        "speaker": "subhashree_or_customer", "enable_preprocessing": True,
        "output_audio_codec": "wav",
    }


def test_failure_never_logs_the_key(caplog):
    sarvam, _ = connect({"error": {"message": "test-key is bad"}}, status=403)
    with pytest.raises(SarvamUnavailable):
        sarvam.speak("नमस्ते", "hi-IN")
    assert "403" in caplog.text and "test-key" not in caplog.text


def test_empty_key_makes_no_request():
    with pytest.raises(SarvamUnavailable):
        Sarvam("").speak("नमस्ते", "hi-IN")


def test_typed_words_in_the_letters_of_their_language():
    answer = {"request_id": "1", "language_code": "mr-IN", "script_code": "Latn", "transliterated_text": " उद्या सुट्टी पाहिजे ", "source_language_code": "mr-IN"}
    sarvam, seen = connect(answer)
    heard = sarvam.in_letters("udya sutti pahije")
    assert (heard.text, heard.language) == ("उद्या सुट्टी पाहिजे", "mr-IN")
    assert [str(request.url) for request in seen] == ["https://api.sarvam.ai/text-lid", "https://api.sarvam.ai/transliterate"]
    body = json.loads(seen[1].content)
    assert (body["input"], body["source_language_code"], body["target_language_code"]) == ("udya sutti pahije", "mr-IN", "mr-IN")


def test_english_words_keep_their_letters():
    sarvam, seen = connect({"request_id": "1", "language_code": "en-IN", "script_code": "Latn"})
    assert sarvam.in_letters("two helmets").text == "two helmets" and len(seen) == 1


def test_translate():
    answer = {"request_id": "1", "translated_text": "बाहर आओ", "source_language_code": "en-IN"}
    sarvam, seen = connect(answer)
    assert sarvam.translate("Come out", "en-IN", "hi-IN") == "बाहर आओ"
    assert seen[0].url == "https://api.sarvam.ai/translate"
    assert json.loads(seen[0].content) == {
        "input": "Come out", "source_language_code": "en-IN", "target_language_code": "hi-IN",
        "model": "mayura:v1",
    }


@pytest.mark.parametrize(
    ("main", "told"),
    [
        ("The railing is loose", "The railing is loose"), ("", "from Mayura"), ("रेलिंग ढीली है", "from Mayura"),
        (500, "from Mayura"),
    ],
)
def test_a_workers_words_are_translated_whole_or_by_mayura(monkeypatch, main, told):
    monkeypatch.setattr("app.sarvam.RETRY_AFTER", 0)

    def server(request):
        if request.url.path == "/translate":
            answer = {"request_id": "1", "translated_text": "from Mayura", "source_language_code": "hi-IN"}
            return httpx.Response(200, json=answer)
        if main == 500:
            return httpx.Response(500, json={})
        assert "English" in json.loads(request.content)["messages"][1]["content"]
        return httpx.Response(200, json=chat_answer(json.dumps({"translation": main})))

    sarvam = Sarvam("test-key", httpx_client=httpx.Client(transport=httpx.MockTransport(server)))
    assert sarvam.retell("रेलिंग ढीली है", "hi-IN", "en-IN") == told


TIMES = {"created_at": "2026-12-25T00:00:00Z", "updated_at": "2026-12-25T00:00:05Z"}


def test_read_challan():
    sarvam, seen = connect({"job_id": "job-1", "status": "pending", "run_id": "run-1"})
    assert sarvam.read_challan(b"photo", "image/jpeg") == "job-1"
    assert seen[0].url == "https://api.sarvam.ai/doc-ai/v1/job/extract"
    for part in (b"photo", b"image/jpeg", b"en-IN", b'"quantity"'):
        assert part in seen[0].content


@pytest.mark.parametrize(("status", "answer"), [("processing", None), ("failed", {})])
def test_challan_that_is_not_ready(status, answer):
    usage = {"pages_total": 1, "pages_processed": 0, "pages_succeeded": 0, "pages_failed": 0}
    job = {"job_id": "job-1", "status": status, "usage": usage} | TIMES
    sarvam, seen = connect(job)
    found = sarvam.challan_result("job-1")
    assert (found.result if found else None) == answer
    assert [request.url.path for request in seen] == ["/doc-ai/v1/job/job-1/status"]


def test_challan_that_is_ready():
    usage = {"pages_total": 1, "pages_processed": 1, "pages_succeeded": 1, "pages_failed": 0}
    result = {"supplier": "Shree Traders", "items": [{"name": "Cement", "quantity": 50, "unit": "bags"}]}
    job = {
        "job_id": "job-1", "status": "completed", "type": "extract", "usage": usage, "result": result,
        "annotations": {"supplier": {"confidence": 0.9, "sources": []}}, "version": 1, **TIMES,
    }
    sarvam, seen = connect(job)
    assert sarvam.challan_result("job-1").result == result
    assert seen[1].url.path == "/doc-ai/v1/job/job-1/results"


def test_dictate_uses_its_own_code_for_odia():
    usage = {"audio_duration_s": 1.0, "words": 1}
    answer = {
        "request_id": "1", "model": "dictate-v1", "transcript": "x", "text": " x. ", "usage": usage,
        "language_code": "or-IN", "corrections": [], "degraded": None,
    }
    sarvam, seen = connect(answer)
    heard = sarvam.dictate(b"sound", "audio/webm")
    assert (heard.text, heard.language) == ("x.", "od-IN")
    assert seen[0].url == "https://api.sarvam.ai/v2/dictate"
    assert b"auto" in seen[0].content and b"audio/webm" in seen[0].content


def test_nested_shapes_are_written_in_place():
    schema = plain_schema(DailyReportShape)
    assert "$ref" not in json.dumps(schema) and "$defs" not in schema
    assert schema["properties"]["people"]["items"]["properties"]["count"]["type"] == "integer"
