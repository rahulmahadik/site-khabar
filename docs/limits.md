# Known limits

## Not tried yet

- **Workers on a real site.** Everything so far is my own testing.
- **Most actions by phone.** I have tried real calls in Hindi and Marathi: knowing the caller, attendance with overtime, a danger report, and the yes. The line can also take a message from an unknown caller. Times, the ride, wages, advances, leave, material, tools, work updates, today's task, cancelling and PINs are built and tested in the app, but not connected to my phone line yet.
- **The end of a phone call.** The webhook that closes a call and adds its transcript is tested with faked requests only. Without it, phone calls stay open in the call log.
- **Other languages by phone.** Only Hindi and Marathi have been tried on a real call.
- **Calling out.** Emergency calls and ringing the manager are tested with faked calls only.
- **Real speech in Kannada, Tamil, Telugu and Gujarati.** In the browser I tried these with computer-made speech only, and only as far as turning it into text. Punjabi and Malayalam are newer, and so far I have tried them with typed sentences only. Hindi, Bengali, Odia and Marathi went through the whole flow, also with computer-made speech.
- **The newest topics with a real voice.** I tried times, the ride to the site, cancelling and a PIN with the real models, in Hindi and with computer-made speech. Other languages, and changing a report, are tested with faked answers only.
- **A native reader.** The spoken lines and the Hindi console have not been checked by native speakers of each language.
- **The new greetings and the lines for a system that is down, on a real call.** They are tested with the app only.
- **Fetching missed calls from Sarvam.** It is built from the docs, tested with faked answers, and switched off.
- **Copying a real person's voice.** I tried the own voice only with a computer-made voice.
- **Safari.** I test in Chrome.

## How it works today

- In the browser, one sentence can hold several reports, and Sarvam 105B splits them. Two small things of the same kind are sometimes kept as one report. Words that fit no report are asked about again.
- On the phone, the agent chooses what to record and speaks the app's words. It can mishear or word something differently. What it recorded is read back before it is saved.
- An extra +91 in front of a foreign number can look like a real Indian number. If both belong to workers, the line asks for an ID. If only the foreign one does, that worker is assumed.
- Someone who registers by calling from abroad can be saved with an extra +91 in front. Check the number on their page.
- The browser line needs internet and a microphone. There is no offline mode.
- One recording is up to 28 seconds.
- Asking again the same day for an advance, leave, or the same material or tool changes the first request. It does not add a second one.
- By voice, a worker can change or cancel only what they told themselves that day, from their own phone. What is still waiting in To check, and older reports, are for a supervisor. To change a problem or a work update, cancel it and say it again.
- Approving a change to an advance that is already paid does not change the payment.
- A report left half done is offered again only to the same worker on the same phone. What an unknown caller left half done stays in the call log.
- When Sarvam cannot sort a sentence, danger is found by a short list of words in each language. That list will miss some and raise some false alarms.
- If the network fails before a browser call has started, the message is only on the screen, because the line does not know the language yet.
- The greeting follows the site's clock, never the country of the phone. All sites in one app share one clock. Late at night there is only a hello.
- The line records attendance for today and yesterday. Yesterday waits for a supervisor's check. Older days are corrected in the console.
- A site has one set of work hours, not one for each trade. Changing them also changes what is shown as late on past days.
- Without work hours in Settings, a night shift is not recognised, and what is told after midnight counts for the new day.
- Hours on site are the time between coming and leaving. Breaks are not taken off.
- A late or missed ride shows on Today. Nobody is called or sent a message about it.
- An employee ID or a PIN can be misheard. The line reads the name back before it goes on, and a wrong PIN can be tried three times.
- A worker belongs to one site at a time. When they move, their past days show on the new site and no longer on the old one.
- Supervisors can have their own login. The manager and the guest each have one shared password, and supervisors cannot change their own password.
- The shared `SUPERVISOR_PASSWORD` still works if it is set. What is done with it shows as "Supervisor", and turning off one person's login does not change it.
- Records made before a person had their own login show the role and not the name.
- An announcement in your own voice plays on the browser line. The phone agent speaks for itself, so by phone workers hear the usual voice.
- The consent for an own voice is a check of the words and of a code that changes. It cannot prove whose voice it is, so it is only for people with their own login, and the change log keeps who agreed.
- An announcement counts as heard when it plays at the start of a call. The line cannot tell if the worker was listening.
- What workers said is translated for the reader by a model, so the original always stays below it. Until the translation arrives, or if Sarvam cannot be reached, only the original shows. Material names, plans and announcements stay as staff wrote them.
- Undo shows for 20 seconds and only to the person who did it. It is lost if the app restarts, and refused if someone changed the record since.
- The danger alert needs a console page open. It makes no sound and sends no message.
- "Yes, that is right" to "Shall I cancel it?" can mean two things, so the line asks once more. A plain yes is enough.
- The morning summary is written in English and can be heard in Hindi.
- Wages are days and overtime at a fixed rate. There is no tax, provident fund or other deduction, so a payslip here is a record and not a legal document.
- Records stay until someone removes them. One worker's details can be removed after they leave, but not old records in bulk.
- It is one app with one SQLite file. That suits a few sites, not a large company.

## When something is down

Nothing is called saved unless it is saved, and the same report sent again is not saved twice.

| What is down | What the worker hears | What the console shows |
| --- | --- | --- |
| The app, before the call starts | The agent's own plain hello, which asks for the employee ID. After that, the site system is not answering, nothing is saved, call again in a little while. For a danger, move away and tell the supervisor now | Nothing while the app is off. The call can come in later, see below |
| The app, in the middle of a call | The same line. What was saved before stays saved | The same |
| Sarvam's models, while the phone line works | No difference for attendance, danger or any other report by phone. The app asks no model for them | The worker's own words, translated later. A calm message on every page after a few failures in a row |
| Only Sarvam 105B, which fills in the records | No difference, except that the first few answers can be slower. An open model, Gemma 4 on Sarvam's Token Factory, gets the same request and the same checks | A calm message that the backup is in use, after a few failures in a row |
| Sarvam's models, on the browser line | A ready-made line to say it again, or the reply as text only. A danger word that was heard still goes on the console | The same message |
| The Sarvam Voice Agent or the phone network | I do not know. The docs do not say, and the app cannot see it | Nothing. The browser line and filling in by hand still work |
| The database is locked, or the disk is full | A line within a few seconds to say it again, then to call later | A message on every page, if the pages still open |

- **Calls while the app was off.** Sarvam's docs do not say that a finished call is sent again by itself. It can be sent again by hand in Sarvam, or the app can fetch it from the call log if you [switch that on](setup.md#calls-while-the-app-was-off). Its words then wait under **To check** and never count by themselves. Without either, those words stay only in Sarvam's call log.
- **The phone agent must have the lines** from the [phone agent guide](phone-agent.md#5-instructions). The app cannot speak when it is off.
- The ready-made line in the browser says to tell the supervisor about a danger, but not to move away.
- If the app stops at the moment it was about to ring the manager about a danger, that one call is not made later. The danger is on the console.
- The docs do not say what a caller hears if the tool that runs before the greeting fails. The default greeting should play, but I have not tried it.

## When many people call at once

- The Sarvam docs give the limit for the whole account, not for one phone number. On pay as you go it is 4 calls at once and 20 new calls a minute, and on the Pro plan 10 and 50. Larger plans allow more. Every call counts, incoming and outgoing. See [Sarvam's plans](https://docs.sarvam.ai/voice-agents/pricing) and [call limits](https://docs.sarvam.ai/voice-agents/deploy/campaigns/dialing-rate), read on 25 December 2026.
- A call over the limit is rejected. The docs do not say what the caller hears, and I have not tried it. The phone company can have a lower limit of its own.
- The app cannot see a rejected call, so it cannot list or answer it. It does not call people back.
- What helps: short calls, telling everything in one call, and a supervisor's phone with the browser line open. The browser line does not use up phone calls.

## Safety

This is a record, not an emergency service. A danger report shows on the console, and someone has to be looking. In an emergency call 112.
