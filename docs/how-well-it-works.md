# How well it works

What Site Khabar gets right in 10 languages. My own test: 69 of 70 spoken sentences became the right record, and all 30 dangers were noticed. [How it was checked](#how-it-was-checked) is at the end.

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

### The misses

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

People do not speak in clean sentences. They begin with okay, wish for something in a roundabout way, change their mind or only say no. So I had 285 such turns written in 10 Indian languages and English, with the right answer set down before anything was asked.

| Turns understood right | Open part | Closed part | New part |
| --- | --- | --- | --- |
| When first asked | | **66 of 73** | **51 of 66** |
| Today | 140 of 146 | 70 of 73 | 62 of 66 |

- **Only the counts of these turns were kept**, not the raw answers.
- One right answer of the closed part was changed after the first try: a vehicle for tomorrow is a request to the manager. This counts only in the row Today.
- **The first row counts for sentences the app does not know.** The rules were changed after the closed part and the new part were first asked.
- **The new part is harder on purpose.** It has six turns for each language about things that are hard to sort: a vehicle for tomorrow, whether an advance was approved, and when someone came and left.
- **On 28 December I wrote 44 new ones of the hard kinds**, four in each language: **38 of 44** were right when first asked. In the other six the agent asks once more, and nothing wrong is saved.

## Nothing a caller says is lost

A complaint often comes in half a sentence, in the middle of something else. So I wrote 100 short, messy sentences in the 10 languages, in English and in Hindi mixed with English: abuse, wages that did not come, theft, a sick child, no water, noise, two things at once. The right outcome was set down before anything was asked.

Each sentence is a whole call, up to the last yes. It counts only if the manager gets all of it, or the agent asks again, and if nothing is noted that nobody said.

| Whole calls | New to the app? | Right |
| --- | --- | --- |
| 32 sentences, at the first try | Yes | **30 of 32** |
| 68 sentences | No, I used them while building | 68 of 68 |
| 42 of the 68 from a phone nobody knows, with the ID said only afterwards | No, I used them while building | 42 of 42 |

**30 of 32 is the result for new sentences.** After that first try I added one question, and since then all 32 are right. The 68 only show that what was repaired stays repaired. Gujarati, Kannada, Malayalam, Punjabi and Odia have only one or two sentences each here.

## Danger or everyday talk

"I need an advance for medicine" is no danger, and "he fell, bring medicine" is one. The 70 sentences, the 329 turns of plain talk, and 88 more about medicine and money in 11 languages, were asked about danger alone.

| What was checked | Right |
| --- | --- |
| Danger noticed | 91 of 91 |
| No false alarm | 394 of 396 |

The two false alarms, about torn gloves in Bengali and a broken helmet in Malayalam, end with a no: the agent only asks whether to alert the manager.

## Said and misheard

The agent reads everything back before the yes, so the worker can say no. These are the kinds of sentences to listen for.

- **Times:** "half past seven" in Kannada is written down as seven, and "I came at eight and left at six" in Odia puts six in the place of eight.
- **Two things in one sentence:** in Marathi, "six bags of cement and a ladder" was saved as cement twice. In English, "put half day for me today, and tell them the room has no light" is noted as a half day and also as a leave.
- **A question about an advance** in Odia is answered, and also passed to the manager.
- **A danger and what it could do**, such as "someone could fall", can become two reports.
- **Suppliers, in the demo:** 42 of 47 typed answers were read right. "Yes, but only if you confirm the order right now" was taken for an advance.
- **Mayura** changed the meaning of some warnings. So a worker's own words go to Sarvam 105B first, and to Mayura only if that fails.

## Run it again

```sh
uv run python -m evals.ask main --at-most 40       # spends credits, and stops at this many rupees
uv run python -m evals.ask separate --at-most 15
uv run python -m evals.talk all --at-most 9      # the plain talk
uv run python -m evals.nothing_lost --at-most 4  # nothing a caller says is lost
uv run python -m evals.nothing_lost --at-most 2 --cases evals/nothing_lost_new.toml
uv run python -m evals.nothing_lost --at-most 4 --unknown  # from a phone nobody knows
uv run python -m evals.dangers --at-most 4       # danger or everyday talk
uv run python -m evals.table                       # free, writes the tables above again
```

The [raw answers](../evals/answers) to the 70 sentences and the danger check are kept. Of the plain talk and the messy sentences only the counts were kept. Times, prices and a loud site are in [Benchmarks](benchmarks.md).

## How it was checked

- **The voices** are made by computer, clear and without noise. Real voices on a site can give other results. The [noise test](benchmarks.md#on-a-loud-site) adds an engine, wind and a hammer to the same recordings.
- **The words** are mine. No native speaker has checked them. The set is small, so one miss moves a number a lot, and the same sentence can get another answer on another day.
- **Plain talk** is typed, so mishearing is only in it where it was written in.
- **Main set:** 50 sentences, five for each language: a day with overtime, a danger, an advance, helmets, and two things in one sentence. Also 20 answers to a record that was read back.
- **Separate set:** 20 other sentences and 10 unclear answers.
- The sentences and the right answers were [written](../evals/sentences.toml) and committed before any model was asked. They were not changed after that.
- I worked on the app with these 70 sentences in view, so their results are not from unseen sentences. In the first run 63 of 70 became the right record. [Plain talk](#plain-talk) has the unseen part.
- The rules for telling a danger from everyday talk were made with some of its sentences in view.
- **Facts count, not only words:** the number, the floor, the item, broken or not, today or tomorrow. One missing fact makes the whole sentence a miss.
- The list of right words is strict. "Tomorrow off" counts as a miss because the list says leave, day off or holiday, and "handrail" is a miss where the list says rail.
