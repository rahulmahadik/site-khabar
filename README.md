<div align="center">

[<picture><source media="(prefers-reduced-motion: reduce) and (max-width: 600px)" srcset="docs/images/opening-phone-still.webp"><source media="(prefers-reduced-motion: reduce)" srcset="docs/images/opening-still.webp"><source media="(max-width: 600px)" srcset="docs/images/opening-phone.webp"><img src="docs/images/opening.webp" width="100%" alt="Site Khabar. One call, and the day's small jobs are done. A worker says in Hindi that they worked the full day and need an advance. Both are noted, saved after one yes and shown on the manager's screen. The manager approves, the worker is told, and a danger turns the screen red."></picture>][demo]

**A voice AI agent for construction sites. Workers just speak, in ten Indian languages or English.**

### [▶ Try the live demo][demo] · [Watch the film][film] · [Run it](#run-it)

[![Tests](https://img.shields.io/github/actions/workflow/status/rahulmahadik/site-khabar/tests.yml?branch=main&label=Tests)](https://github.com/rahulmahadik/site-khabar/actions/workflows/tests.yml) [![MIT licence](https://img.shields.io/badge/Licence-MIT-586679)](LICENSE)

Solo entry for the [Sarvam Year-End Hackathon 2026](https://www.sarvam.ai/year-end-hackathon), Stop Procrastinating track

</div>

## One call, step by step

<p align="center">
<img src="docs/images/step-1.webp" width="272" alt="1. The worker speaks. In Hindi: I need an advance of two thousand rupees for medicine">
<img src="docs/images/step-2.webp" width="272" alt="2. It is noted and read back. The line has noted an advance of 2,000 rupees">
<img src="docs/images/step-3.webp" width="272" alt="3. One yes saves it. The line asks if everything is right, and the worker says yes">
<img src="docs/images/step-4.webp" width="272" alt="4. The manager sees it, in English and in the worker's own words, with Approve and Refuse">
<img src="docs/images/step-5.webp" width="272" alt="5. The manager answers: approved, come to the office after four">
<img src="docs/images/step-6.webp" width="272" alt="6. The worker is told, in Hindi">
<img src="docs/images/step-7.webp" width="272" alt="7. A danger goes straight to the top, in red on the manager's screen">
</p>

[A whole call, word for word](docs/user-guide.md#one-call-word-for-word)

## Built with Sarvam

| Product | Its job |
| --- | --- |
| Voice Agents | Answers the phone |
| Saaras | Hears the worker in the browser |
| Bulbul | Speaks every answer |
| Sarvam 105B | Finds the day, the sum, the place |
| Prism | Notices a danger and a clear yes |
| Mayura | Translates answers, plans and alerts |
| Dictate | Writes down the daily report |
| Document AI | Reads the photo of a delivery note |
| Content Studio | Speaks in the manager's own voice, beta |
| Token Factory | Steps in when Sarvam 105B fails |
| Cowork | Answers questions from the guides |

[Why each one, and where it is in the code](docs/sarvam.md)

## The film

[![A danger report on the manager's screen, with a play button](docs/images/film.webp)][film]

Made-up people, and all voices are Sarvam Bulbul. Short of time? [The danger alert in 15 seconds][clip].

## The app

**Android app for the worker and the manager.** [What it does](docs/mobile.md)

![Five screens of the app: start, a talk, the worker's requests, Today and a request to answer](docs/images/app-wide.webp)

## How it works

![The worker speaks to a Sarvam Voice Agent on the phone or to Saaras in the browser. My code checks, counts and saves after a clear yes, and asks Prism, Sarvam 105B and Bulbul. The manager sees it and answers.](docs/images/how-it-works.webp)

[One request, step by step](docs/architecture.md#one-request-step-by-step)

## How well it works

| **69 of 70** | **30 of 30** | **66 of 73** |
| --- | --- | --- |
| spoken sentences became the right record | dangers were noticed | everyday sentences, new to the app, were understood |

My own small check in ten languages, with computer voices and typed words. The single steps were asked on 25 December 2026, the whole path on 26 December. [How it was checked, and every miss](docs/how-well-it-works.md)

## Run it

You need [uv](https://docs.astral.sh/uv/). This opens a made-up site at http://localhost:8010 and calls nobody.

```sh
git clone https://github.com/rahulmahadik/site-khabar && cd site-khabar
uv run python -m app.demo
```

To speak freely, put a Sarvam API key in `.env`. [Setup](docs/setup.md) has the rest.

## Guides

[User guide, also in Hindi](docs/user-guide.md) · [Setup](docs/setup.md) · [Phone agent](docs/phone-agent.md) · [Architecture](docs/architecture.md) · [Privacy and security](docs/privacy-and-security.md) · [API](docs/api.md) · [**All guides**](docs/README.md)

## Limits

It is not an emergency service: in an emergency call 112. [Known limits](docs/limits.md)

## Licence

[MIT](LICENSE). Type: [Anek](https://github.com/EkType/Anek). Icons: [Lucide](https://lucide.dev). Their licences are in `app/static` and `mobile/fonts`.

[film]: https://cdn.jsdelivr.net/gh/rahulmahadik/site-khabar@0fc1e89446180a76cb185928de70442b50091975/docs/film.mp4
[clip]: https://cdn.jsdelivr.net/gh/rahulmahadik/site-khabar@0fc1e89446180a76cb185928de70442b50091975/docs/danger-alert.mp4
[demo]: https://protest-acre-aware-counsel.trycloudflare.com
