# Benchmarks

How often each Sarvam product is right on the job it has here, how long it takes and what it costs, and then the same for Site Khabar as a whole.

**Read this first.** All speech is made by computer. I wrote the sentences and the right answers myself, and no native speaker has checked them. The sets are small, so one miss moves a number a lot. This is not an independent test, and real voices on a real site will do worse.

## Each Sarvam product

The first eight rows use the [70 sentences in ten languages](how-well-it-works.md). The others use [their own cases](../evals/more.toml), written before the first run and not changed after it. Slow means that 19 of 20 were faster, or the slowest one where there are fewer than 20. The price comes from Sarvam's public list for pay as you go, without tax, for the average request in these checks.

<!-- products: written by evals/benchmarks.py -->

| Product | Its job here | Right | Middle | Slow | Price of one use |
| --- | --- | --- | --- | --- | --- |
| Saaras v4 | Hears every fact in a sentence | 68 of 70 | 0.6 s | 0.8 s | 2.6 paise |
| Sarvam Prism | Finds the topic | 70 of 70 | 0.2 s | 0.4 s | 0.49 paise |
| Sarvam Prism | Notices a danger | 30 of 30 | same | same | same request |
| Sarvam Prism | Gives no false alarm | 40 of 40 | same | same | same request |
| Sarvam Prism | Understands the answer to "are you safe?" | 22 of 22 | 0.3 s | 0.4 s | as above |
| Sarvam 105B | Splits a sentence and fills in every field | 69 of 70 | 0.3 s | 0.5 s | 0.88 paise |
| Gemma 4 on Token Factory | The same, as the backup | 70 of 70 | 0.5 s | 0.8 s | 2.6 paise |
| Mayura v1 | Keeps the meaning in English | 64 of 70 | 0.9 s | 1.0 s | 9.3 paise |
| Bulbul v4 Flash | Says a line that is heard back right | 30 of 30 | not kept | not kept | ₹0.18 |
| Dictate | Writes down every fact in a sentence | 49 of 50 | 0.7 s | 0.9 s | 2.8 paise |
| Document AI | Reads a whole delivery paper right | 6 of 6 | 4.0 s | 5.0 s | ₹1.00 |
| Voice cloning | Says a line that is heard back right | 10 of 10 | 2.5 s | 3.2 s | ₹0.17 |

<!-- products: end -->

- **Bulbul and voice cloning** are judged by what Saaras hears in their sound. That says that the words are clear, not that the voice is pleasant or like the person. The sample for the cloned voice was itself a computer voice.
- **Document AI** read six made-up delivery papers: clear, in Hindi, tilted, blurred, sideways and in a font like handwriting. Real handwriting and crumpled paper were not tried. Its time includes waiting, and the app looks once a second.
- **Voice Agents** cannot be judged from here. In 6 real test calls there were 20 exchanges, with 11 seconds in the middle from one answer to the next. That includes the agent reading the answer aloud and the person talking. How long the agent itself took is not kept.

### On a loud site

The same 70 recordings, made worse: only the pitches a phone line carries, 8,000 samples a second, and the noise of an engine, wind and a hammer.

<!-- noise: written by evals/benchmarks.py -->

| Sound | Every fact heard | Danger noticed | No false alarm |
| --- | --- | --- | --- |
| Clean recording | 68 of 70 | 30 of 30 | 40 of 40 |
| Phone line, quiet | 68 of 70 | 30 of 30 | 40 of 40 |
| Phone line, voice 10 dB above the noise | 68 of 70 | 30 of 30 | 40 of 40 |
| Phone line, noise as loud as the voice | 67 of 70 | 30 of 30 | 40 of 40 |

<!-- noise: end -->

The noise is made by computer too. A hammer leaves short gaps in which the voice is clear, so other people talking nearby or a bad signal can be much harder. Neither was tried.

## Site Khabar itself

### Questions in one call

First every thing was read back with its own question. Now things are noted without a question, and one yes at the end saves all of it. A danger is still asked about at once.

<!-- questions: written by evals/benchmarks.py -->

| Call | Way of talking | Calls | Saved right | Answers to give | Of these, yes | Most answers in one call |
| --- | --- | --- | --- | --- | --- | --- |
| One thing told | a question for each thing | 50 | 48 of 50 | 1.1 | 1.1 | 3 |
| One thing told | one yes at the end | 50 | 50 of 50 | 2.0 | 1.0 | 2 |
| Two things told | a question for each thing | 20 | 18 of 20 | 1.9 | 1.9 | 2 |
| Two things told | one yes at the end | 20 | 20 of 20 | 2.5 | 1.5 | 3 |

<!-- questions: end -->

- **With one thing to tell, the new way asks for one more answer**, because "anything else?" comes before the yes. That is the price for not asking about each thing.
- **With two things, fewer yes answers are needed**, 1.5 and not 1.9. The half is the danger, which keeps its own question. With more things in one call the difference grows, but that was not measured.
- The calls are short and tidy. Real callers stop, repeat and change their mind.

### A whole call, and the console

From the first word to the saved record, in the browser, on one laptop. The replies are ready recordings where possible, so speaking all of them fresh is the most it can cost. A phone call also costs what Sarvam asks for Voice Agents, from 3 rupees a minute. The pages were opened with the full sample data of the demo, without a network in between.

<!-- itself: written by evals/benchmarks.py -->

| What | Samples | Right, or middle | Slow end |
| --- | --- | --- | --- |
| From speech to the right saved record | 70 | 70 of 70 |  |
| Danger noticed on the way | 30 | 30 of 30 |  |
| A correction such as "no, 3000" is saved, and only once | 20 | 19 of 20 |  |
| Thinking time in a whole call | 70 | 1.6 s | 2.2 s |
| Thinking time for one answer | 220 | 0.3 s | 1.4 s |
| Price of the models in a call | 70 | 6.7 paise | ₹0.11 |
| Price of speaking all replies fresh | 70 | ₹0.44 | ₹0.64 |
| A page comes from the server | 180 | 8 ms | 12 ms |
| A page is ready, first visit | 18 | 54 ms | 84 ms |
| A page is ready, later visits | 180 | 27 ms | 39 ms |
| Sent for a page, first visit | 18 | 592 kB | 1107 kB |

<!-- itself: end -->

## What went wrong

The misses in the newer cases. Those of the 70 sentences are in [How well it works](how-well-it-works.md).

<!-- misses: written by evals/benchmarks.py -->

| Where | Said | What went wrong |
| --- | --- | --- |
| Correction, Marathi | मला दोन हेलमेट पाहिजेत / दोन नाही, तीन हेलमेट | count is 1 |
| Dictate, Marathi | आज पूर्ण दिवस काम केलं आणि एक तास ओव्हरटाइम केला | wrote "आज पूर्ण दिवस काम केलं आणि एक तास ओव्हरटाईम केला.", without ओव्हरटाइम |

<!-- misses: end -->

- **"Not two, three helmets" was understood as one helmet**, in Marathi. The line read "one helmet" back before the yes, so the worker could have said no.
- **Dictate wrote overtime with another spelling** than my list has. A reader would not notice it.
- **The whole calls were run twice more after a fix, on sentences I had already seen.** First a longer yes such as "yes, that is all right" was sometimes taken for something new. Then one call of 70 counted as wrong, because the line asked how many days off "tomorrow off" means. Both are fixed, so 70 of 70 is not a result on fresh sentences.

## Run it again

```sh
uv run python -m evals.ask main --at-most 40        # spends credits, and stops at this many rupees
uv run python -m evals.ask separate --at-most 15
uv run python -m evals.more --at-most 20            # spends credits, needs ffmpeg and Chrome
uv run python -m evals.pages                        # free
uv run python -m evals.benchmarks                   # free, writes the tables above again
```

The [raw answers](../evals/answers) are kept.
