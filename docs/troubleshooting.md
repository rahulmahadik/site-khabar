# Troubleshooting

| What you see | What to do |
| --- | --- |
| "Set CONSOLE_PASSWORD in .env" when signing in | The password is missing or shorter than 12 characters. Change it in `.env` and restart |
| "Too many wrong tries" | Wait ten minutes |
| A supervisor cannot sign in | They need their name and password. If the login is off or the password is lost, the manager opens **Settings**, then **Manage logins** |
| "Set SARVAM_API_KEY in .env" under **Talk to the agent** | Add your key to `.env` and restart |
| "Allow the microphone to speak" | Allow it in the browser. It works only on `localhost` or over HTTPS |
| "That did not go through. Send it again" | The browser has already tried twice. Choose **Send again**. The same recording is never saved twice |
| "I could not hear anything. Tap the button and speak again." | The recording was silent, so the browser did not send it. Come closer, or check which microphone the browser uses |
| No sound, but the reply is on the screen | Speech could not be made just then. The records are still saved after the yes |
| The call ends after a silence | The agent asks once, then tells what it noted, and then ends the call. What had no yes waits under **To check** |
| The agent did not save after the last question | Say a clear yes, or say what is wrong. A hum does not count. After two unclear answers a person looks at it under **To check** |
| "Could not be confirmed, please check now" | A worker told of a danger and gave no clear answer. Ring them or look at the place, then choose **Confirm danger** or **False alarm** |
| The agent asks for an employee ID | The phone is not registered, or several workers share it. The ID is on the worker's profile |
| The agent says the PIN is off for a while | It was wrong three times. Wait 30 minutes, or let the manager set a new one on the worker's page |
| "The country code is missing" when adding a worker | Type +, then the country code, then the number |
| The agent does not know a registered worker | Check the number on their page, with its country code. If two workers fit, the agent has to ask |
| The agent greets in the wrong language | Check the language on the worker's page. In Sarvam, `first_language` has to be saved into **First language**, and the greeting translations generated again |
| The phone agent says the site system is not answering | The app cannot be reached. Open `<YOUR_ADDRESS>/health`. If nothing answers, start the app or its HTTPS address again, then check the address in the tools |
| `/health` answers 503 | Nothing can be saved. Another program holds the database, or the disk is nearly full |
| "Something from a phone call could not be saved just now" on every page | Look at `/health` and the app's log. Fill in attendance by hand until it goes away. It leaves after the next phone report that works, or after ten minutes |
| "Sarvam is not answering just now" on every page | Attendance and danger by phone still work. Check the key, your credits and your internet. It goes away by itself |
| "A backup model is filling in the records just now" on every page | Nothing to do. Sarvam 105B is not answering, and the app tries it again by itself every half minute |
| The greeting says the wrong time of day | Set `SITE_TIMEZONE` in `.env`, such as `Asia/Kolkata`, and restart |
| The greeting never says good morning on the phone | The agent used its own default greeting. `find_caller` failed or did not save `greeting` |
| "The app was not answering during this call" under To check | The words came from the call's transcript. Ask the worker, then fill it in |
| A phone call has no transcript, and is closed only after five minutes | The [webhook](phone-agent.md#7-webhook) is not connected |
| A report does not show in attendance or requests | Look under **To check**. It came from another phone, or from a worker the manager has not approved yet |
| A plan says "Not translated yet" | Save the plan again |
| A delivery note could not be read | Take a sharper photo in good light, or add the material by hand |
| "Not connected" on Today | The app stopped or the network dropped. It tries again by itself |
| `/tools` answers 503 | `AGENT_SECRET` is not set in `.env` |
| `/tools` answers 401 | The secret in Sarvam is not the `AGENT_SECRET` in `.env` |
| `/hooks` answers 401 | Check the bearer secret and the signing secret, and that the machine's clock is right |
| Another program uses the port | Add `--port 8001`, or for the demo `uv run python -m app.demo 8011`. With Docker, change the number under `ports` in `compose.yaml` |
| A line in `app/words/languages` was changed and is no longer heard when speech fails | Run `uv run python -m app.spoken_clips`. It records only what changed, with your Sarvam key |
| Late or early is not shown | Fill in when work starts and ends under **Settings** |
| Styles look broken after a change | Run `npm run css` |

## When something is down

Nothing is called saved unless it is saved, and the same report sent again is not saved twice.

| What is down | What the worker hears | What the console shows |
| --- | --- | --- |
| The app, before the call starts | The agent's own plain hello, which asks for the employee ID. After that, the site system is not answering, nothing is saved, call again in a little while. For a danger, move away and tell the supervisor now | Nothing while the app is off. The call can come in later, see below |
| The app, in the middle of a call | The same line. What was saved before stays saved | The same |
| Sarvam's models, while the phone line works | No difference for attendance and danger, because the app asks no model for them. For anything else, to say it again, then to call later. With [one tool for each kind of report](phone-agent.md#with-one-tool-for-each-kind-of-report) those work too | The worker's own words, translated later. A calm message on every page after a few failures in a row |
| Only Sarvam 105B, which fills in the records | No difference, except that the first few answers can be slower. An open model, Gemma 4 on Sarvam's Token Factory, gets the same request and the same checks | A calm message that the backup is in use, after a few failures in a row |
| Sarvam's models, on the browser line | A ready-made line to say it again, or the reply as text only. A danger word that was heard still goes on the console | The same message |
| The Sarvam Voice Agent or the phone network | I do not know. The docs do not say, and the app cannot see it | Nothing. The browser line and filling in by hand still work |
| The database is locked, or the disk is full | A line within a few seconds to say it again, then to call later | A message on every page, if the pages still open |

- **Calls while the app was off.** Sarvam's docs do not say that a finished call is sent again by itself. It can be sent again by hand in Sarvam, or the app can fetch it from the call log if you [switch that on](setup.md#calls-while-the-app-was-off). Its words then wait under **To check** and never count by themselves. Without either, those words stay only in Sarvam's call log.
- **The phone agent must have the lines** from the [phone agent guide](phone-agent.md#5-instructions). The app cannot speak when it is off.
- If the tool that runs before the greeting fails, the default greeting of the agent should play.
