# Known limits

## Not tried yet

- **Real workers and a real site.** Everything so far is my own testing.
- **A phone number.** The endpoints are built and tested with faked requests. No real phone call has reached them.
- **Calling out.** Emergency calls and ringing the manager are tested with faked calls only.
- **Real speech in Kannada, Tamil, Telugu and Gujarati.** I tried these with computer-made speech only, and only as far as turning it into text. Hindi, Bengali, Odia and Marathi went through the whole flow, also with computer-made speech.
- **A native reader.** The spoken lines and the Hindi console have not been checked by native speakers of each language.
- **Safari.** I test in Chrome.

## How it works today

- The browser line needs internet and a microphone. There is no offline mode.
- One recording is up to 28 seconds.
- Asking again the same day for an advance, leave, or the same material or tool changes the first request. It does not add a second one.
- By voice, a worker can change or cancel only what they told themselves that day, from their own phone. What is still waiting in To check, and older reports, are for a supervisor. To change a problem or a work update, cancel it and say it again.
- Approving a change to an advance that is already paid does not change the payment.
- A report left half done is offered again only to the same worker on the same phone. What an unknown caller left half done stays in the call log.
- When Sarvam cannot sort a sentence, danger is found by a short list of words in each language. That list will miss some and raise some false alarms.
- If the app itself is down, nothing can be recorded, not even a danger. The phone agent then only tells the worker to say it again and to tell the supervisor.
- The line records attendance for today and yesterday. Yesterday waits for a supervisor's check. Older days are corrected in the console.
- A worker belongs to one site at a time. When they move, their past days show on the new site and no longer on the old one.
- Supervisors can have their own login. The manager and the guest each have one shared password, and supervisors cannot change their own password.
- The shared `SUPERVISOR_PASSWORD` still works if it is set. What is done with it shows as "Supervisor", and turning off one person's login does not change it.
- Records made before a person had their own login show the role and not the name.
- An announcement counts as heard when it plays at the start of a call. The line cannot tell if the worker was listening.
- In the Hindi console, what people said or wrote stays in the language it was saved in. The morning summary is written in English and can be heard in Hindi.
- Wages are days and overtime at a fixed rate. There is no tax, provident fund or other deduction, so a payslip here is a record and not a legal document.
- Records stay until someone removes them. One worker's details can be removed after they leave, but not old records in bulk.
- It is one app with one SQLite file. That suits a few sites, not a large company.

## Safety

This is a record, not an emergency service. A danger report shows on the console, and someone has to be looking. In an emergency call 112.
