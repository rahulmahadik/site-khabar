# API and data

## Endpoints for a phone agent

[Connect a phone agent](phone-agent.md) shows how to set these up in Sarvam. All are `POST` with JSON and need `Authorization: Bearer <AGENT_SECRET>`. Without a secret in `.env` they answer 503. Every body can carry the call's `interaction_id`, `phone` and `language_name`.

Every field may arrive as text, such as `"true"` or `"2.0"`, or be empty or missing. A clear value is understood in any letter case. An empty one counts as not said. For anything unclear, and for an amount or a day that is missing, the status is `ask` and `say` asks for it again. A danger that is not a clear `false` or `no` counts as danger. Without an `interaction_id`, the newest open call from the same phone in the last hour is used.

| Path | What it does |
| --- | --- |
| `/tools/caller` | Starts the call. Says who is calling, what to greet them with, and their language by name in `first_language` |
| `/tools/identity` | For a phone that is not known. Takes a name and site, or an employee ID, and reads the name back |
| `/tools/pin` | Checks a worker's PIN on another phone, if the site uses PINs |
| `/tools/message` | Keeps the caller's words when it cannot tell who they are |
| `/tools/request` | Anything in the caller's own words, in one field called `words`. The app sorts it, also when it holds several things or changes something noted before. `finished` says that the caller is done, and the reply asks for the one yes |
| `/tools/attendance` | Today's attendance and overtime |
| `/tools/times` | When the worker came and left, as they say it |
| `/tools/transport` | The ride to or from the site: picked up, waiting, missed, late or dropped |
| `/tools/wages` | What is earned and still to pay, only for the worker's own phone |
| `/tools/advance`, `/tools/leave`, `/tools/material` | Requests for the manager |
| `/tools/safety` | A safety report. For a danger an approved worker is asked at once, and the yes starts the alarm. If the caller is not an approved worker, a person has to confirm it |
| `/tools/equipment`, `/tools/work-update` | Tools and gear, and how the work is going |
| `/tools/todays-work` | The worker's task for today |
| `/tools/cancel` | Takes back something the caller reported today |
| `/tools/confirm` | The yes or no to the question that is open: a danger, everything that was noted, or whether the caller speaks for someone else |
| `/tools/alert-answer` | Safe, or needs help, on an emergency call |

Each topic answers with a `status` and a `say` text in the caller's language. `done` means that it is noted, and `confirm` that `say` ends with a question that needs a yes or no. That is the language on their worker page, until `language_name` changes during the call. A caller who is not known gets the language the call starts in, and then the one they switch to. The agent speaks `say` as it is. The status `identified` means the caller is now known, and the agent goes on with what they already said. If the app fails, the status is `failed` and `say` asks the caller to say it again. If it fails again in the same call, `say` tells them that nothing is saved and to call later. For a danger, `say` always tells them to move away and tell the supervisor.

A worker is found by their phone number, with or without the plus sign. If an extra +91 or 0 stands in front of a foreign number, the worker is still found when exactly one fits. If two could fit, the caller has to say their ID.

`/tools/request` asks Sarvam's models, so it gives itself 8.5 seconds in all, and tries the backup model within that time. The same words sent again get the same answer. It saves nothing before the one yes at the end of the call.

`/tools/confirm` sends the next thing to answer as `next_draft_id` if the reply asks one more thing.

The first webhook also needs the bearer secret, and a signature no older than five minutes in `Sarvam-Timestamp` and `Sarvam-Signature`:

| Path | What it does |
| --- | --- |
| `/hooks/call-end` | The transcript and length of a finished call |
| `/hooks/alert-call` | Whether an emergency call was answered. Needs the random key of that call instead of the secret |

A call the app did not hear, or one from a time when it was failing, also puts the worker's words under To check.

## Is it running?

`GET /health` needs no sign in. It answers 200 with `{"records": "ok", "sarvam": "ok"}`, or 503 when nothing can be saved.

## Console parts that renew themselves

These need a signed in console, like the pages. Only `/feedback/<code>`, the page for visitors, does not.

| Path | What it does |
| --- | --- |
| `GET /search/results` | Results for the words typed so far, grouped by type |
| `GET /live` | Counts for the menu, any new danger, and whether something is down. Every page asks for it every 5 seconds |
| `POST /undo` | Takes back the last handled danger, false alarm, approval or refusal by the same person |

## What is stored

Everything is in one SQLite file.

| Table | What it holds |
| --- | --- |
| `site`, `worker` | Sites, and workers with their ID, phone, language, trade and wage |
| `attendance`, `payment` | One row for each worker and day with what it earned, and money paid |
| `daytimes` | When each worker came and left each day, and when they told it |
| `ride` | Everything told about the ride to and from the site |
| `report` | Everything reported or asked for, with its status and the worker's words |
| `review` | Reports waiting for someone to check who sent them |
| `visit` | What people from outside told on the line or on the feedback page, with their name or company and a mark from 1 to 5 if they gave one |
| `blocked` | Phone numbers the manager has blocked |
| `alert` | Danger reports, and how each one ended: alarm, taken back, could not be confirmed, or false alarm |
| `call`, `turn`, `callend` | Each call, what was noted, said and answered, and how it ended |
| `planline`, `dailyreport`, `morningsummary` | Plans, daily reports and summaries |
| `stockitem`, `stockupdate`, `challan` | Materials, every change, and deliveries read from photos |
| `gearissue`, `notice`, `noticeheard` | Gear given out, announcements with their translations, who they are for and who heard them |
| `ownvoice` | Announcements in someone's own voice, with who agreed and when. Only while the announcement plays |
| `emergency`, `emergencycall`, `emergencyattempt` | Alerts and the result of each call |
| `translation` | A worker's words in the reader's language, so each is translated once |
| `change` | Who changed what |
| `alive`, `outage` | When the app was last running, and the times it was off or failing |
| `supervisor` | Each supervisor's name, password hash, site limit, and whether the login is on |
| `loginsession`, `loginfailure` | Sign ins, as a hash, and wrong tries |

Money is kept in whole paise and stock in whole thousandths, so nothing is lost to rounding. Times are kept in UTC and shown by the site's clock, which is Indian time unless `SITE_TIMEZONE` says otherwise.

## Downloads

Attendance, wages, issues, gear and daily reports can be downloaded as CSV from their pages. The issues file has the worker's own words in a column of their own. A cell that begins like a formula is made safe before it is written.
