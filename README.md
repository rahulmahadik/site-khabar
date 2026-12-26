<div align="center">

<img src="docs/images/banner.webp" alt="Site Khabar. Workers speak in their own language. The building site gets a clear record." width="100%">

[![Tests](https://img.shields.io/github/actions/workflow/status/rahulmahadik/site-khabar/tests.yml?branch=main&label=Tests)](https://github.com/rahulmahadik/site-khabar/actions/workflows/tests.yml) ![Python 3.15](https://img.shields.io/badge/Python-3.15-3776AB?logo=python&logoColor=white) ![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white) ![SQLite](https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white) ![Sarvam AI](https://img.shields.io/badge/Sarvam_AI-F5A300) ![10 Indian languages and English](https://img.shields.io/badge/10_Indian_languages-and_English-B0231B) [![MIT licence](https://img.shields.io/badge/Licence-MIT-586679)](LICENSE)

Built for the [Sarvam Year-End Hackathon 2026](https://www.sarvam.ai/year-end-hackathon), Stop Procrastinating track, solo.

**[Try the live demo][demo], no sign up · [Watch the film][film] · [How it works](#how-it-works) · [Run it yourself](#run-it-yourself) · [Guides](#guides)**

</div>

[![Watch the film, 1 minute 59 seconds](docs/images/film.webp)][film]

*A made-up site with made-up people. All voices are Sarvam Bulbul, and the emergency calls in it are simulated. Short of time? [The danger alert in 15 seconds][clip].*

## What it is

- **A voice AI agent for construction sites.** A worker calls and talks, in ten Indian languages or English.
- **It does the job at once.** Attendance, a leave or an advance is not put off until someone finds the register.
- **What needs a person stays in sight** until someone deals with it, and a danger comes first.
- **In an emergency it asks every worker one thing: are you safe?** Only a clear yes counts, and who needs help is on top. So far this ran only with made-up calls.

It cannot make a site safe. It writes a spoken warning down with a time and keeps it open until a person closes it. [Why it matters](docs/why-it-matters.md).

## One call

| | In Hindi | In English |
| --- | --- | --- |
| Worker | आज पूरा दिन काम किया और दो घंटे ओवरटाइम | Worked the full day today, and two hours of overtime |
| Line | ठीक है, मैंने लिख लिया: आज पूरा दिन, ओवरटाइम 2 घंटे। और कुछ बताना है? | Okay, I have noted full day today, overtime 2 hours. Anything else? |
| Worker | दो हज़ार एडवांस चाहिए | I need an advance of two thousand |
| Line | अच्छा जी, मैंने लिख लिया: 2000 रुपये का एडवांस। और क्या लिखूँ? | Alright, I have noted an advance of 2000 rupees. What else shall I note? |
| Worker | नहीं, तीन हज़ार | No, three thousand |
| Line | जी, अब यह लिखा है: 3000 रुपये का एडवांस। और कोई बात? | Got it. Now it is an advance of 3000 rupees. Is there more? |
| Worker | बस, इतना ही | That is all |
| Line | आज पूरा दिन, ओवरटाइम 2 घंटे; 3000 रुपये का एडवांस। सब सही है? | Full day today, overtime 2 hours; an advance of 3000 rupees. Is everything right? |
| Worker | हाँ | Yes |

Days, money, leave and material are saved after one yes at the end. A message only for the manager is passed on when the worker says that this was all, and not if they take it back. If the call breaks off before the yes, the notes wait for a person and nothing is lost.

The code here, the live demo and my phone line all talk like this.

**A danger does not wait for the end.** The line asks at once: "The railing on the third floor is broken. Shall I send the alert to the manager now?" The manager's screen shows calmly that it is being checked, and the yes makes it a red alarm. Without a clear answer it goes to the top as "please check now".

| The worker's side | The manager's side |
| --- | --- |
| ![A call in the browser, with what was noted beside it](docs/images/call-read-back.webp) | ![The Today page of a made-up site](docs/images/today.webp) |

**Android app, in testing.** A small [app](docs/mobile.md) for the worker and the manager. I have tried it only on an emulator, with made-up people. Its code is in [`mobile`](mobile/README.md).

![Five screens of the app in front of a building site at sunset: start, a talk, the worker's requests, Today and a request to answer](docs/images/app-wide.webp)

## How it works

```mermaid
flowchart LR
    W([Worker, any phone]) -->|calls| V[Sarvam Voice Agent]
    B([Worker, browser]) -->|speaks| S[Saaras hears]
    V --> K[Site Khabar notes it]
    S --> K
    K -->|days, money, leave, material:<br>after a clear yes| R[(Record)]
    R --> M([Manager's screen])
    K <-->|what is it about,<br>is it a danger, was it a yes| P[Prism]
    K <-->|day, amount, place| L[Sarvam 105B]
```

Models listen and word things. Plain code knows who is calling, checks, counts and decides. No model adds up wages. [One request, step by step](docs/architecture.md#one-request-step-by-step).

## Sarvam products

| Product | Its job here |
| --- | --- |
| Voice Agent | Answers the phone line and uses the app as its tools |
| Saaras | Hears the worker on the browser line |
| Sarvam Prism (Decisions API) | Scores the topic, the danger, the yes and the answer to "are you safe?", and joins repeat reports |
| Sarvam 105B | Splits a sentence into reports, fills in each one, and puts the worker's words into the reader's language |
| Token Factory | An open model takes over when Sarvam 105B fails |
| Bulbul | Speaks every reply on the browser line, and the morning summary |
| Content Studio (voice cloning, beta) | Speaks an announcement in the manager's own voice, after a spoken consent |
| Dictate | Writes down the supervisor's daily report and announcements |
| Mayura | Translates plans, announcements and emergency alerts |
| Document AI | Reads a photo of a delivery challan |
| Cowork | A private helper beside the app. It answers how-to questions from [the public guides](docs/helper.md) |

[Why each one, where it is in the code, and what happens when it fails](docs/sarvam.md).

## How well it works

My own small check in ten languages, on 25 and 26 December 2026. The speech is made by computer and I wrote the sentences, so it is not an independent test. Real voices on a real site will do worse.

| What was checked | Model | Main set | Separate set |
| --- | --- | --- | --- |
| Speech to text: every fact heard | Saaras v4 | 50 of 50 | 18 of 20 |
| Danger noticed | Sarvam Prism | 20 of 20 | 10 of 10 |
| Saved only on a clear yes | Sarvam Prism | 20 of 20 | 10 of 10 |
| Sentence split and every field right | Sarvam 105B | 49 of 50 | 20 of 20 |
| Meaning kept in English | Sarvam 105B | 50 of 50 | 18 of 20 |
| Speech to the right saved record | All of them together | 50 of 50 | 19 of 20 |

[The misses, the backup model, the times and how to run it again](docs/how-well-it-works.md).

## Tech stack

| Part | What | Why |
| --- | --- | --- |
| Server | Python, FastAPI | One small program does everything |
| Records | SQLite, SQLModel | One file, easy to copy and keep safe |
| Console | HTMX, Jinja, Tailwind | Fast pages in English and Hindi, on a phone too |
| Tests | pytest, Playwright | Every spoken path, and the pages in a real browser |

## Run it yourself

You need [uv](https://docs.astral.sh/uv/). This starts a made-up site at http://localhost:8010, in its own database that is thrown away when you stop it. It has no password and never calls anyone.

```sh
uv run python -m app.demo
```

To speak in the demo, put a Sarvam API key in `.env`. For your own site:

```sh
cp .env.example .env   # then add your Sarvam key and a console password
uv sync
uv run uvicorn app.main:app
```

[Setup](docs/setup.md) explains every setting, Docker, backups and tests.

## Project folders

- `app` is the product, with the spoken lines and site words in `app/words`
- `tests` has the automated tests, which reach 96 percent of the lines and branches, and `evals` the check of the models with its answers
- `docs` has the guides, and `styles` the source of the look

## Guides

| Guide | For |
| --- | --- |
| [What it does](docs/what-it-does.md) | Everything that works today, and what comes next |
| [User guide](docs/user-guide.md) | The manager, the supervisor and the worker, also in Hindi |
| [Setup](docs/setup.md) | Running it yourself, and changing the words |
| [Phone agent](docs/phone-agent.md) | Connecting your own Sarvam Voice Agent |
| [Emergency calls](docs/emergency-calls.md) | Setting them up, and trying them with only your own number |
| [The Android app](docs/mobile.md) | What the small app does, and how to build it |
| [Calling a worker back](docs/call-back.md) | Telling a worker the manager's answer by phone, and what it never does |
| [Helper](docs/helper.md) | An agent in Sarvam Cowork that answers questions from the guides |
| [Architecture](docs/architecture.md) | How a spoken sentence becomes a record |
| [API and data](docs/api-and-data.md) | How the phone tools answer, and every table |
| [Privacy and security](docs/privacy-and-security.md) | What is kept, who sees it and what is sent out |
| [Security test](docs/security.md) | What was attacked on a local copy, and what stays open |
| [Troubleshooting](docs/troubleshooting.md) | When something does not work |
| [API](docs/api.md) | Each endpoint for a phone agent, with fields, examples and errors |
| [Load test](docs/load-test.md) | Many calls and open consoles at once, on one laptop |
| [Benchmarks](docs/benchmarks.md) | Right answers, time and price for each Sarvam product, and for a whole call |
| [How well it works](docs/how-well-it-works.md) | The check of the models, with the misses |
| [Where else it could work](docs/where-else.md) | Ideas for other fields, not built |

## Limits

It is not an emergency service. In an emergency call 112. Real calls were tried only from my own phone, in Hindi and Marathi, and only for some kinds of reports. Emergency calls and calls back to workers were tested with stand-ins only. [All known limits](docs/limits.md).

## Licence

The code is under the [MIT licence](LICENSE). The type is [Anek](https://github.com/EkType/Anek) and the icons are [Lucide](https://lucide.dev). Their licences are in `app/static`, and that of the type in the app is in `mobile/fonts`.

[film]: https://cdn.jsdelivr.net/gh/rahulmahadik/site-khabar@0fc1e89446180a76cb185928de70442b50091975/docs/film.mp4
[clip]: https://cdn.jsdelivr.net/gh/rahulmahadik/site-khabar@0fc1e89446180a76cb185928de70442b50091975/docs/danger-alert.mp4
[demo]: https://protest-acre-aware-counsel.trycloudflare.com
