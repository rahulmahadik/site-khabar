<div align="center">

# <img src="app/static/logo.svg" height="36" align="absmiddle" alt=""> Site Khabar

# एक बार बोल दो।<br>शाम को साइट की पूरी ख़बर।

### Say it once. The site reports back.

The voice AI agent for construction sites, in ten Indian languages and English.

[![Live demo](https://img.shields.io/badge/Live%20demo-f5a300?style=for-the-badge)][demo] [![Demo video](https://img.shields.io/badge/Demo%20video-34507a?style=for-the-badge)][video] [![Android app](https://img.shields.io/badge/Android%20app-1c7a45?style=for-the-badge)](#phone-app)

[![Tests](https://img.shields.io/github/actions/workflow/status/rahulmahadik/site-khabar/tests.yml?branch=main&label=Tests)](https://github.com/rahulmahadik/site-khabar/actions/workflows/tests.yml) ![6,000+ tests](https://img.shields.io/badge/Test%20cases-6%2C000%2B-1c7a45) [![Built with Sarvam AI, 11 products](https://img.shields.io/badge/Sarvam-11%20products-f5a300)](#built-with-sarvam) ![11 languages](https://img.shields.io/badge/Languages-11-f5a300) [![MIT license](https://img.shields.io/badge/License-MIT-586679)](LICENSE)

<img src="docs/images/story.webp" width="100%" alt="Morning: the supervisor says in one Hindi sentence what Ramesh and Bikash do, and each is told in Hindi or Bengali. Day: Bikash says the work is done, Ramesh says half is done and the cement ran out. Evening: the news of today, with one done, one half done, one stuck and one without an answer.">

</div>

## Why

On a construction site work is not refused, it is **put off**: I will tell you tomorrow, I will write it down later, I will call them in the evening. Site Khabar asks today, so nobody has to remember, write or chase.

Built for the [Sarvam Year-End Hackathon 2026](https://www.sarvam.ai/year-end-hackathon), Stop Procrastinating track.

## How a day works

| <img src="docs/images/morning.svg" width="40" alt=""><br>Morning | <img src="docs/images/day.svg" width="40" alt=""><br>Day | <img src="docs/images/evening.svg" width="40" alt=""><br>Evening |
| :---: | :---: | :---: |
| The supervisor says once who does what | The agent asks each worker how far it is | The news of the site is read aloud |

### Try it in a minute

No sign-up and no microphone needed. [Open the live demo][demo]

1. **Morning:** tap **Play the story**, then **Say it** and **Yes, save it**.
2. **Day:** tap **Pick up**, show the ID, and tap how the work went. You play the worker. No phone rings.
3. **Evening:** tap **Hear the news of today**. Your own answer is in it, read aloud by Sarvam Bulbul.

Work counts as done only when the worker says it. The same round is built for phone calls, which each site switches on for itself. [How the calls work](docs/work-round.md)

**The phone line is real:** I called it myself, as a worker, in Hindi and Marathi, and it understood attendance, overtime and a danger. [How I checked it](docs/proof.md)

## Features

| Who | What they say | What happens |
| --- | --- | --- |
| **Worker** | "Full day, two hours of overtime, and the railing is loose" | The danger comes first: a yes alerts the manager. Another yes saves the day |
| **Supervisor** | "Ramesh plasters the third floor, Bikash ties the steel" | Each is told in their own language, and asked in the afternoon |
| **Manager** | "Is there enough cement?" | The answer comes with where it looked |
| **Supplier**, in the demo | "390 rupees a bag, GST extra" | The offers stand side by side, and the manager picks |
| **Visitor** | "Nobody was at the gate" | The message reaches the manager |
| **Buyer** | "I am looking for a 2 BHK" | One yes sends the enquiry to the sales team |

There is more: leave, advances, pay, material, daily reports, delivery notes and announcements. [Everything it does](docs/what-it-does.md) · [Five more things to try](docs/what-it-does.md#try-it-in-the-live-demo) · [Sales](docs/sales.md)

## Phone app

For the worker and the manager. [What it does](docs/mobile.md)

| A worker talks | The manager answers | The start, iPhone simulator |
| --- | --- | --- |
| <img src="docs/images/app-talk.webp" alt="A worker says what they did, and three tickets show what was noted: full day, overtime and an advance" width="200"> | <img src="docs/images/app-answer.webp" alt="A request for leave with Approve, Refuse and Ask" width="200"> | <img src="docs/images/app-iphone.webp" alt="The first page of the app: I am a worker, I am the manager, and eleven languages" width="200"> |

**On Android**

1. [Download the app][apk].
2. Open the file and allow the install.
3. Choose **I am the manager** and press **Sign in**. No password is needed for the demo. Then choose who to be: the manager or a worker.

**On iPhone:** the same app runs in Apple's iPhone simulator.

## Demo video

[<img src="docs/images/demo-video.webp" width="100%" alt="Demo video, 2 minutes 25 seconds. Say it once, the site reports back. Morning: the work, day: the answers, evening: the news">][video]

2 min 25 s. In a hurry? [The same in 15 seconds][short]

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

![Python 3.15](https://img.shields.io/badge/Python-3.15-1d2a45) ![Coverage 97%](https://img.shields.io/badge/Coverage-97%25-1c7a45)

**Folders:** `app` the server and its pages · `mobile` the phone app · `docs` the guides · `evals` the checks of the models · `tests` the tests

## Good to know

- This is not an emergency service: in an emergency call 112.
- Neem Tower, its people and what they say are made up for the demo. The app, the voices and what it understands from your words are real.
- The phone line runs the same app, and its number is in the hackathon entry, for the judges.

[The rest](docs/limits.md)

## License

[MIT](LICENSE). Type: [Anek](https://github.com/EkType/Anek). Icons: [Lucide](https://lucide.dev). Their licenses are in `app/static` and `mobile/fonts`.

[video]: https://cdn.jsdelivr.net/gh/rahulmahadik/site-khabar@9087d6d906f876927750d742ddb3e4c5c4264487/docs/demo-video.mp4
[short]: https://cdn.jsdelivr.net/gh/rahulmahadik/site-khabar@9087d6d906f876927750d742ddb3e4c5c4264487/docs/demo-video-short.mp4
[apk]: https://github.com/rahulmahadik/site-khabar/releases/latest/download/site-khabar.apk
[demo]: https://sitekhabar.vitbhatti.com
