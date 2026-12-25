<div align="center">

# Site Khabar

**Construction workers speak in their own language. The site gets a clear record.**

Site Khabar is a voice AI agent. It listens, works out what the worker needs, asks for what is missing, reads it back, and gets the task done after a clear yes.

<img src="docs/hackathon-badge.gif" alt="My participant badge for the Sarvam Year-End Hackathon" width="300">

[Sarvam Year-End Hackathon](https://www.sarvam.ai/year-end-hackathon), 25 to 30 Dec 2026 · Solo entry · Stop Procrastinating track

</div>

[![Watch the film, 75 seconds](docs/images/film.webp)](https://cdn.jsdelivr.net/gh/rahulmahadik/site-khabar@064d46672be07f250c5423c2bbdc54eeee31ee7b/docs/film.mp4)

*One evening on a made-up site, with made-up people. The product's own lines are its real voice, and the narrator and the worker are computer voices.*

<sub>[The film file in docs](docs/film.mp4)</sub>

## Try the demo

**Live demo: no sign up, the link is in my submission.** Or run it yourself.

You need [uv](https://docs.astral.sh/uv/). This starts a made-up site with a week of records, in its own database that is thrown away when you stop it. It has no password and never calls anyone.

```sh
uv run python -m app.demo
```

Open http://localhost:8010, choose the worker's side or the manager's screen, and look around. There is no sign in. To speak on the worker line as well, put a Sarvam API key in `.env` first. Everything else works without one.

**For the judges:** the number of my real phone line is in my submission.

## The problem

When a worker only tells someone about a day's work, a leave or a danger, it can be forgotten. Marking the register, answering a leave and writing the daily report get put off. Here one sentence does the job at once, and what still needs a person stays on the Today page until someone deals with it.

For a danger, forgetting can cost a life. A study of police records in Delhi counted [356 deaths in 929 construction site accidents](https://pmc.ncbi.nlm.nih.gov/articles/PMC9306058) from 2016 to 2018. Site Khabar does not make a site safe. It writes a spoken warning down with a time, and keeps it open until a person closes it. [Why it matters](docs/why-it-matters.md).

![The Today page of a made-up site](docs/images/today.webp)

## How a call becomes a task

1. **Listen.** The worker speaks in their own language.
2. **Know who it is.** Their own phone names them. Any other phone is asked for an employee ID.
3. **Understand.** It finds what they need, puts a danger on the console at once, and asks for what is missing.
4. **Read back.** It says what it understood, and saves only after a clear yes.
5. **Act.** The record is saved, or the request goes to the supervisor or the manager.
6. **Follow up.** The worker hears the answer on the next call.

Models listen and word things. Plain code checks, counts and decides. [One request, step by step](docs/architecture.md#one-request-step-by-step).

| A worker speaks and hears it back | It is saved only after a yes |
| --- | --- |
| ![Attendance read back in Hindi](docs/images/call-read-back.webp) | ![Attendance saved](docs/images/call-saved.webp) |

## Any phone

A keypad phone works by calling, a smartphone by calling or in the browser. On the phone line a Sarvam Voice Agent answers, and Site Khabar checks and saves.

| | On my phone line | In the browser |
| --- | --- | --- |
| Knowing the caller or asking for their ID, attendance with overtime, danger, a message from an unknown caller | Yes | Yes |
| A delivery note, feedback or a complaint from visitors | Connected, not tried with a real call yet | Yes |
| Times, the ride, wages, advance, leave, material, tools, work updates, today's task, cancelling | Connected, not tried with a real call yet | Yes |
| PINs | Built, not connected | Yes |

<img src="docs/images/real-danger.webp" alt="The danger report as said in Marathi, with its English translation" width="480">

*From a real phone call, said in Marathi.*

[Connect your own phone agent](docs/phone-agent.md) · [How it looks on a phone](docs/user-guide.md#on-a-smartphone)

## Sarvam products

| Product | Its job here |
| --- | --- |
| Voice Agent | Answers the phone line and uses the app as its tools |
| Saaras | Hears the worker on the browser line |
| Sarvam Prism (Decisions API) | Scores the topic, the danger and the yes, and joins repeat reports |
| Sarvam 105B | Splits a sentence into reports, fills in each one, and puts the worker's words into the reader's language |
| Token Factory | An open model takes over when Sarvam 105B fails |
| Bulbul | Speaks every reply on the browser line, and the morning summary |
| Content Studio (voice cloning, beta) | Speaks an announcement in the manager's own voice, after a spoken consent |
| Dictate | Writes down the supervisor's daily report and announcements |
| Mayura | Translates plans, announcements and emergency alerts |
| Document AI | Reads a photo of a delivery challan |

[Why each one, where it is in the code, and what happens when it fails](docs/sarvam.md).

## How well it works

My own small check in ten languages, on 25 December 2026. The speech is made by computer and I wrote the sentences, so it is not an independent test. Real voices on a real site will do worse.

| What was checked | Model | Main set | Separate set |
| --- | --- | --- | --- |
| Speech to text: every fact heard | Saaras v4 | 50 of 50 | 18 of 20 |
| Danger noticed | Sarvam Prism | 20 of 20 | 10 of 10 |
| Saved only on a clear yes | Sarvam Prism | 20 of 20 | 10 of 10 |
| Sentence split and every field right | Sarvam 105B | 49 of 50 | 20 of 20 |
| Meaning kept in English | Sarvam 105B | 50 of 50 | 18 of 20 |
| Speech to the right saved record | All of them together | 48 of 50 | 18 of 20 |

[The misses, the backup model, the times and how to run it again](docs/how-well-it-works.md).

## What works today

- **Tested with a real phone call.** I registered myself as a worker and called from my own phone. The line greeted me in Marathi, took a full day with 2 hours of overtime and a loose railing on the third floor, read both back and saved them after my yes. I have tried real calls in Hindi and Marathi.
- **Ten Indian languages and English**, two things in one sentence, and changing your mind by voice.
- **Danger first.** From an approved worker it shows on every open console page within seconds, before the yes. From anyone else it waits at the top until a person confirms it.
- **To check** holds what came from another phone or a new caller until a person approves it.
- **Attendance, wages and payslips**, worked out by code from what was confirmed.
- **Requests, issues, stock, transport, plans and visitors**, for several sites, in Hindi or English.
- **Announcements, daily reports and a morning summary**, from a few spoken sentences.
- **Emergency alert** to approved workers, those on site first. It is tested with faked calls only, and no real one has been made.

[Everything it does](docs/what-it-does.md) · [Known limits](docs/limits.md). It is not an emergency service. In an emergency call 112.

## Where else it could work

The same steps could fit internet providers, milk collection, schools, electricity and water, farms and village offices. These are ideas, not built and not tested. [What people would say, and what would have to change](docs/where-else.md).

## Run your own site

```sh
cp .env.example .env   # then add your Sarvam key and a console password
uv sync
uv run uvicorn app.main:app
```

Open http://localhost:8000. [Setup](docs/setup.md) explains every setting, backups and tests.

## Guides

| Guide | For |
| --- | --- |
| [What it does](docs/what-it-does.md) | Everything that works today, and what comes next |
| [User guide](docs/user-guide.md) | The manager, the supervisor and the worker, also in Hindi |
| [Setup](docs/setup.md) | Running it yourself, and changing the words |
| [Phone agent](docs/phone-agent.md) | Connecting your own Sarvam Voice Agent |
| [Emergency calls](docs/emergency-calls.md) | Setting them up, and trying them with only your own number |
| [Architecture](docs/architecture.md) | How a spoken sentence becomes a record |
| [API and data](docs/api-and-data.md) | The phone agent endpoints and the tables |
| [Privacy and security](docs/privacy-and-security.md) | What is kept, who sees it and what is sent out |
| [Troubleshooting](docs/troubleshooting.md) | When something does not work |

## Licence

The code is under the [MIT licence](LICENSE). The type is [Anek](https://github.com/EkType/Anek) and the icons are [Lucide](https://lucide.dev). Their licences are in `app/static`.
