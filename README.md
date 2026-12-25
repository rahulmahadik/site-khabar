<div align="center">

# Site Khabar

**Construction workers speak in their own language. The site gets a clear record.**

Site Khabar is a voice AI agent. It listens, works out what the worker needs, asks for what is missing, reads it back, and gets the task done after a clear yes.

It works in the browser today. A phone number is not connected yet.

<img src="docs/hackathon-badge.gif" alt="My participant badge for the Sarvam Year-End Hackathon" width="360">

### Sarvam Year-End Hackathon

**Build. Experiment. Ship.**

25 to 30 Dec 2026 · 5 days · Online<br>
Solo entry · Stop Procrastinating track

[See the hackathon](https://www.sarvam.ai/year-end-hackathon)

</div>

## The problem

When a worker only tells someone about a day's work, a leave or a danger, it can be forgotten.<br>
I want speaking to be enough, with no form, no app and no menu.

That is why I chose the Stop Procrastinating track. On a site the small jobs get put off: marking the register, answering a leave, writing the daily report. Here one sentence does the job at once, and what still needs a person stays on the Today page until someone deals with it.

![The Today page of a made-up site](docs/images/today.webp)

| A worker speaks and hears it back | It is saved only after a yes |
| --- | --- |
| ![Attendance read back in Hindi](docs/images/call-read-back.webp) | ![Attendance saved](docs/images/call-saved.webp) |

## How the agent works

One example, from the first call to a finished task. Ramesh needs an advance.

| Step | What happens | Done by |
| --- | --- | --- |
| 1. Listen | He says in Hindi that he needs an advance | **Saaras** turns speech into text |
| 2. Who is calling | His own phone names him. From an unknown phone, it asks for an employee ID | Code checks the phone. **Sarvam 105B** picks out a spoken ID or name |
| 3. What he wants | An advance, and not a danger | **Decisions API** scores every topic, and danger, in one go |
| 4. Details | He gave no amount, so it asks how much. He says two thousand | **Sarvam 105B** fills in the request. Code sees what is missing |
| 5. Read back | "A request for an advance of 2000 rupees. This is not an approval. Shall I record it for the manager?" | **Bulbul** speaks every reply |
| 6. Act | He says yes. The request is saved and waits for the manager, who approves it | **Decisions API** makes sure the yes is clear. Code saves it |
| 7. Follow up | His next call begins with the answer. The manager pays him and marks it as paid, and it comes off what he is owed | Code keeps the answer. **Bulbul** says it |

Plain code does the arithmetic and never saves the same recording twice. In the console, **Dictate** writes down the supervisor's speech, **Mayura** translates and **Document AI** reads delivery challans. [Which model does what, and why](docs/sarvam.md).

## Try the demo

You need [uv](https://docs.astral.sh/uv/). This starts a made-up site with a week of records, in its own database that is thrown away when you stop it. It has no password and never calls anyone.

```sh
uv run python -m app.demo
```

Open http://localhost:8010, choose **Open the demo** and follow the twelve steps. To speak on the worker line as well, put a Sarvam API key in `.env` first. Everything else works without one.

## What works today

> **Not tried with real workers yet.** My tests use faked Sarvam calls. I also ran a small check against the real Sarvam service in Hindi, Bengali, Odia and Marathi, using computer-made speech. See [known limits](docs/limits.md).

**For the worker**

- **Speak** about attendance, times, the ride to the site, wages, an advance, leave, material, safety, tools or how the work is going, in eight Indian languages.
- **Change your mind.** "No, half day" is read back again, and a report from today can be changed or cancelled by voice. What is already approved or paid goes to a person first.
- **Nothing half done is lost.** If the call drops, the line offers the report again on the next call.
- **Danger goes first.** It is on the console before the yes. The worker is told to move away and tell the supervisor in person.
- **News on the next call:** the manager's answers, problems that were closed, and announcements.
- **Today's task** in their own language, and a way to say it is finished.

**For the site**

- **Today** puts danger, reports to check, counts and open work on one page.
- **To check** holds what came from another phone or a new caller, and what was told a day late. It counts only after a person approves it.
- **Attendance, wages and payslips**, worked out by code from what was confirmed, with CSV downloads.
- **Transport and times:** who is still waiting for the vehicle, who missed it, and who came late or left early. It never changes pay.
- **Announcements** spoken once by the manager or supervisor, checked in every language, then heard by each worker on their next call. The page shows who has heard them.
- **Requests, issues, stock, safety gear and plans.** Repeat reports of one problem become one issue. A photo of a delivery challan fills the stock list.
- **Daily report** from half a minute of the supervisor's speech, and a **morning summary** where code counts every number.
- **Weekly and incident reports** to print.
- **Emergency alert**, written once, checked in every language, then called out. Tested with faked calls only.
- **Workers who leave** are no longer counted or called, and their personal details can be removed.
- **A login for each supervisor**, added, limited to a site or turned off by the manager. Every change shows who made it.
- **Search as you type** from any page with `/` or Ctrl+K, and a menu that folds away and counts what waits.
- **New dangers show on every page** within seconds, and handling, approving or refusing can be undone for a short time.
- **Several sites**, and the whole console in Hindi or English. A worker's words show in the reader's language first, with the original below.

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

- Each language is one file in `app/words/languages`. Adding a file adds a language, if Bulbul can speak it. Then run `uv run python -m app.spoken_clips` to record its two lines for when speech fails.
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
