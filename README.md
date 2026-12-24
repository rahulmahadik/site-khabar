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

## What works today

This runs in the browser. The phone line is not connected yet, and calling workers is switched off until it is set up.

> **Not tried with real workers yet.** My tests use faked Sarvam calls. I also ran a small check against the real Sarvam service in all four languages, using computer-made speech.

| Part | What it does |
| --- | --- |
| **Speak** | Attendance, wages, advance requests, leave, material, safety, tools and work updates |
| **Confirm** | Each one is read back, and becomes a record only after a clear yes |
| **Danger** | Goes on the site console at once, and rings the manager when calling is set up. The worker is told to move away and inform the supervisor in person |
| **Money, leave and material** | Recorded as requests. The manager approves or refuses, and the worker hears the answer on the next call |
| **Who is calling** | A registered phone names the caller. If it is unknown or shared, the line asks for the employee ID and reads back the name. It never guesses. If it still cannot tell, it keeps a message for the supervisor to assign |
| **Speaking as someone else** | A name or an ID is not proof. Anything reported from another phone, or for a coworker, waits under To check and counts only after the supervisor approves. Money and plans are told only to the worker's own phone. Safety reports never wait |
| **Languages** | Hindi, Bengali, Odia and Marathi. Kannada, Tamil, Telugu and Gujarati are switched on but I have not tried them with real speech. Any other language gets Hindi |
| **Today** | One page with danger reports, attendance, open items and recent phone calls |
| **Emergency alert** | The manager writes it once, checks it in every worker's language, then confirms. The console shows who is safe, who needs help and who did not answer, and can call the rest again. Tested with faked calls only |
| **Plan** | The task and place for each worker today and tomorrow, written once in English. Workers hear it in their own language and can say when it is done |
| **Issues** | Safety, tools and wage reports, and work that is blocked, stay listed until someone closes them. Several workers reporting the same problem make one issue. With filters and a CSV download |
| **Morning summary** | Written after six each morning from yesterday's records: who came, what moved, what is stuck, low stock and open issues. It can be heard in English and every worker language. Code counts every number, and a text with any other number is thrown away |
| **Daily report** | The supervisor speaks for under half a minute. It becomes work done, people and blockers, is read back, and is saved after a check. The page points out when the head count differs from attendance |
| **Stock** | What is left of each material and what is running low. A photo of a delivery challan is read into a list, and goes into stock only after the manager checks it |
| **Safety gear** | Who has which helmet, shoes or tool, who is still without, and what came back or got lost. A request from the line is closed when the gear is given |
| **Announcements** | Written once, translated, and heard by each worker at the start of their next call. It shows how many have heard it |
| **Search** | One box for workers, employee IDs, reports, calls, stock and gear |
| **Help** | Short answers inside the console, in English and Hindi |
| **Print** | A weekly report and an incident report, ready to print or save as PDF |
| **Settings** | Site name and pay day, and a list of what is switched on |
| **Hindi or English** | The whole console, payslips included. What people said or wrote stays in the language it was saved in |
| **Several sites** | Each site has its own workers, records and employee IDs. Every sign in picks which site to look at |
| **Attendance register** | Any day, who is present or not marked, manual changes, and a CSV download |
| **Wages** | A wage sheet for any month, with what was owed before, earned, paid and still to pay. CSV download, and a payslip to print for each worker |
| **Calls** | What was said in each call, and which records came out of it. Every record links back to its call |
| **Workers** | Add and edit workers. Each one has a profile with pay, the last four weeks and a full history of days, money, requests and reports |
| **Changes** | A list of who changed what, which cannot be edited |
| **Login** | The manager decides on money and leave. The supervisor runs the site. A guest can only look. Ten wrong tries lock it for ten minutes |
| **Phone agent server** | Endpoints for a Sarvam Voice Agent to look up a caller, record each topic and close the call. Built to the docs and tested on my machine, not connected to an agent yet |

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

| Product | Model | What it does here |
| --- | --- | --- |
| Saaras | `saaras:v4` | Turns speech into text |
| Decisions API | `sarvam-prism` | Picks topics, spots danger, judges a yes or no, joins repeat reports |
| Sarvam 105B | `sarvam-105b` | Pulls out the details and writes a short summary |
| Dictate | Default model | Turns the supervisor's spoken report into finished text |
| Bulbul | `bulbul:v4-flash` | Speaks the reply |
| Document AI | Extract | Reads the materials from a photo of a delivery challan |
| Mayura | `mayura:v1` | Puts an emergency alert into each worker's language |

## Try the demo

You need [uv](https://docs.astral.sh/uv/). This starts a made-up site with a week of records, in its own database that is thrown away when you stop it. It has no password and never calls anyone.

```sh
uv run python -m app.demo
```

Open http://localhost:8010, choose **Open the demo** and follow the ten steps. To speak on the worker line as well, put a Sarvam API key in `.env` first. Everything else works without one.

## How to run

You need [uv](https://docs.astral.sh/uv/) and a Sarvam API key.

```sh
cp .env.example .env   # then add your key and a console password
uv sync
uv run uvicorn app.main:app
```

Open http://localhost:8000/voice and allow the microphone.

To look around with a made-up week of records, run this once on an empty database:

```sh
uv run python -m app.sample_week
```

Run the tests, which use faked Sarvam calls:

```sh
uv run pytest
```

`CONSOLE_PASSWORD` is for the manager and needs at least 12 characters. `SUPERVISOR_PASSWORD` is the same length and optional. `GUEST_PIN` is optional and needs at least 6.

For the phone agent endpoints, also set `AGENT_SECRET` to a long random value of your own, and `WEBHOOK_SIGNING_SECRET` to the one Sarvam shows when you save the webhook. Both `/tools` and `/hooks` stay closed until their secrets are set.

Emergency calls go through a Sarvam Voice Agents campaign. They stay off until `OUTBOUND_CALLS=on` and the Voice Agents key, organisation, workspace and campaign ids are all set. Set `MANAGER_PHONE` too, and danger reports ring the manager. Sample numbers and workers who have not agreed to calls are never dialled.

After changing templates or styles, rebuild the CSS with `npm install` and `npm run css`. `npm run assets` packs the fonts and icons again.

The type is [Anek](https://github.com/EkType/Anek), which covers every script the app speaks. The icons are [Lucide](https://lucide.dev). Both licences are in `app/static`.

## Change the words

- Each language is one file in `app/words/languages`. Adding a file adds a language, if Bulbul can speak it.
- `app/words/construction.toml` holds what ties the app to a building site: the topics, who each one goes to, and the words to listen for.

## What comes next

- [ ] Connecting a phone number and agent, so a keypad phone is enough
- [ ] The manager's spoken update
- [ ] A first real emergency call to test phones

## Good to know

- The eight workers, their wages and work, and the site are made up. Two of them share a name and a phone on purpose, so only the employee ID tells them apart. Their phone numbers are not valid Indian numbers.
- Each day keeps the wage it was worked at, so a new wage never changes old days.
- What a caller says is kept in a local SQLite file, including anything they did not confirm. The audio is not kept.
