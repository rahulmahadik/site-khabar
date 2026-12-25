# Known limits

## Not tried yet

- **Workers on a real site.** Everything so far is my own testing.
- **Most actions by phone.** I have tried real calls in Hindi and Marathi: knowing the caller, attendance with overtime, a danger report, and the yes. The line can also take a message from an unknown caller. Times, the ride, wages, advances, leave, material, tools, work updates, today's task, cancelling and PINs are built and tested in the app, but not connected to my phone line yet.
- **The end of a phone call.** The webhook that closes a call and adds its transcript is tested with faked requests only. Without it, phone calls stay open in the call log.
- **Other languages by phone.** Only Hindi and Marathi have been tried on a real call.
- **Calling out.** Emergency calls and ringing the manager are tested with faked calls only.
- **Real speech in Kannada, Tamil, Telugu and Gujarati.** In the browser I tried these with computer-made speech only, and only as far as turning it into text. Hindi, Bengali, Odia and Marathi went through the whole flow, also with computer-made speech.
- **The newest topics with a real voice.** I tried times, the ride to the site, cancelling and a PIN with the real models, in Hindi and with computer-made speech. Other languages, and changing a report, are tested with faked answers only.
- **A native reader.** The spoken lines and the Hindi console have not been checked by native speakers of each language.
- **Safari.** I test in Chrome.

## How it works today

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
- If the app itself is down, nothing can be recorded, not even a danger. The browser still plays its ready-made line. The phone agent only tells the worker to say it again and to tell the supervisor.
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
- An announcement counts as heard when it plays at the start of a call. The line cannot tell if the worker was listening.
- What workers said is translated for the reader by a model, so the original always stays below it. Until the translation arrives, or if Sarvam cannot be reached, only the original shows. Material names, plans and announcements stay as staff wrote them.
- Undo shows for 20 seconds and only to the person who did it. It is lost if the app restarts, and refused if someone changed the record since.
- The danger alert needs a console page open. It makes no sound and sends no message.
- "Yes, that is right" to "Shall I cancel it?" can mean two things, so the line asks once more. A plain yes is enough.
- The morning summary is written in English and can be heard in Hindi.
- Wages are days and overtime at a fixed rate. There is no tax, provident fund or other deduction, so a payslip here is a record and not a legal document.
- Records stay until someone removes them. One worker's details can be removed after they leave, but not old records in bulk.
- It is one app with one SQLite file. That suits a few sites, not a large company.

## When many people call at once

- The Sarvam docs give the limit for the whole account, not for one phone number. On pay as you go it is 4 calls at once and 20 new calls a minute, and on the Pro plan 10 and 50. Larger plans allow more. Every call counts, incoming and outgoing. See [Sarvam's plans](https://docs.sarvam.ai/voice-agents/pricing) and [call limits](https://docs.sarvam.ai/voice-agents/deploy/campaigns/dialing-rate), read on 25 December 2026.
- A call over the limit is rejected. The docs do not say what the caller hears, and I have not tried it. The phone company can have a lower limit of its own.
- The app cannot see a rejected call, so it cannot list or answer it. It does not call people back.
- What helps: short calls, telling everything in one call, and a supervisor's phone with the browser line open. The browser line does not use up phone calls.

## Safety

This is a record, not an emergency service. A danger report shows on the console, and someone has to be looking. In an emergency call 112.
