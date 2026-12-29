<div align="center">

[![Build](https://img.shields.io/github/actions/workflow/status/rahulmahadik/site-khabar/tests.yml?branch=main&label=Build)](https://github.com/rahulmahadik/site-khabar/actions/workflows/tests.yml) [![7,300+ tests](https://img.shields.io/badge/Tests-7%2C300%2B-1c7a45)](https://github.com/rahulmahadik/site-khabar/actions/workflows/tests.yml) [![Coverage 98%](https://img.shields.io/badge/Coverage-98%25-1c7a45)](https://github.com/rahulmahadik/site-khabar/actions/workflows/tests.yml) [![MIT license](https://img.shields.io/badge/MIT%20license-586679)](LICENSE) [![Built with Sarvam AI, 11 products](https://img.shields.io/badge/Sarvam-11%20products-f5a300)](#built-with-sarvam) [![11 languages](https://img.shields.io/badge/11%20languages-f5a300)](docs/sarvam.md#languages) [![Python 3.15](https://img.shields.io/badge/Python%203.15-1d2a45)](pyproject.toml) [![FastAPI](https://img.shields.io/badge/FastAPI-1d2a45)](docs/architecture.md) [![Flutter](https://img.shields.io/badge/Flutter-1d2a45)](mobile/README.md)

# [<img src="app/static/logo.svg" height="36" align="absmiddle" alt="Site Khabar, the live demo">][demo] Site Khabar

## एक बार बोल दो।<br>शाम को साइट की पूरी ख़बर।

**Say it once. The site reports back.**

The multilingual voice AI agent for construction companies, from the daily site work to flat sales. Workers and visitors need only a phone, a keypad phone will do: no app, no internet, no reading. They just call and talk, in 10 Indian languages and English. Supervisors and managers talk in the browser or the app.

**[Try it live][demo]** · **[Watch the demo][video]** · [Android app](#phone-app) · [Quick start](#quick-start) · [Architecture](docs/architecture.md) · [Guides](#documentation)

[<picture><source media="(prefers-reduced-motion: reduce)" srcset="app/static/start/call-still.webp"><img src="app/static/start/call.webp" width="100%" alt="A worker presses the green key of a keypad phone, holds it to the ear and asks in Hindi for an advance of 2,000 rupees. The request appears in the manager’s app. The manager taps Approve, and the worker hears on the next call that it is approved."></picture>][demo]

</div>

## Any phone will do

| From a keypad phone | In the app or the browser |
| --- | --- |
| Call the number of the site and talk | The same by voice, plus pictures and lists |
| Attendance, overtime, leave, an advance, material, a danger, pay | The news of the day, read aloud |
| Hear the manager's answer on the next call | One tap to approve |

## Why

People say **"later"**, Site Khabar gets it done **today**. On a construction site work is not refused, it is **put off**: "I will tell you tomorrow", "I will write it down later", "I will call them in the evening". The agent asks today, so nobody has to remember, write or chase. It is for construction companies and builders who run a project end to end.

Built for the [Sarvam Year-End Hackathon 2026](https://www.sarvam.ai/year-end-hackathon), Stop Procrastinating track.

## How a day works

[<img src="docs/images/one-day.webp" width="100%" alt="Morning: the supervisor says in one Hindi sentence that Ramesh plasters and Bikash ties steel. Day: Ramesh answers on a keypad phone that half is done and the cement ran out. Evening: the manager reads the news of today. Bikash is done, Ramesh has no cement, Venkat did not answer.">][video]

| [<img src="docs/images/morning.svg" width="40" alt=""><br>Morning<br>▶ Listen][morning] | [<img src="docs/images/day.svg" width="40" alt=""><br>Day<br>▶ Listen][day] | [<img src="docs/images/evening.svg" width="40" alt=""><br>Evening<br>▶ Listen][evening] |
| :---: | :---: | :---: |
| The supervisor says once who does what | The agent asks each worker how far the work is | The news of the site is read aloud |

### Try it in a minute

No sign-up and no microphone needed. [Try it live][demo]

1. **Morning:** tap **See it work**, then **Say it** and **Yes, save it**. The supervisor speaks Hindi.
2. **Day:** tap **Pick up**, then **Yes, it is me**, and tap how the work went. You answer as the worker. No phone rings.
3. **Evening:** tap **Go to the evening**, then **Listen to the news**. Your own answer is in it, read aloud by Sarvam Bulbul. If something waits for the manager, one tap says yes.

- Work counts as done only when the worker says it. The same round is built for phone calls, which each site switches on for itself. [How the calls work](docs/work-round.md)
- **The phone line is real:** I called it myself, as a worker, in Hindi and Marathi, and it understood attendance, overtime and a danger. [How I checked it](docs/proof.md)

## Features

### Every day

- **Work round:** "Ramesh plasters the third floor, Bikash ties the steel." Each is told in their own language, and asked how far the work is.
- **The Khabar:** the news of the site in about a minute: dangers first, then what is still waiting, since when and for whom. Tap a line to see whose words it comes from.

### Workers

- **Attendance and overtime:** "Full day, two hours of overtime." One yes saves it.
- **Requests:** ask for leave, an advance, material or a tool, and hear the answer on the next call.
- **Danger:** "The railing is loose." It is handled before anything else, and after a yes the manager gets the alert.
- **Pay:** ask about the wages by voice, or see them in the app.

### Supervisors

- **Daily report:** speak it, and it is written down for you.
- **Plan and checks:** set the work of the day, and check what was not certain.

### Managers

- **Decisions:** approve, refuse or ask a question, and the worker hears it on the next call.
- **Attendance and wages:** counted from what was confirmed, with payslips and downloads.
- **Announcements:** say it once, and each worker hears it in their own language.
- **Ask Site Khabar:** "Is there enough cement?" The answer comes with where it looked.
- **Emergency call:** each worker who agreed to be called is asked "are you safe?", and whoever needs help is shown first. Each site switches it on for itself.

### Suppliers and visitors

- **Price round:** in the demo, the agent asks up to three suppliers for stock, price and day. "390 rupees a bag, GST extra." The manager picks.
- **Delivery note:** a photo of it fills the stock list, after you check each row.
- **Visitors:** leave a message or feedback by phone, or with the code at the gate.

### Buyers and partners

- **Enquiries:** "I am looking for a 2 BHK." One yes sends it to the sales team.
- **Site visits and reviews:** the team books the visit, and afterwards the buyer says how it was.
- **Documents:** PAN, Aadhaar or address proof is read after the buyer agrees. It is not verified.
- **Advertisements:** written from the facts sheet and read aloud, a draft until the manager approves.
- **Partners:** register a buyer by talking, and hear at once if the buyer was registered before.

[Everything it does](docs/what-it-does.md) · [What it does for sales](docs/sales.md)

## Demo

[<img src="docs/images/demo-video.webp" width="100%" alt="Demo video, 3 minutes 20 seconds. Say it once, the site reports back. The day begins with: I will tell you later. In the evening everyone has answered">][video]

**[Watch the demo][video]**, 3 min 20 s. In a hurry? [The same in 15 seconds][short]

**Workers can talk to it too**

[<picture><source media="(prefers-reduced-motion: reduce) and (max-width: 600px)" srcset="docs/images/opening-phone-still.webp"><source media="(prefers-reduced-motion: reduce)" srcset="docs/images/opening-still.webp"><source media="(max-width: 600px)" srcset="docs/images/opening-phone.webp"><img src="docs/images/opening.webp" width="100%" alt="One call, and the day's small jobs are done. A worker says in Hindi that they worked the full day and need an advance. Both are noted, saved after one yes and shown on the manager's screen. The manager approves, the worker is told, and a danger is alerted at once."></picture>][demo]

All voices are Sarvam Bulbul.

### More to try

All of it works when you [try it live][demo], in the browser. On your own computer only the row with **Help** needs a key and [its agent](docs/helper.md#switch-it-on).

| Press | Look for |
| --- | --- |
| **Advance** on the start page, then **Nothing more** and **Yes** | The amount is read back, and only the yes saves it |
| **See the manager's screen**, then **Requests** | The same advance waits there, with **Approve** and **Refuse** |
| **Danger** on the start page, then **Yes** | The agent asks at once, and the manager gets the alert |
| **Help** in the menu, then **Is there enough cement?** | The answer, and under it where it looked |
| **Talk as a buyer** on the start page, then **Ask for a 2 BHK** and **Yes** | It is read back, and one yes puts the enquiry under **Sales** |

On your own computer, start the demo again to try the same row twice.

On a phone, **Requests** and **Help** are under **More**.

## Phone app

Workers talk and see their requests and pay. The manager sees the day and answers. If the internet drops in a talk, what you say waits while the app is open. [What it does](docs/mobile.md)

| A worker talks | The manager answers | The start |
| --- | --- | --- |
| [<img src="docs/images/app-talk.webp" alt="A worker says what they did, and three tickets show what was noted: full day, overtime and an advance" width="200">](docs/mobile.md) | [<img src="docs/images/app-answer.webp" alt="A request for leave with Approve, Refuse and Ask" width="200">](docs/mobile.md) | [<img src="docs/images/app-iphone.webp" alt="The first page of the app: I am a worker, I am the manager, and eleven languages" width="200">](docs/mobile.md) |

**On Android**

1. [Download the app][apk].
2. Open the file and allow the install.
3. Tap **I am a worker** and talk. For the manager's side, tap **I am the manager** and **Sign in**, no password needed.

**iPhone:** the same app, [built from the source with Xcode](mobile/README.md).

## Built with Sarvam

| Product | Its job |
| --- | --- |
| Voice Agents | Answers the phone |
| Saaras | Hears the caller in the browser |
| Bulbul | Speaks the replies in the browser and the app, and the news |
| Sarvam 105B | Finds the day, the amount, the place |
| Prism | Sorts the request, spots danger, checks an unclear yes |
| Mayura | Translates plans, announcements and alerts |
| Dictate | Writes down the daily report |
| Document AI | Reads the photo of a delivery note |
| Content Studio | Speaks in the manager's own voice |
| Token Factory | Steps in when Sarvam 105B fails |
| Cowork (Managed Agents) | Answers the manager's questions about the site and the app |

[Why each one, and where it is in the code](docs/sarvam.md)

## How it works

[![The caller speaks to a Sarvam Voice Agent on the phone or to Saaras in the browser. Site Khabar checks, counts and saves after a clear yes, and asks Prism, Sarvam 105B and Bulbul. The manager sees it and answers.](docs/images/how-it-works.webp)](docs/architecture.md)

[One request, step by step](docs/architecture.md#one-request-step-by-step)

## Quick start

You need [uv](https://docs.astral.sh/uv/). This opens the demo site at http://localhost:8010 and calls nobody. The first start downloads what it needs and takes about a minute.

```sh
git clone https://github.com/rahulmahadik/site-khabar && cd site-khabar
uv run python -m app.demo
```

- **Without a key** the ready sentences and all pages work, without sound. Ask Site Khabar is off.
- **To speak or type freely**, write `SARVAM_API_KEY=<YOUR_KEY>` into a new file named `.env` in this folder, and start it again.
- **If port 8010 is taken**, it says so and prints the command with a free one, such as `uv run python -m app.demo 8011`

[Setup](docs/setup.md) has the rest: your own site, Docker, the tests and Ask Site Khabar.

## Results

| Test | Result |
| --- | --- |
| Spoken sentences, the ones I built it with, became the right record | **69&nbsp;of&nbsp;70** |
| Dangers were noticed | **30&nbsp;of&nbsp;30** |
| Everyday sentences, new to the app, were understood | **66&nbsp;of&nbsp;73** |
| Harder sentences, also new to it, were understood | **51&nbsp;of&nbsp;66** |

My own test in 10 languages, computer voices and typed words, 25 and 26 December 2026. [How it was checked](docs/how-well-it-works.md#how-it-was-checked) · [Every number](docs/proof.md)

## Documentation

| Guide | For |
| --- | --- |
| [User guide](docs/user-guide.md) | Managers, supervisors and workers, also in Hindi |
| [Setup](docs/setup.md) and [Phone agent](docs/phone-agent.md) | Running it, and connecting a phone number |
| [Architecture](docs/architecture.md) and [API](docs/api.md), also as a [live page][api] | How a spoken sentence becomes a record |
| [Privacy and security](docs/privacy-and-security.md) | What is kept, and who sees it |
| [All guides](docs/README.md) | The full list |

**Tech stack:** Python, FastAPI, SQLite, HTMX, Tailwind CSS, Flutter and Sarvam AI.

**Folders:** `app` the server and its pages · `mobile` the phone app · `docs` the guides · `evals` the checks of the models · `tests` the tests

## Good to know

- This is not an emergency service: in an emergency call 112.
- Neem Tower, its people and what they say are made up for the demo. The app, the voices and what it understands from your words are real.
- The phone line runs the same app, and its number is in the hackathon entry, for the judges.

[The rest](docs/limits.md)

## License

[MIT](LICENSE). Type: [Anek](https://github.com/EkType/Anek). Icons: [Lucide](https://lucide.dev). Their licenses are in `app/static` and `mobile/fonts`.

[video]: https://youtu.be/BN44aJD37GM
[api]: https://sitekhabar.vitbhatti.com/api-docs
[morning]: https://youtu.be/BN44aJD37GM?t=14
[day]: https://youtu.be/BN44aJD37GM?t=32
[evening]: https://youtu.be/BN44aJD37GM?t=152
[short]: https://cdn.jsdelivr.net/gh/rahulmahadik/site-khabar@d4f9e8e26df036a3327df4af12c1229c26a21084/docs/demo-video-short.mp4
[apk]: https://github.com/rahulmahadik/site-khabar/releases/latest/download/site-khabar.apk
[demo]: https://sitekhabar.vitbhatti.com

<div align="center">

<sub>Built for the [Sarvam Year-End Hackathon](https://www.sarvam.ai/year-end-hackathon) · Made by Rahul Mahadik</sub> [<img src="https://img.shields.io/badge/LinkedIn-1d2a45" height="20" align="absmiddle" alt="LinkedIn">](https://www.linkedin.com/in/rahulmahadik)

</div>
