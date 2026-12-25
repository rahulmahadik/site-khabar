<div align="center">

# Site Khabar

**Construction workers speak in their own language. The site gets a clear record.**

<img src="docs/hackathon-badge.gif" alt="My participant badge for the Sarvam Year-End Hackathon" width="360">

### Sarvam Year-End Hackathon

**Build. Experiment. Ship.**

25 to 30 Dec 2026 · 5 days · Online<br>
Solo entry · Stop Procrastinating track

[See the hackathon](https://www.sarvam.ai/year-end-hackathon)

</div>

## The problem

When a worker only tells someone about a day's work, a leave or a danger, it can be forgotten.<br>
I want speaking to be enough to leave a record, with no form, no app and no menu.

That is why I chose the Stop Procrastinating track. On a site the small jobs get put off: marking the register, answering a leave, writing the daily report. Here one sentence does the job at once, and what still needs a person stays on the Today page until someone deals with it.

![The Today page of a made-up site](docs/images/today.webp)

| A worker speaks and hears it back | It is saved only after a yes |
| --- | --- |
| ![Attendance read back in Hindi](docs/images/call-read-back.webp) | ![Attendance saved](docs/images/call-saved.webp) |

## Try the demo

You need [uv](https://docs.astral.sh/uv/). This starts a made-up site with a week of records, in its own database that is thrown away when you stop it. It has no password and never calls anyone.

```sh
uv run python -m app.demo
```

Open http://localhost:8010, choose **Open the demo** and follow the ten steps. To speak on the worker line as well, put a Sarvam API key in `.env` first. Everything else works without one.

## What works today

This runs in the browser. The phone line is not connected yet, and calling workers is switched off until it is set up.

> **Not tried with real workers yet.** My tests use faked Sarvam calls. I also ran a small check against the real Sarvam service in Hindi, Bengali, Odia and Marathi, using computer-made speech. See [known limits](docs/limits.md).

**For the worker**

- **Speak** about attendance, wages, an advance, leave, material, safety, tools or how the work is going, in eight Indian languages.
- **Hear it back.** Nothing becomes a record without a clear yes.
- **Danger goes first.** It is on the console before the yes. The worker is told to move away and tell the supervisor in person.
- **Answers come back.** The next call begins with the manager's decision, any problem the worker raised that has been closed, and any new announcement.
- **Today's task** in their own language, and a way to say it is finished.

**For the site**

- **Today** puts danger, reports to check, counts and open work on one page.
- **To check** holds what came from another phone or a new caller, and attendance told a day late. It counts only after a person approves it.
- **Attendance, wages and payslips**, worked out by code from what was confirmed, with CSV downloads.
- **Announcements** spoken once by the manager or supervisor, checked in every language, then heard by each worker on their next call. The page shows who has heard them.
- **Requests, issues, stock, safety gear and plans.** Repeat reports of one problem become one issue. A photo of a delivery challan fills the stock list.
- **Daily report** from half a minute of the supervisor's speech, and a **morning summary** where code counts every number.
- **Weekly and incident reports** to print.
- **Emergency alert**, written once, checked in every language, then called out. Tested with faked calls only.
- **Workers who leave** are no longer counted or called, and their personal details can be removed.
- **Several sites**, three roles, search, a list of every change, and the whole console in Hindi or English.

## How it flows

```mermaid
flowchart LR
    A([Worker speaks]) --> B[Understand<br>Saaras, Prism, 105B]
    B --> C[Read back<br>Bulbul]
    C --> D{Clear yes?}
    D -- yes --> E[(Site console)]
    D -- correction --> B
    D -- no --> F[Not saved]
    B -. danger, at once .-> E
```

The models listen, sort and speak. Plain code does the arithmetic, keeps one attendance per worker per day, and does not save the same recording twice.

## Sarvam products used

Saaras hears, the Decisions API judges, Sarvam 105B fills in the record, Bulbul speaks, Mayura translates, Dictate writes the daily report, and Document AI reads challans. [Which model does what, and why](docs/sarvam.md).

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
| [User guide](docs/user-guide.md) | The manager, the supervisor and the worker. The worker's part is also in Hindi |
| [Setup](docs/setup.md) | Running it yourself |
| [Architecture](docs/architecture.md) | How a spoken sentence becomes a record |
| [Sarvam products](docs/sarvam.md) | Which model is used where |
| [API and data](docs/api-and-data.md) | The phone agent endpoints and the tables |
| [Privacy and security](docs/privacy-and-security.md) | What is kept, who sees it and what is sent out |
| [Known limits](docs/limits.md) | What is not tried or not possible yet |
| [Troubleshooting](docs/troubleshooting.md) | When something does not work |

## Change the words

- Each language is one file in `app/words/languages`. Adding a file adds a language, if Bulbul can speak it.
- `app/words/construction.toml` holds what ties the app to a building site: the topics, who each one goes to, and the words to listen for.

## What comes next

- [ ] Connecting a phone number and agent, so a keypad phone is enough
- [ ] A first real emergency call to test phones

## Good to know

- The eight workers, their wages and work, and the site are made up. Two of them share a name and a phone on purpose, so only the employee ID tells them apart. Their phone numbers are not valid Indian numbers.
- Each day keeps the wage it was worked at, so a new wage never changes old days.
- What a caller says is kept in a local SQLite file, including anything they did not confirm. The audio is not kept.

## Licence

The code is under the [MIT licence](LICENSE). The type is [Anek](https://github.com/EkType/Anek) and the icons are [Lucide](https://lucide.dev). Their licences are in `app/static`.
