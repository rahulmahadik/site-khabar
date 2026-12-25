# Setup

## What you need

- [uv](https://docs.astral.sh/uv/). It installs the right Python for you.
- A Sarvam API key, to hear and speak. Everything else works without one.

## Look around first

```sh
uv run python -m app.demo
```

Open http://localhost:8010 and choose **Open the demo**. It uses its own database, which is thrown away when you stop it.

## Your own site

```sh
cp .env.example .env
uv sync
uv run uvicorn app.main:app
```

Fill in `.env` before starting. Then open http://localhost:8000 and sign in. The app starts with eight made-up workers. Your records are kept in `site_khabar.db`, next to the code.

| Setting | Needed for | Notes |
| --- | --- | --- |
| `SARVAM_API_KEY` | Hearing, speaking, translating, reading a challan | |
| `CONSOLE_PASSWORD` | Signing in as the manager | At least 12 characters |
| `MANAGER_NAME` | Showing the manager's name on approvals and changes | Optional |
| `SUPERVISOR_PASSWORD` | One shared login for supervisors | At least 12 characters. Optional. A login for each person is better, under **Settings** |
| `GUEST_PIN` | Letting someone look without changing anything | At least 6 characters. Optional |
| `AGENT_SECRET` | The phone line | A long random value of your own. See [Connect a phone agent](phone-agent.md) |
| `WEBHOOK_SIGNING_SECRET` | The end of each phone call | Shown by Sarvam when you save the webhook |
| `OUTBOUND_CALLS` | Emergency calls to workers | Nobody is called unless this is `on` and the ids below are set |
| `SARVAM_VOICE_AGENTS_API_KEY`, `VOICE_AGENTS_ORG_ID`, `VOICE_AGENTS_WORKSPACE_ID`, `EMERGENCY_CAMPAIGN_ID` | Emergency calls | From your Voice Agents campaign |
| `CAMPAIGN_SIGNING_SECRET` | Call results in the console | From the campaign's webhook |
| `MANAGER_PHONE` | Ringing the manager about a danger | With + and the country code. Needs calling to be set up |

The **Settings** page shows which of these are switched on, never their values.

A phone agent needs the app at an HTTPS address that Sarvam can reach. The microphone works on `localhost` or over HTTPS. Browsers block it on any other address.

## A made-up week

To fill an empty database with a week of records:

```sh
uv run python -m app.sample_week
```

## Back up

Stop the app and copy `site_khabar.db`. A database made by an older version is brought up to date when the app starts, so copy it before updating.

## Tests

```sh
uv run pytest
```

There are more than 1,100. They use faked Sarvam calls, so they need no key and cost nothing. They also fail if a real looking phone number, a tunnel address or a secret is about to be committed.

## Changing the look

After changing templates or styles:

```sh
npm install
npm run css
```

`npm run assets` packs the fonts and icons again.
