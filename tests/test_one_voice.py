"""The agent sounds like one person, a woman, in every language. Bengali, Odia, English and the southern languages say "I" the same way for everyone."""

import re
import tomllib

import pytest

from app.config import ROOT
from app.languages import LANGUAGES, VOICES

END = r"(?=[\s।.,?!]|$)"
AS_A_MAN = {
    "hi-IN": rf"\S*(?:[ूऊ]ँगा|ता हूँ|(?:रहा|गया|चुका|आया|पाया|सका) हूँ){END}|(?:समझ गया|पाया|सका|सकता)(?=[।.,?!]|$)",
    "mr-IN": rf"\S*तो आहे{END}|(?<!\S)मी [^.।?!]*\S+तो{END}|(?<!होऊ )शकतो{END}|\S*[लत]ो आहे{END}|समजलो{END}",
    "gu-IN": rf"(?:[યત]ો|રહ્યો|ગયો) છું{END}|શક(?:તો|્યો) નથી|\S*[યત]ો છું{END}|સમજી ગયો{END}",
    "pa-IN": rf"\S*(?:ਾਂਗਾ|[ਦਤ]ਾ ਹਾਂ|(?:ਰਿਹਾ|ਗਿਆ|ਚੁੱਕਾ) ਹਾਂ){END}|ਸਮਝ ਗਿਆ{END}|(?:ਸਕਿਆ|ਸਕਦਾ|ਪਾਇਆ)(?=[।.,?!]|$)",
}
# Of the voices for these languages only these sound like a woman.
WOMEN = {"simran", "roopa", "ishita", "pooja", "chaitra", "anagha", "meenakshi", "kavitha", "subhashree"}


def lines(words):
    for key, line in words.items():
        if isinstance(line, dict):
            yield from lines(line)
        else:
            yield from ((key, one) for one in ([line] if isinstance(line, str) else line) if isinstance(one, str))


@pytest.mark.parametrize("code", AS_A_MAN)
def test_no_line_speaks_as_a_man(code):
    spoken = list(lines(LANGUAGES[code]["say"]))
    assert len(spoken) > 200
    assert [(key, line) for key, line in spoken if re.search(AS_A_MAN[code], line)] == []


@pytest.mark.parametrize("code", AS_A_MAN)
def test_the_calling_agent_speaks_as_the_same_woman(code):
    """The work round, the calls to suppliers and the news."""
    words = {"round": tomllib.loads((ROOT / f"app/words/work_round/{code}.toml").read_text("utf-8")).get("say", {})}
    for name in ("suppliers", "khabar"):
        whole = tomllib.loads((ROOT / f"app/words/{name}.toml").read_text("utf-8"))
        words |= {f"{name} {key}": part[code] for key, part in whole.items() if isinstance(part, dict) and code in part}
        words |= {f"{name} own": whole[code]} if code in whole else {}
    spoken = [(f"{part} {key}", line) for part, some in words.items() for key, line in lines(some if isinstance(some, dict) else {"": some})]
    assert len(spoken) > 40
    assert [(key, line) for key, line in spoken if re.search(AS_A_MAN[code], line)] == []


@pytest.mark.parametrize("code, line", [
    ("hi-IN", "मैं सुन रहा हूँ, बताइए।"), ("hi-IN", "मैं पहचान नहीं पाया।"), ("hi-IN", "ठीक है, लिखूँगा।"), ("hi-IN", "बोलकर नहीं सुना सकता।"), ("hi-IN", "समझ गया"),
    ("mr-IN", "मी ऐकतो आहे, सांगा."), ("mr-IN", "मागणी मॅनेजरला पाठवतो आहे, ते तुम्हाला सांगतील."), ("mr-IN", "मी सांगू शकतो."),
    ("gu-IN", "હું ઓળખી શક્યો નથી."), ("gu-IN", "સંભળાવી શકતો નથી."), ("gu-IN", "સમજી ગયો"), ("gu-IN", "હું સાંભળી રહ્યો છું."),
    ("pa-IN", "ਮੈਂ ਸੁਣ ਰਿਹਾ ਹਾਂ, ਦੱਸੋ।"), ("pa-IN", "ਤੁਹਾਡੀ ਗੱਲ ਲਿਖਾਂਗਾ।"), ("pa-IN", "ਮੈਂ ਪਛਾਣ ਨਹੀਂ ਸਕਿਆ।"), ("pa-IN", "ਸਮਝ ਗਿਆ"),
])  # fmt: skip
def test_the_check_knows_the_male_form(code, line):
    assert re.search(AS_A_MAN[code], line)


def test_every_language_has_the_voice_of_a_woman():
    assert {code: voice for code, voice in VOICES.items() if voice.partition("_")[0] not in WOMEN} == {}
