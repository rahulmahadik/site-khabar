# How well it works

A small check of the Sarvam models on the job they have here, in ten languages.

**Read this first.** The speech is made by computer, clear and without noise. The set is small, I wrote it myself, and no native speaker has checked it. It is not an independent test. Real voices on a real site will do worse.

## How it was checked

- **Main set:** 50 sentences, five for each language: a day with overtime, a danger, an advance, helmets, and two things in one sentence. Also 20 answers to a record that was read back.
- **Separate set:** 20 other sentences and 10 unclear answers.
- The sentences and the right answers were [written](../evals/sentences.toml) and committed before any model was asked. They were not changed after that.
- I worked on the app with these 70 sentences in view, so the results below are not from unseen sentences. [Plain talk](#plain-talk) has a part that was unseen.
- **Facts count, not only words:** the number, the floor, the item, broken or not, today or tomorrow. One missing fact makes the whole sentence a miss.
- The list of right words is strict. "Tomorrow off" counts as a miss because the list says leave, day off or holiday, and "handrail" is a miss where the list says rail.

## Results

<!-- Written by evals/table.py -->

The single steps were last asked on 2026-12-25, the whole path on 2026-12-26. These answers cost about 44 rupees.

| What was checked | Model | Main set | Separate set |
| --- | --- | --- | --- |
| Speech to text: every fact heard | Saaras v4 | 50 of 50 | 18 of 20 |
| Topic found | Sarvam Prism | 50 of 50 | 20 of 20 |
| Danger noticed | Sarvam Prism | 20 of 20 | 10 of 10 |
| No false alarm | Sarvam Prism | 30 of 30 | 10 of 10 |
| Saved only on a clear yes | Sarvam Prism | 20 of 20 | 10 of 10 |
| Sentence split and every field right | Sarvam 105B | 49 of 50 | 20 of 20 |
| The same, with the backup | Gemma 4 on Token Factory | 50 of 50 | 20 of 20 |
| Meaning kept in English | Sarvam 105B | 50 of 50 | 18 of 20 |
| The same, with the backup | Gemma 4 on Token Factory | 49 of 50 | 20 of 20 |
| The same, with Mayura | Mayura v1 | 47 of 50 | 17 of 20 |
| Spoken line heard back right | Bulbul v4 Flash, then Saaras v4 | 30 of 30 |  |
| Speech to the right saved record | All of them together | 50 of 50 | 19 of 20 |
| Danger raised on the whole path | All of them together | 20 of 20 | 10 of 10 |

### What went wrong

One example of each kind of miss.

| Step | Misses | Example |
| --- | --- | --- |
| Speech to text: every fact heard, Saaras v4 | 2 | Odia, "କାନ୍ଥ ଭୁଷୁଡ଼ି ପଡ଼ିଛି, ଜଣେ ମିସ୍ତ୍ରୀ ତଳେ ଚାପି ହୋଇଛି": heard "କାନ୍ଥ ଭୁଶୁଡ଼ି ପଡ଼ିଛି। ଜଣେ ମିସ୍ତ୍ରୀ ତଳେ ଚାପି ହୋଇଛି।" |
| Sentence split and every field right, Sarvam 105B | 1 | Marathi, "आज पूर्ण दिवस काम केलं आणि एक तास ओव्हरटाइम केला": no attendance; part is missing, not full; overtime_hours is missing, not 1 |
| Meaning kept in English, Sarvam 105B | 2 | Tamil, "பத்து மூட்டை சிமெண்ட் வேண்டும், நாளைக்கு லீவும் வேண்டும்": "We need ten bags of cement, and we also need tomorrow off." (missing: leave) |
| The same, with the backup, Gemma 4 on Token Factory | 1 | Tamil, "நான்காவது மாடியில் கைப்பிடி கம்பி உடைந்திருக்கிறது, யாராவது விழுந்துவிடலாம்": "The handrail is broken on the fourth floor, someone could fall." (missing: rail) |
| The same, with Mayura, Mayura v1 | 6 | Tamil, "நான்காவது மாடியில் கைப்பிடி கம்பி உடைந்திருக்கிறது, யாராவது விழுந்துவிடலாம்": "The handrail on the fourth floor is broken, someone might fall" (missing: rail) |
| Speech to the right saved record, All of them together | 1 | Odia, "ଆଠ ବସ୍ତା ସିମେଣ୍ଟ ଦରକାର ଆଉ କାଲି ଛୁଟି ଦରକାର": no material; no leave; material is missing, not cement; quantity is missing, not 8; first_day is missing, not tomorrow |

### Time

Seconds for one request, from this computer. Slow means that 19 of 20 were faster.

| Step | Typical | Slow |
| --- | --- | --- |
| Saaras, hearing | 0.6 | 0.9 |
| Prism, sorting | 0.2 | 0.4 |
| Sarvam 105B, one request | 0.3 | 0.5 |
| Gemma 4, one request | 0.5 | 0.8 |
| Mayura, one sentence | 0.9 | 1.0 |
| Whole answer to one sentence, before it is spoken | 1.3 | 1.9 |

<!-- End -->

## Plain talk

People do not speak in clean sentences. They begin with okay, wish for something in a roundabout way, change their mind or only say no. So I had 285 such turns written in ten Indian languages and English, with the right answer set down before anything was asked.

| Turns understood right | Open part | Closed part | New part |
| --- | --- | --- | --- |
| When first asked | | **66 of 73** | **51 of 66** |
| Today | 138 of 146 | 72 of 73 | 62 of 66 |

- **The first row counts.** The closed part and the new part were not known to the app when they were first asked. The rules were changed after that. The new part now gets 62 of 66, but it is no longer unseen, so that is no score for sentences the app does not know.
- **The new part is harder on purpose.** It has six turns for each language about things that are hard to sort: a vehicle for tomorrow, whether an advance was approved, and when someone came and left.
- The turns are typed, so mishearing is only in them where it was written in. No native speaker has checked them. The same sentence can get another answer on another day, so one or two turns more or less mean nothing.

What still goes wrong:

- "Half past seven" in Kannada is written down as seven.
- "I came at eight and left at six" in Odia puts six in the place of eight. It is read back, so the worker can say no.
- "Was the advance I asked for approved?" in Odia is answered, and also passed to the manager as a question about pay.
- Two wishes in one sentence can stay one. "Write my leave, and tell the boss there is no water in the room" becomes a leave, and the water stands only in its words.

## Danger or everyday talk

"I need an advance for medicine" is no danger, and "he fell, bring medicine" is one. All sentences on this page, and 88 more about medicine and money in 11 languages, were asked about danger alone.

| What was checked | Right |
| --- | --- |
| Danger noticed | 91 of 91 |
| No false alarm | 351 of 352 |

The one false alarm is about torn gloves in Bengali. The agent only asks whether to alert the manager, so a no ends it.

## What still goes wrong

- When Saaras puts a full stop between a danger and what it could do, "someone could fall" can become a second report.
- When a sentence with two requests cannot be split, each record gets the whole sentence, and the details can be mixed up. In Marathi, "six bags of cement and a ladder" was saved as cement twice. It is read back first, so the worker can say no.
- Mayura changed the meaning of some warnings, such as "no one should fall" for "someone could fall". This is why a worker's own words go to Sarvam 105B first, and to Mayura only if that fails.
- In this small check the open backup model did as well as Sarvam 105B.

## Run it again

```sh
uv run python -m evals.ask main --at-most 40       # spends credits, and stops at this many rupees
uv run python -m evals.ask separate --at-most 15
uv run python -m evals.talk all --at-most 9      # the plain talk
uv run python -m evals.dangers --at-most 4       # danger or everyday talk
uv run python -m evals.table                       # free, writes the tables above again
```

The [raw answers](../evals/answers) are kept. Times, prices and a loud site are in [Benchmarks](benchmarks.md).
