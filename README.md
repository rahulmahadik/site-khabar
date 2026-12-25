<div align="center">

# Site Khabar

**Construction workers speak in their own language. The site gets a clear record.**

Site Khabar is a voice AI agent. It listens, works out what the worker needs, asks for what is missing, reads it back, and gets the task done after a clear yes.

It works with any phone: a keypad phone by calling, a smartphone by calling or in the browser.

<img src="docs/hackathon-badge.gif" alt="My participant badge for the Sarvam Year-End Hackathon" width="360">

### Sarvam Year-End Hackathon

**Build. Experiment. Ship.**

25 to 30 Dec 2026 · 5 days · Online<br>
Solo entry · Stop Procrastinating track

[See the hackathon](https://www.sarvam.ai/year-end-hackathon)

</div>

[![Watch the film, 75 seconds](docs/images/film.webp)](https://cdn.jsdelivr.net/gh/rahulmahadik/site-khabar@064d46672be07f250c5423c2bbdc54eeee31ee7b/docs/film.mp4)

*One evening on a made-up site, with made-up people. The product's own lines are its real voice, and the narrator and the worker are computer voices.*

<sub>[The film file in docs](docs/film.mp4)</sub>

## Try the demo

You need [uv](https://docs.astral.sh/uv/). This starts a made-up site with a week of records, in its own database that is thrown away when you stop it. It has no password and never calls anyone.

```sh
uv run python -m app.demo
```

Open http://localhost:8010, choose **Open the demo** and follow the steps. To speak on the worker line as well, put a Sarvam API key in `.env` first. Everything else works without one.

**For the judges:** the number of my real phone line is in my submission.

## The problem

When a worker only tells someone about a day's work, a leave or a danger, it can be forgotten.<br>
I want speaking to be enough, with no form, no app and no menu.

For a danger, forgetting can cost a life. A study of police records in Delhi counted [356 deaths in 929 construction site accidents](https://pmc.ncbi.nlm.nih.gov/articles/PMC9306058) from 2016 to 2018. Site Khabar does not make a site safe. It makes sure a spoken warning is written down with a time, and stays open until a person closes it. [Why it matters](docs/why-it-matters.md).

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

Plain code does the arithmetic and never saves the same report twice.

### Each Sarvam product and its job

| Sarvam product | Its job here | Code |
| --- | --- | --- |
| Voice Agent | Answers the phone line and uses the app as its tools | [`tools.py`](app/tools.py) |
| Saaras | Hears the worker on the browser line | [`conversation.py`](app/conversation.py) |
| Sarvam Prism (Decisions API) | Scores the topic, the danger and the yes, and joins repeat reports | [`conversation.py`](app/conversation.py), [`repeats.py`](app/repeats.py) |
| Sarvam 105B | Splits a sentence into separate reports, fills in each one, and puts the worker's words into the reader's language | [`parts.py`](app/parts.py), [`reading.py`](app/reading.py) |
| Token Factory | An open model takes over when Sarvam 105B fails, with the same checks in code | [`sarvam.py`](app/sarvam.py) |
| Bulbul | Speaks every reply, and the morning summary | [`voice.py`](app/voice.py), [`morning.py`](app/morning.py) |
| Content Studio (voice cloning, beta) | Speaks an announcement in the manager's own voice, after a spoken consent | [`own_voice.py`](app/own_voice.py) |
| Dictate | Writes down the supervisor's daily report and announcements | [`reports.py`](app/reports.py), [`notices.py`](app/notices.py) |
| Mayura | Translates plans, announcements and emergency alerts | [`plan.py`](app/plan.py), [`notices.py`](app/notices.py), [`alerting.py`](app/alerting.py) |
| Document AI | Reads a photo of a delivery challan | [`stock.py`](app/stock.py) |

[Why each one, and what happens when it fails](docs/sarvam.md).

### On the phone

A worker needs only a phone that can call. A **Sarvam Voice Agent** answers, and Site Khabar does the checking and saving.

```mermaid
sequenceDiagram
    participant W as Worker
    participant A as Sarvam Voice Agent
    participant K as Site Khabar
    W->>A: Calls the line
    A->>K: Who has this number?
    K-->>A: The name, and a greeting in their language
    A->>W: Greets them by name
    W->>A: Full day today, two hours overtime
    A->>K: Attendance
    K-->>A: The words to read back
    A->>W: Reads it back and asks if it is right
    W->>A: Yes
    A->>K: Confirmed
    K-->>A: Saved, now on the console
```

| | On my phone line | In the browser |
| --- | --- | --- |
| Knows the caller, or asks for their ID | Yes | Yes |
| Attendance with overtime | Yes | Yes |
| Danger reports | Yes | Yes |
| Reads back, and saves after a yes | Yes | Yes |
| Takes a message from an unknown caller | Yes | Yes |
| Takes a delivery note, feedback or a complaint from visitors | Built and tested in the app, not connected to the phone yet | Yes |
| Times, the ride, wages, advance, leave, material, tools, work updates, today's task, cancelling, PINs | Built and tested in the app, not connected to the phone yet | Yes |

| A real danger report | A new danger, on whichever page is open |
| --- | --- |
| <img src="docs/images/real-danger.webp" alt="The danger report as said in Marathi, with its English translation" width="400"><br>From a real phone call, said in Marathi | <img src="docs/images/danger-alert.webp" alt="A red alert with a new danger report over the attendance page" width="400"><br>From the demo, with made-up people |

If the app does not answer during a call, the worker is told that nothing is saved and to call again in a little while. For a danger, they are told to move away and tell the supervisor now. [What happens when something is down](docs/troubleshooting.md#when-something-is-down).

I have tried it with real calls in Hindi and Marathi. To connect your own agent, follow the [phone agent guide](docs/phone-agent.md).

The browser pages were checked at phone and tablet screen sizes in a browser on a computer, not on real phones yet. [How it looks on a phone](docs/user-guide.md#on-a-smartphone).

## What works today

> **Tested with a real phone call.** I registered myself as a worker and called the line from my own phone. It knew me and greeted me in Marathi. It took a full day with 2 hours of overtime, and a loose railing on the third floor. It read both back and saved both after my yes, and the danger showed on the Today page with its English translation.
>
> More than 1,800 automated tests use faked Sarvam calls, and I checked the browser line against the real Sarvam service in all ten languages with computer-made speech. See [known limits](docs/limits.md).

**For the worker**

In the browser. The table above shows what the phone line can do.

- **Speak** about attendance, times, the ride to the site, wages, an advance, leave, material, safety, tools or how the work is going, in ten Indian languages: Hindi, Bengali, Marathi, Odia, Gujarati, Tamil, Telugu, Kannada, Punjabi and Malayalam. Native speakers have not checked the spoken lines yet.
- **Say two things at once.** "Half a day today, and the ladder is broken" becomes two reports, the danger first.
- **Change your mind.** "No, half day" is read back again, and a report from today can be changed or cancelled by voice. What is already approved or paid goes to a person first.
- **Nothing half done is lost.** If the call drops, the line offers the report again on the next call.
- **Danger goes first.** It is on the console before the yes. The worker is told to move away and tell the supervisor in person.
- **A warm hello** by the site's clock, in the worker's own language: good morning, good afternoon or good evening.
- **News on the next call:** the manager's answers, problems that were closed, and announcements.
- **Today's task** in their own language, and a way to say it is finished.

**For the site**

- **Today** puts danger, reports to check, counts and open work on one page.
- **To check** holds what came from another phone or a new caller, and what was told a day late. It counts only after a person approves it. A danger from someone unknown waits at the top until a person confirms it.
- **Visitors**, such as a driver, a supplier, a neighbour or a client, need no ID. They tell the line what they came for, or scan a poster and write it on a short page.
- **Attendance, wages and payslips**, worked out by code from what was confirmed, with CSV downloads.
- **Transport and times:** who is still waiting for the vehicle, who missed it, and who came late or left early. It never changes pay.
- **Announcements** spoken once by the manager or supervisor, checked in every language, then heard by each worker on their next call. The page shows who has heard them. Managers and supervisors can have one spoken in their own voice, if they record their consent. It is off until then and can be deleted.
- **Requests, issues, stock, safety gear and plans.** Repeat reports of one problem become one issue. A photo of a delivery challan fills the stock list.
- **Daily report** from half a minute of the supervisor's speech, and a **morning summary** where code counts every number.
- **Weekly and incident reports** to print.
- **Emergency alert**, written once, checked in every language, then called out to approved workers, those on site first. A test list can limit who is ever called. No real emergency call has been made yet.
- **Workers who leave** are no longer counted or called, and their personal details can be removed.
- **A login for each supervisor**, added, limited to a site or turned off by the manager. Every change shows who made it.
- **Search as you type** from any page with `/` or Ctrl+K, and a menu that folds away and counts what waits.
- **New dangers show on every page** within seconds, and handling, approving or refusing can be undone for a short time.
- **Phones from any country.** A worker's number can be Indian or foreign, and the line still knows them.
- **A clear message when something is down.** The console says what still works, or that a backup model is in use, and takes the message away by itself.
- **Several sites**, and the whole console in Hindi or English. A worker's words show in the reader's language first, with the original below.

## Where else this could work

Site Khabar is built and tested for construction sites only. The same steps (someone speaks, it is read back, saved after a yes, sent to the right person, and everyone hears the news) fit other places where people work in groups, away from a screen.

| Place | What someone says | What happens next |
| --- | --- | --- |
| Internet providers | "The line is cut where they are digging the road" | The field team gets a call, and customers who ring hear that it is already known |
| Milk collection | "I gave twelve litres, and yesterday nobody came" | The litres are saved, and the missed pickup goes to the route manager |
| Schools | "The bus is late" | The office sees it, and parents hear it in their language |
| Electricity and water | "A wire is down near the school" | Danger goes first, and the control room sees it at once |
| Farms | "I came today and picked twenty kilos" | The day and the weight are saved after a yes |
| Village offices | "Water will come from six to eight tomorrow" | People who have registered hear it in their language |

These are ideas, not built and not tested. [More places, and what would have to change](docs/where-else.md).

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
| [Why it matters](docs/why-it-matters.md) | What goes wrong on sites, with sources, and what this can and cannot do |
| [User guide](docs/user-guide.md) | The manager, the supervisor and the worker. The worker's part is also in Hindi |
| [Setup](docs/setup.md) | Running it yourself |
| [Phone agent](docs/phone-agent.md) | Connecting your own Sarvam Voice Agent, step by step |
| [Emergency calls](docs/emergency-calls.md) | Setting up calls to workers, and trying them with only your own number |
| [Architecture](docs/architecture.md) | How a spoken sentence becomes a record |
| [How well it works](docs/how-well-it-works.md) | A small check of each model on this job, with the misses |
| [Sarvam products](docs/sarvam.md) | Which model is used where |
| [API and data](docs/api-and-data.md) | The phone agent endpoints and the tables |
| [Privacy and security](docs/privacy-and-security.md) | What is kept, who sees it and what is sent out |
| [Where else](docs/where-else.md) | Other places the same steps could fit, and what would have to change |
| [Known limits](docs/limits.md) | What is not tried or not possible yet, in a few lines |
| [Troubleshooting](docs/troubleshooting.md) | When something does not work |

## Change the words

- Each language is one file in `app/words/languages`. Adding a file adds a language, if Bulbul can speak it. Then run `uv run python -m app.spoken_clips` to record its two lines for when speech fails.
- `app/words/construction.toml` holds what ties the app to a building site: the topics, who each one goes to, and the words to listen for.

## What comes next

- [ ] Connecting the last tool in Sarvam, so that every action also works by phone
- [ ] Letting workers on a real site try it
- [ ] A first real emergency call to test phones

## Good to know

- The eight workers, their wages and work, and the site are made up. Two of them share a name and a phone on purpose, so only the employee ID tells them apart. Their phone numbers are not valid Indian numbers.
- Each day keeps the wage it was worked at, so a new wage never changes old days.
- What a caller says is kept in a local SQLite file, including anything they did not confirm. The audio is not kept.

## Licence

The code is under the [MIT licence](LICENSE). The type is [Anek](https://github.com/EkType/Anek) and the icons are [Lucide](https://lucide.dev). Their licences are in `app/static`.
