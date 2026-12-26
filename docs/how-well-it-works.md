# How well it works

A small check of the Sarvam models on the job they have here, in ten languages.

**Read this first.** The speech is made by computer, clear and without noise. The set is small, I wrote it myself, and no native speaker has checked it. It is not an independent test. Real voices on a real site will do worse.

## How it was checked

- **Main set:** 50 sentences, five for each language: a day with overtime, a danger, an advance, helmets, and two things in one sentence. Also 20 answers to a record that was read back.
- **Separate set:** 20 other sentences and 10 unclear answers.
- The sentences and the right answers were [written](../evals/sentences.toml) and committed before any model was asked. They were not changed after that.
- **Facts count, not only words:** the number, the floor, the item, broken or not, today or tomorrow. One missing fact makes the whole sentence a miss.
- The list of right words is strict. "Tomorrow off" counts as a miss because the list says leave, day off or holiday, and "handrail" is a miss where the list says rail.

## Results

<!-- Written by evals/table.py -->

Last asked on 2026-12-26. These answers cost about 44 rupees.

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

| Step | Middle | Slow |
| --- | --- | --- |
| Saaras, hearing | 0.6 | 0.9 |
| Prism, sorting | 0.2 | 0.4 |
| Sarvam 105B, one request | 0.3 | 0.5 |
| Gemma 4, one request | 0.5 | 0.8 |
| Mayura, one sentence | 0.9 | 1.0 |
| Whole answer to one sentence, before it is spoken | 1.3 | 1.9 |

<!-- End -->

## The first run, and what I changed

This is the second run. The first one, on the same day, found these faults:

- **My check sent too many requests at once.** Sarvam refused some, and they were counted as wrong answers of Sarvam 105B: 30 of 50 and 13 of 20 for the fields. The second run asks more slowly and asks a refused request again.
- **"I need leave tomorrow" led to one more question**, because the last day was left open. One named day now counts as one day.
- **One accident became two reports**, such as "he fell" and "his head is hurt". They now stay together more often.
- **A model once wrote only dots as the summary**, and it was saved. The backup model is now asked instead.

The changes were tried on other sentences, but some of the faults were first seen in the separate set. So its second run is no longer a test on fully unseen sentences. In the first run the whole path was right for 49 of 50 in the main set and 14 of 20 in the separate set. No danger was missed in either run.

What was sorted, the answers and the whole path were asked once more with the way of talking that the line has now: things are noted, a danger is asked about at once, and one yes at the end saves all of it. The whole path was then asked again, after a longer yes such as "yes, that is all right" had sometimes led to one more question. In that run 69 of 70 were right: the line asked how many days "tomorrow off" is. Now the app decides that itself, and the separate set was asked once more. So these numbers are not from unseen sentences.

Later on 26 December the app learned to understand plain talk, and the whole path was asked once more on the version that was live then. 69 of 70 were right, one less than before. The miss is an Odia sentence with two requests: the line asked from which day the leave is, the caller said that this was all, and the sentence went to the manager as a message instead of two records.

## Plain talk

People do not speak in clean sentences. They begin with okay, wish for something in a roundabout way, change their mind or only say no. So I had 219 such turns written, 42 each in Hindi and Marathi and 15 in each other language, with the right answer set down before anything was asked. A third of them stayed closed while I worked on the app.

| Turns understood right | Open part | Closed part |
| --- | --- | --- |
| The live version before | 79 of 146 | 37 of 73 |
| Now, the closed part seen for the first time | 138 of 146 | **66 of 73** |
| After one more repair, made for faults in the open part | 143 of 146 | 69 of 73 |

66 of 73 is the unseen score. The 69 came later, when the closed part was no longer new to the app. The last row counts two open turns that were wrong in the full run and right when asked once more, after I took one change out again. The turns are typed, so mishearing is only in them where it was written in. No native speaker has checked them, and five closed turns for a small language say little.

What still goes wrong:

- "Was the advance I asked for approved?" in Bengali is taken for a question about pay and passed to the manager.
- "I came at eight in the morning and left at six in the evening" was not understood in Marathi. The line asks for the times again.
- "I need a vehicle tomorrow" is taken for news about the ride to the site.
- Overtime told next to the day can also land in Requests, so the manager sees it twice.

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
uv run python -m evals.table                       # free, writes the tables above again
```

The [raw answers](../evals/answers) are kept, with those of the first run. Everything on this page, with all runs, cost about 87 rupees of credits. Times, prices and a loud site are in [Benchmarks](benchmarks.md).
