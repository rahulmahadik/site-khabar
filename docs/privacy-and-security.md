# Privacy and security

Workers trust the agent with their pay, their leave and what goes wrong on site. This page says what is kept, who sees it and what leaves the machine.

## What is kept

- The words of each call as text, including things the worker did not confirm. **The audio is not kept.**
- Names, phone numbers, employee IDs, wages, attendance, payments, requests and reports.
- It all sits in one SQLite file on the machine that runs the app. The file is not encrypted, so protect the machine and its backups.
- Nothing is deleted by itself unless the manager chooses a time under **Settings**, from 3 months to 2 years. Then old calls with their words, checked reports, closed issues, closed visitor entries and enquiries, daily reports, summaries, plans, rides, announcements and emergency alerts are deleted for good. Attendance, wages, payments, stock, the change log and every report, visitor entry or enquiry that is still open stay. Backups keep what they had. The daily copies, if they are on, go after seven days. When a worker has left, the manager can remove their name, phone and words from their profile. Days, wages and payments stay without a name. A daily report or summary that mentions them has to be dealt with by hand.

**People from outside**, such as a driver, a supplier, a neighbour or a client: their name or company, their phone number if they called, what it was about, their words, and a mark if they gave one. If the manager has chosen a time under **Settings**, closed entries older than that are deleted. Without a time they stay. The manager can delete one at any moment, and the words of that call go with it. A danger they told of stays as a safety record. An issue made from it stays until it is removed as an issue.

**Suppliers**, in the demo only: a sample name and number, and what was said in the demo calls.

## What is sent to Sarvam

- Phone calls. The Sarvam Voice Agent hears and speaks the whole call, and gets the caller's number. It keeps its own call log in your Sarvam account, so check there what is kept and for how long.
- Recordings of the browser line, the daily report and announcements, to turn them into text.
- That text, to sort it, fill in records and join repeat reports.
- Replies to be spoken. A reply can hold the worker's name, and their wages if they asked.
- Plans, announcements, alerts and summaries, to be translated or spoken.
- For an announcement in someone's own voice: one short recording of the consent sentence, to check the words and to copy the voice. The app does not store it and saves no voice at Sarvam. The finished announcement is deleted when it stops or when someone deletes it.
- What workers said, to be translated for whoever reads the console.
- What buyers say about a flat, to fill in the enquiry. Their phone number is not sent from the browser line.
- Photos of delivery notes.
- A photo of a buyer's PAN, Aadhaar or address proof, after the buyer agreed. The picture goes to Sarvam to be read. We delete our copy after reading. We cannot delete it at Sarvam. Of an Aadhaar number we keep only the last four digits.
- What the manager asks under **Ask Site Khabar**, when it is switched on, and what the agent looks up to answer: counts of the day, open requests, open dangers in English, stock, supplier offers, counts of flat enquiries with the times of visits, and parts of these public guides. No names of buyers, no phone numbers, employee IDs, wages or sums of advances. Names on the worker list, names of buyers and long numbers are taken out of the question and of what people said. A name spelled in another way can stay in. A spoken question goes to Sarvam as a recording first, to be turned into text, so a name said aloud is heard there.
- After each answer the app deletes that talk at Sarvam. If the deletion fails twice, the talk stays in your Sarvam account until you delete it there. The app itself keeps neither the question nor the answer.
- The same facts go to your own Cowork chat, when `COWORK_KEY` is set. What is kept there is up to your Cowork workspace.
- For a call back, when it is switched on: the worker's phone number, name and the name of the site, then the manager's answer once it is clear that the worker is on the line. The agent also hears the ID and the PIN, if it asks for them. For a call of the [work round](work-round.md): the same, with the task instead of the answer.
- The manager's reason or question, to be translated for the worker.
- For emergency calls, when they are switched on: the phone numbers of approved workers who agreed to be called, the message, and what they answer.

## Who can do what

| | Guest | Supervisor | Manager |
| --- | --- | --- | --- |
| Look at attendance, plan, issues, leave, material, stock, gear and reports | Yes | Yes | Yes |
| Look at wages, payments, advances, calls, changes and the morning summary | No | Yes | Yes |
| Talk to the agent in the browser | No | Yes | Yes |
| Ask Site Khabar | No | Yes, without supplier offers | Yes |
| Attendance, plan, issues, stock, gear, announcements, daily report | No | Yes | Yes |
| Look at what visitors told, close it or make it an issue | No | Yes | Yes |
| Delete what a visitor told | No | No | Yes |
| Approve reports under To check | No | Yes | Yes |
| Send an emergency alert | No | Yes | Yes |
| Approve money, leave and material, ask the worker about it, have them called | No | No | Yes |
| Workers, wages, payments, settings, sites and supervisor logins | No | No | Yes |

A supervisor who is limited to one site sees and changes only that site, also when they talk to the agent.

A guest sees no wages, payments or advances. Call words, changes and the morning summary can mention money in passing, so guests do not see those either. A guest still sees names, attendance and issues, and money someone mentions in another kind of report is not filtered out.

## Who is calling

- Only an approved worker makes records and alarms at once. A name or an ID is a claim.
- **A caller's number can be faked.** Knowing the number is a help and not proof, so look at the change log and talk to people when something seems wrong.
- A danger is always taken, from anyone. From a worker's own phone, or from someone who gave a worker's ID, the agent asks if it should alert the manager, and the yes starts the alarm. The second kind is marked "from another phone, please confirm". From anyone else a person has to confirm it before the alarm starts. Calls to all workers only ever start when the manager or a supervisor presses and confirms.
- People from outside need no ID. About the site they hear only what the manager has written under **Settings**, **What visitors may hear**, and nothing about workers, money, plans or dangers, and what they tell changes no other record by itself.
- Numbers from any country are kept in one form, with + and the country code. If a number could belong to two workers, the agent asks for an ID.
- A site can turn on 4 digit worker PINs. They are off by default. The right PIN on another phone is enough for reports about work, tools and material. Attendance, wages and advances still wait for a check, and money is still not told.
- Three wrong tries lock a PIN for 30 minutes, counted over all calls. The PIN is compared by code and kept as a salted hash. Four digits are easy to guess for someone who has the database file, so do not reuse a bank PIN.
- The PIN is removed from the words of a call before they are stored here. Sarvam still hears it, and a phone agent's own transcript can hold it.
- If fetching missed calls is switched on, the app asks Sarvam for the calls from the times it was off, with their numbers and words. It is off by default. A PIN is taken out of these too, if the worker's ID was also said.
- What a blocked caller says is not kept, and neither is the transcript. Only the time and the number of the call are kept, and a danger with its words.
- Anything else that is said from another phone waits for a check and does not count until it is approved.
- Wages, plans and answers are told only on the worker's own phone. When the agent calls a worker, it depends on what the call is about.
  - **Their work, material or tools**, on a number that belongs to this worker only: the agent asks if it speaks with them, and a clear yes is enough. So somebody else who has this phone in the hand and says yes would hear the task, or the answer about the material.
  - **An advance, leave, pay or a complaint**, or a number that two workers share: whoever picks up has to say the employee ID, and the PIN if the site uses PINs, before they hear a word about it. If several workers share a phone, any of them can say another's ID and hear it.

## How the app protects itself

- Passwords in `.env` need 12 characters and the guest PIN 6. A supervisor's password is made by the app, shown once and kept only as a salted scrypt hash.
- Ten wrong tries for one name lock that name for ten minutes. Signing in without a name is counted separately.
- Turning off a supervisor's login, or giving a new password, ends that person's sessions at once. A new `CONSOLE_PASSWORD` or `GUEST_PIN` in `.env` does not end sign-ins that are open. They end after 12 hours at the latest.
- A sign in lasts 12 hours. Only a hash of it is stored. The cookie cannot be read by scripts.
- Every page needs a sign in. Four things are open. `/health` says nothing about the site. `/api/about` tells the phone app only that this is Site Khabar and whether it can hear. The feedback page for visitors shows the name of the site, and opens only with the code on the poster, which does not exist until the manager makes one. It takes 5 messages an hour from one internet address and 100 a day in all, and shows nothing that others wrote. The internet address is not saved. The page of buyers' reviews opens with the same code. It shows only what the buyer agreed to and the manager approved, with the buyer's first name. The agent endpoints need a bearer secret and stay closed without one. Webhooks also need a fresh signature.
- Pages run only the app's own scripts, and cannot be shown inside another site.
- Phone numbers are masked in lists and reports. The number of your own phone line is shown on the poster. Logs hold no speech, names or numbers.
- Secrets are read from `.env`, which is not in the repository. The Settings page shows only whether each is set.
- Every change made in the console is listed under Changes, with the name or role of the person who made it.

## Before using it on a real site

- Tell workers what is recorded and why, and get their agreement.
- Serve it over HTTPS.
- Decide how long to keep records, set it under **Settings**, and who holds the backups.

## Found a problem?

Please report it privately through [GitHub security advisories](https://github.com/rahulmahadik/site-khabar/security/advisories/new), not in a public issue.
