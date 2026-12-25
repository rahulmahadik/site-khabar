# What it does

Everything that works today. [Known limits](limits.md) says what is not tried yet.

## For the worker

All of this works in the browser. By phone, attendance with overtime and danger have been tried with real calls. Times, the ride, wages, advance, leave, material, tools, work updates, today's task, cancelling and visitors are connected, not tried with a real call yet. PINs are built, not connected.

- **Speak** about attendance, times, the ride to the site, wages, an advance, leave, material, safety, tools or how the work is going, in ten Indian languages: Hindi, Bengali, Marathi, Odia, Gujarati, Tamil, Telugu, Kannada, Punjabi and Malayalam, and in English. Native speakers have not checked the spoken lines yet.
- **Say two things at once.** "Half a day today, and the ladder is broken" becomes two reports, the danger first.
- **Change your mind.** "No, half day" is read back again, and a report from today can be changed or cancelled by voice. What is already approved or paid goes to a person first.
- **Nothing half done is lost.** If the call drops, the line offers the report again on the next call.
- **Danger goes first.** It is on the console before the yes. The worker is told to move away and tell the supervisor in person.
- **A warm hello** by the site's clock, in the worker's own language: good morning, good afternoon or good evening.
- **News on the next call:** the manager's answers, problems that were closed, and announcements.
- **Today's task** in their own language, and a way to say it is finished.

## For the site

- **Today** puts danger, reports to check, counts and open work on one page.
- **To check** holds what came from another phone or a new caller, and what was told a day late. It counts only after a person approves it. A danger from someone unknown waits at the top until a person confirms it.
- **Visitors**, such as a driver, a supplier, a neighbour or a client, need no ID. They tell the line what they came for, or scan a poster and write it on a short page.
- **Attendance, wages and payslips**, worked out by code from what was confirmed, with CSV downloads.
- **Transport and times:** who is still waiting for the vehicle, who missed it, and who came late or left early. It never changes pay.
- **Announcements** spoken once by the manager or supervisor, checked in every language, then heard by each worker on their next call. The page shows who has heard them. Managers and supervisors can have one spoken in their own voice, if they record their consent. It is off until then and can be deleted.
- **Requests, issues, stock, safety gear and plans.** Repeat reports of one problem become one issue. A photo of a delivery challan fills the stock list.
- **Daily report** from half a minute of the supervisor's speech, and a **morning summary** where code counts every number.
- **Weekly and incident reports** to print.
- **Emergency alert**, written once, checked in every language, then called out to approved workers, those on site first. A test list can limit who is ever called. No real emergency call has been made yet.
- **Workers who leave** are no longer counted or called, and their personal details can be removed.
- **A login for each supervisor**, added, limited to a site or turned off by the manager. Every change shows who made it.
- **Search as you type** from any page with `/` or Ctrl+K, and a menu that folds away and counts what waits.
- **New dangers show on every page** within seconds, and handling, approving or refusing can be undone for a short time.
- **Phones from any country.** A worker's number can be Indian or foreign, and the line still knows them.
- **A clear message when something is down.** The console says what still works, or that a backup model is in use, and takes the message away by itself.
- **Several sites**, and the whole console in Hindi or English. A worker's words show in the reader's language first, with the original below.

![A red alert with a new danger report over the attendance page](images/danger-alert.webp)

*A new danger, on whichever page is open. From the demo, with made-up people.*

## How it was tested

- **With real phone calls**, in Hindi and Marathi. I registered myself as a worker and called from my own phone. It knew me and greeted me in Marathi. It took a full day with 2 hours of overtime, and a loose railing on the third floor. It read both back and saved both after my yes, and the danger showed on the Today page with its English translation.
- **More than 1,800 automated tests** use faked Sarvam calls.
- **The browser line in ten Indian languages** against the real Sarvam service, with computer-made speech. [How well it works](how-well-it-works.md) has the counts.
- **The browser pages** at phone and tablet screen sizes, in a browser on a computer. Not on real phones yet.

## What comes next

- [ ] Trying every kind of report with a real call
- [ ] Connecting PINs to the phone line
- [ ] Letting workers on a real site try it
- [ ] A first real emergency call to test phones
