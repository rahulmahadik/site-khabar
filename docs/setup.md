# Setup

## What you need

- [uv](https://docs.astral.sh/uv/). It installs the right Python for you.
- A Sarvam API key, to hear and speak and to understand free words. The ready sentences and all pages work without one.

## Look around first

```sh
uv run python -m app.demo
```

Open http://localhost:8010 and choose the worker's side or the manager's screen. There is no sign in. It uses its own database, which is thrown away when you stop it. The ready sentences work even without a key, but without sound.

- **With a key:** write `SARVAM_API_KEY=<YOUR_KEY>` into a file named `.env` in the main folder and start the demo again.
- **Ask Site Khabar** needs the key and one more command, see [Switch it on](helper.md#switch-it-on).
- **If the port is taken:** the command says so and prints itself with a free one, such as `uv run python -m app.demo 8011`.

The demo has two sample sites and six weeks of records that end today, with an example of every state in the app. Its calls went through the real agent, so the answers in the call log are the ones the app gives.

## A demo for strangers

```sh
SARVAM_API_KEY=<YOUR_KEY> uv run python -m app.public_demo
```

It runs on http://localhost:8030 and can be put behind an HTTPS address.

- Every visitor gets a private copy of the sample site. Unused for two hours, it is deleted.
- The main address always shows the start page. Someone who comes back can continue where they were or start fresh.
- Nobody has to give a phone number. Where one is needed, a sample number is there already, and a real one is refused in every form, in everything that is typed and when it is spoken to the sales line.
- There is no phone line, no password sign in and no way to call out. Uploads are small, and search engines are asked not to list it.
- Ready sentences and own words both use Sarvam, up to an estimated ₹20 a day for a visitor, ₹50 for all visitors from one network and ₹100 for everyone. After that a message points to the ready sentences, which then get a stored answer. That answer also helps out when the models are slow or down, and no Sarvam product is named under it. The limits are at the top of `app/budget.py`.

## Your own site

If you already made `.env` for the demo, keep it and add the line `CONSOLE_PASSWORD=` to it. If not:

```sh
cp -n .env.example .env
```

Open `.env` and fill in `CONSOLE_PASSWORD` with at least 12 characters. Without it nobody can sign in. Everything else can wait. Then start the app:

```sh
uv run uvicorn app.main:app --no-access-log
```

Open http://localhost:8000 and sign in with that password. If the port is taken, add `--port 8001`. After a change in `.env`, start the app again. The app starts with eight sample workers. Your records are kept in `site_khabar.db`, next to the code.

| Setting | Needed for | Notes |
| --- | --- | --- |
| `SARVAM_API_KEY` | Hearing, speaking, translating, reading a delivery note | |
| `CONSOLE_PASSWORD` | Signing in as the manager | At least 12 characters |
| `MANAGER_NAME` | Showing the manager's name on approvals and changes | Optional |
| `GUEST_PIN` | Letting someone look without changing anything | At least 6 characters. Optional |
| `AGENT_SECRET` | The phone line | A long random value of your own. See [Connect a phone agent](phone-agent.md) |
| `WEBHOOK_SIGNING_SECRET` | The end of each phone call | Shown by Sarvam when you save the webhook |
| `COWORK_AGENT_ID` | Ask Site Khabar | Filled in by `uv run python -m app.make_agent`. Off while it is empty. See [Ask Site Khabar](helper.md) |
| `COWORK_KEY` | Optional: asking from your own Cowork chat | A long random value of your own, at least 32 characters and not the same as `AGENT_SECRET`. Off while it is empty. See [Your own Cowork chat](helper.md#your-own-cowork-chat) |
| `OUTBOUND_CALLS` and the settings below it | Emergency calls to workers | Nobody is called unless this is `on` and the rest is filled in. See [Emergency calls](emergency-calls.md) |
| `CALL_BACKS`, `CALL_BACKS_A_DAY` | Calling a worker with the manager's answer | Nobody is called back unless the first is `on`. At most 20 tries a day if the second is left out. See [Calling a worker back](call-back.md) |
| `WORK_ROUND`, `WORK_ROUND_AT` | Telling workers their task by phone, and asking how far it is | Nobody is called about work unless the first is `on`. The second is `16:00` if left out. See [The work round](work-round.md) |
| `OUTBOUND_TEST_NUMBERS` | Trying the calls safely | While it is filled in, no other number is ever called |
| `MANAGER_PHONE` | Ringing the manager about a danger | With + and the country code. Needs calling to be set up |
| `MANAGER_LANGUAGE` | The language of that call | `hi-IN`, which is Hindi, if left out. For another language a code such as `ta-IN` |
| `MORNING_SUMMARY` | The summary of the day before on Today | On if left out. `off` saves what Sarvam takes for it |
| `SITE_TIMEZONE` | The clock for days, times and greetings | A name such as `Asia/Kolkata`, which is used if this is empty. All sites share it |
| `BACKUP_FOLDER` | A copy of the records each day | The last seven are kept. See [Back up](#back-up) |
| `FETCH_MISSED_CALLS`, `VOICE_AGENTS_APP_ID` | Fetching calls that came while the app was off | Off unless the first is `on`. See [below](#calls-while-the-app-was-off) |

The **Settings** page shows which of the main ones are switched on, never their values.

A phone agent needs the app at an HTTPS address that Sarvam can reach. The microphone works on `localhost` or over HTTPS. Browsers block it on any other address.

## A sample week

To fill your own site with a week of records, as long as it has no attendance yet:

```sh
uv run python -m app.sample_week
```

The eight workers, their wages and work, and the site are sample data. Two of them share a name and a phone on purpose, so only the employee ID tells them apart. Their phone numbers are not valid Indian numbers.

## Keep it running

If the app stops, phone calls cannot be saved. Let the computer start it again by itself, keep the computer awake, and do the same for the program that gives it an HTTPS address. After a crash the app can start again at once. A report is saved completely or not at all.

On Linux, put this in `/etc/systemd/system/site-khabar.service`, with your own folder and user, and run `sudo systemctl enable --now site-khabar`:

```ini
[Unit]
Description=Site Khabar
After=network-online.target
Wants=network-online.target

[Service]
User=<USER>
WorkingDirectory=<FOLDER>
ExecStart=<FOLDER>/.venv/bin/uvicorn app.main:app --port 8000 --no-access-log
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
```

On a Mac, save this as `~/Library/LaunchAgents/site-khabar.plist` and run `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/site-khabar.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>site-khabar</string>
  <key>WorkingDirectory</key><string><FOLDER></string>
  <key>ProgramArguments</key>
  <array>
    <string><FOLDER>/.venv/bin/uvicorn</string>
    <string>app.main:app</string>
    <string>--port</string><string>8000</string>
    <string>--no-access-log</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
</dict>
</plist>
```

macOS keeps background programs out of Documents, Desktop and Downloads, so put the folder somewhere else.

Run one copy of the app for one database.

## With Docker

`compose.yaml` runs the phone line app and the [public demo](#a-demo-for-strangers) on any machine with Docker Compose. Make `.env` first, as for [your own site](#your-own-site). Then:

```sh
docker compose up -d --build
docker compose ps
```

| | Phone line app | Public demo |
| --- | --- | --- |
| Address on the machine | `http://127.0.0.1:8020` | `http://127.0.0.1:8030` |
| Settings | Everything in `.env` | Only `DEMO_SARVAM_API_KEY` and the clock |
| Ask Site Khabar | On with `COWORK_AGENT_ID` | Off, because `compose.yaml` passes no agent to it |
| Kept | Records, and a copy for each of the last seven days | Only what it spent today |
| Most memory | 1 GB | 1.5 GB |

- The first build takes a few minutes. After that both show `healthy` within a minute or two.
- If 8020 or 8030 is taken, change that number under `ports` in `compose.yaml`.
- `docker compose down` stops both and keeps the records.
- They share no network, no records and no settings. Neither runs as root or can change its own files.
- Both start again by themselves after a crash or a restart, as long as Docker starts with the machine.
- They listen on the machine itself only. Put a program in front that gives an HTTPS address and passes on the visitor's address in `X-Forwarded-For`. Give each its own address or port, not a path.
- Write passwords and secrets in `.env` with letters and numbers only. Docker gives `$` a meaning of its own.
- To update, get the new code and run the first command again.
- The machine needs at least two processors.

## Watch it

`/health` needs no sign in and says nothing about the site. It answers 200 when reports can be saved, and 503 when they cannot. No answer means the app or its address is down. Let a monitoring service ask your HTTPS address every minute and message you, because a console that is off cannot warn anyone.

```sh
curl -i <YOUR_ADDRESS>/health
```

`"sarvam": "failing"` still comes with 200. Attendance and danger by phone go on without Sarvam's models. `"sarvam": "off"` means that no key is set.

## Calls while the app was off

The app notes when it was off or could not save. If the [webhook](phone-agent.md#7-webhook) of a call from that time arrives later, the worker's words go under **To check**, marked "The app was not answering during this call". They never count by themselves.

Sarvam's docs do not say that a failed webhook is sent again by itself. There are two ways to get those calls:

- **By hand.** Sarvam can [send chosen calls again](https://docs.sarvam.ai/api-reference/deployments/webhooks/retry).
- **By itself.** Set `FETCH_MISSED_CALLS=on` with `SARVAM_VOICE_AGENTS_API_KEY`, `VOICE_AGENTS_ORG_ID`, `VOICE_AGENTS_WORKSPACE_ID` and `VOICE_AGENTS_APP_ID`. The app then reads [Sarvam's call log](https://docs.sarvam.ai/api-reference/analytics/interactions) for those times only, about every five minutes, until no call from then can still be going on.

Without any of this, look at the call log in Sarvam after the app was off.

## Back up

Set `BACKUP_FOLDER` to the full path of a folder that exists, and the app puts a copy of the records there each day and keeps the last seven. The copy is made in the first hours of a day, so it holds everything up to the day before. To get the 26th back, take the file of the 27th. Copy them to another machine too, because a broken disk takes both. With Docker this is on, and this brings a copy back:

```sh
docker compose stop phone
docker compose run --rm --no-deps phone sh -c \
  'rm -f /data/site_khabar.db-journal && cp /backups/site-khabar-<YYYY-MM-DD>.db /data/site_khabar.db'
docker compose start phone
```

Without that setting, stop the app and copy `site_khabar.db`. A database made by an older version is brought up to date when the app starts, so copy it before updating. One file suits a few sites, not a large company.

## Tests

```sh
uv run pytest
```

This can take half an hour. Four at a time are faster:

```sh
uv run --with pytest-xdist pytest -n 4
```

How much of the app the tests reach. GitHub checks that it is at least 97 percent of the lines:

```sh
uv run --with pytest-cov pytest --cov=app
```

There are more than 7,000 automated tests. They use a stand-in for Sarvam, so they need no key and cost nothing. The ones for phone screens open the pages in Chrome, and are left out if Chrome is not installed. They also fail if a real looking phone number, a tunnel address or a secret is about to be committed.

Ruff checks the code for unused names, common mistakes and the order of imports. GitHub runs the same check:

```sh
uv run ruff check
```

## Change the words

- Each language is one file in `app/words/languages`. Adding a file adds a language, if Bulbul can speak it. Then run `uv run python -m app.spoken_clips` to record its two lines for when speech fails.
- `app/words/construction.toml` holds what ties the app to a construction site: the topics, who each one goes to, and the words to listen for.

## Changing the look

This needs [Node.js](https://nodejs.org). After changing templates or styles:

```sh
npm install
npm run css
```

`npm run assets` packs the fonts and icons again.
