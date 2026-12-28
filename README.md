<div align="center">

[![Tests](https://img.shields.io/github/actions/workflow/status/rahulmahadik/site-khabar/tests.yml?branch=main&label=Tests)](https://github.com/rahulmahadik/site-khabar/actions/workflows/tests.yml)
![6,000+ tests](https://img.shields.io/badge/Test%20cases-6%2C000%2B-1c7a45)
![Coverage 97%](https://img.shields.io/badge/Coverage-97%25-1c7a45)
[![Built with Sarvam AI, 11 products](https://img.shields.io/badge/Built%20with%20Sarvam%20AI-11%20products-f5a300)](#built-with-sarvam)
![11 languages](https://img.shields.io/badge/Languages-11-f5a300)
![Python 3.15](https://img.shields.io/badge/Python-3.15-1d2a45)
![FastAPI](https://img.shields.io/badge/FastAPI-1d2a45)
![SQLite](https://img.shields.io/badge/SQLite-1d2a45)
![Flutter phone app](https://img.shields.io/badge/Flutter-phone%20app-1d2a45)
[![MIT license](https://img.shields.io/badge/License-MIT-586679)](LICENSE)
[![Last commit](https://img.shields.io/github/last-commit/rahulmahadik/site-khabar/main?label=Last%20commit&color=586679)](https://github.com/rahulmahadik/site-khabar/commits/main)

[![Live demo](https://img.shields.io/badge/Live%20demo-f5a300?style=for-the-badge)][demo]
[![Demo video](https://img.shields.io/badge/Demo%20video-34507a?style=for-the-badge)][video]

<img src="app/static/logo.svg" width="72" alt="">

# Site Khabar

# एक बार बोल दो।<br>शाम को साइट की पूरी ख़बर।

**Say it once. The site reports back.**

The voice AI agent for construction sites. It gives out the work, asks every worker how it went, with ten Indian languages and English right there, and in the evening tells you the news of your site.

Built for the [Sarvam Year-End Hackathon 2026](https://www.sarvam.ai/year-end-hackathon), Stop Procrastinating track

On a site, work is not refused, it is put off: I will tell you tomorrow, I will write it down later, I will call them in the evening. **The agent asks today, so nobody has to remember, write or chase.** The supervisor does not put off asking, the worker does not put off telling, the office does not put off writing it down.

In the live demo you answer as the worker, in the browser. The same round is built for phone calls, which each site switches on for itself. [How the calls work](docs/work-round.md)

**10 Indian languages and English · Phone, browser and app · 11 Sarvam products**

I called the real phone line in Hindi and Marathi, and it understood attendance, overtime and a danger. [How it was checked](docs/proof.md). In [my own test](#results), 30 of 30 dangers were noticed, and 69 of the 70 sentences I built it with became the right record.

[Live demo][demo] · [Demo video][video] · [Quick start](#quick-start) · [Architecture](docs/architecture.md) · [Guides](#documentation)

<img src="docs/images/story.webp" width="100%" alt="Morning: the supervisor says in one Hindi sentence what Ramesh and Bikash do, and each is told in Hindi or Bengali. Day: Bikash says the work is done, Ramesh says half is done and the cement ran out. Evening: the news of today, with one done, one half done, one stuck and one without an answer.">

</div>

## Try it in a minute

No sign-up and no microphone needed. [Open the live demo][demo]

1. **Morning:** tap **Play the story**, then **Say it** and **Yes, save it**. The supervisor has given out the work.
2. **Day:** tap **Pick up**, show the ID, and tap how the work went. You play the worker. No phone rings.
3. **Evening:** tap **Hear the news of today**. Your own answer is in it, read aloud by Sarvam Bulbul, and so is what is still waiting.

Work counts as done only when the worker says it. The other workers are sample data.

## Features

**The day of the site**
- **Work round:** say once who does what, and the agent asks each worker how far it is.
- **The Khabar:** the news of the site, once a day in about a minute. Tap a line to see whose words it comes from.

**Phone app**, for the worker and the manager. [What it does](docs/mobile.md)
- **Android:** talk and see your requests and pay, or answer requests as the manager.
- **[Download for Android][apk]:** open the file and allow your browser to install it. Android may ask you to confirm the install. The checksum is beside it in the [release][release]. To see the demo, all sample data, choose **I am the manager** and press **Sign in** without a password.
- **iPhone:** the same app also runs on iPhone, in Apple's simulator.
- **If the internet drops in a talk,** what you say waits while the app is open, and a tap sends it.

| A worker talks, Android | The manager answers, Android | The start, iPhone simulator |
| --- | --- | --- |
| <img src="docs/images/app-talk.webp" alt="A worker says what they did, and three tickets show what was noted: full day, overtime and an advance" width="200"> | <img src="docs/images/app-answer.webp" alt="A request for leave with Approve, Refuse and Ask" width="200"> | <img src="docs/images/app-iphone.webp" alt="The first page of the app: I am a worker, I am the manager, and eleven languages" width="200"> |

**Workers**
- **Attendance:** say the day and the overtime, and one yes saves it. Overtime told later waits for the manager.
- **Requests:** ask for leave, an advance, material or a tool, and hear the answer on the next call.
- **Danger:** say it once, and after your yes the manager gets the alert.

**Supervisors**
- **Daily report:** speak it, and it is written down for you.
- **Plan and checks:** set the work of the day, and check what was not certain.

**Managers**
- **Decisions:** approve requests, see the wages, and announce news in every worker's language.
- **Ask Site Khabar:** ask in your own words, and see where the answer comes from.

**Suppliers and visitors**
- **Suppliers:** in the demo, the agent asks for stock, price and day, and the manager picks.
- **Visitors:** leave a message or feedback by phone, or with the code at the gate.

**Buyers and partners**
- **Buyers:** enquire about a flat in your own language, and one yes sends it to the sales team, who book the site visit.
- **Papers and advertisements:** a photo of a paper is read after the buyer agrees, and an advertisement is written and read aloud for the manager to approve.
- **Partners:** register a buyer by talking. [What it does for sales](docs/sales.md)

[Everything it does](docs/what-it-does.md)

## Demo

**Demo video (2 min 25 s)**

[<img src="docs/images/demo-video.webp" width="100%" alt="Demo video, 2 minutes 25 seconds. Say it once, the site reports back. Morning: the work, day: the answers, evening: the news">][video]

In a hurry? [The same in 15 seconds][short]

**Workers can talk to it too**

[<picture><source media="(prefers-reduced-motion: reduce) and (max-width: 600px)" srcset="docs/images/opening-phone-still.webp"><source media="(prefers-reduced-motion: reduce)" srcset="docs/images/opening-still.webp"><source media="(max-width: 600px)" srcset="docs/images/opening-phone.webp"><img src="docs/images/opening.webp" width="100%" alt="One call, and the day's small jobs are done. A worker says in Hindi that they worked the full day and need an advance. Both are noted, saved after one yes and shown on the manager's screen. The manager approves, the worker is told, and a danger is alerted at once."></picture>][demo]

Sample data. All voices are Sarvam Bulbul.

### More to try

All of it works in the live demo, in the browser. The number of the phone line is in the hackathon entry, for the judges, and both use the same app.

| Press | Look for |
| --- | --- |
| **Advance** on the start page, then **Nothing more** and **Yes** | The amount is read back, and only the yes saves it |
| **See the manager's screen**, then **Requests** | The same advance waits there, with **Approve** and **Refuse** |
| **Danger** on the start page, then **Yes** | The agent asks at once, and the manager gets the alert |
| **Help** in the menu, then **Is there enough cement?** [How it works](docs/helper.md) | The answer, and under it where it looked |
| **Talk as a buyer** on the start page, then **Ask for a 2 BHK** and **Yes** | It is read back, and one yes puts the enquiry under **Sales** |

On a phone, **Requests** and **Help** are under **More**.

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

![The caller speaks to a Sarvam Voice Agent on the phone or to Saaras in the browser. Site Khabar checks, counts and saves after a clear yes, and asks Prism, Sarvam 105B and Bulbul. The manager sees it and answers.](docs/images/how-it-works.webp)

[One request, step by step](docs/architecture.md#one-request-step-by-step)

## Quick start

You need [uv](https://docs.astral.sh/uv/). This opens a sample site at http://localhost:8010 and calls nobody. The first start downloads what it needs and takes about a minute.

```sh
git clone https://github.com/rahulmahadik/site-khabar && cd site-khabar
uv run python -m app.demo
```

- **Without a key** the ready sentences and all pages work, without sound. Ask Site Khabar is off.
- **To speak or type freely**, write `SARVAM_API_KEY=<YOUR_KEY>` into a new file named `.env` in this folder, and start it again.
- **If port 8010 is taken**, it says so and prints the command with a free one, such as `uv run python -m app.demo 8011`

[Setup](docs/setup.md) has the rest: your own site, Docker, the tests and Ask Site Khabar.

## Results

| **69 of 70** | **30 of 30** |
| --- | --- |
| spoken sentences, the ones I built it with, became the right record | dangers were noticed |
| **66 of 73** | **51 of 66** |
| everyday sentences, new to the app, were understood | harder sentences, also new to it, were understood |

My own test in ten languages, computer voices and typed words, 25 and 26 December 2026. [How it was checked](docs/how-well-it-works.md#how-it-was-checked) · [Every number](docs/proof.md)

## Documentation

| Guide | For |
| --- | --- |
| [User guide](docs/user-guide.md) | Managers, supervisors and workers, also in Hindi |
| [Setup](docs/setup.md) and [Phone agent](docs/phone-agent.md) | Running it, and connecting a phone number |
| [Architecture](docs/architecture.md) and [API](docs/api.md) | How a spoken sentence becomes a record |
| [Privacy and security](docs/privacy-and-security.md) | What is kept, and who sees it |
| [All guides](docs/README.md) | The full list |

**Tech stack:** Python, FastAPI, SQLite, HTMX, Tailwind CSS, Flutter and Sarvam AI.

**Folders:** `app` the server and its pages · `mobile` the phone app · `docs` the guides · `evals` the checks of the models · `tests` the tests

## Good to know

This is not an emergency service: in an emergency call 112. [The rest](docs/limits.md)

## License

[MIT](LICENSE). Type: [Anek](https://github.com/EkType/Anek). Icons: [Lucide](https://lucide.dev). Their licenses are in `app/static` and `mobile/fonts`.

[video]: https://cdn.jsdelivr.net/gh/rahulmahadik/site-khabar@9087d6d906f876927750d742ddb3e4c5c4264487/docs/demo-video.mp4
[short]: https://cdn.jsdelivr.net/gh/rahulmahadik/site-khabar@9087d6d906f876927750d742ddb3e4c5c4264487/docs/demo-video-short.mp4
[apk]: https://github.com/rahulmahadik/site-khabar/releases/latest/download/site-khabar.apk
[release]: https://github.com/rahulmahadik/site-khabar/releases/latest
[demo]: https://sitekhabar.vitbhatti.com
