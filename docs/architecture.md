# Architecture

Site Khabar is a voice AI agent: one Python app, one SQLite file, and Sarvam for speech and language. The pages are plain HTML from the server, with HTMX for the parts that change.

```mermaid
flowchart TB
    subgraph Speak
        W([Worker]) -->|phone call| A[Sarvam Voice Agent]
        W -->|browser| V[Browser line<br>/voice]
        S([Supervisor]) --> R[Daily report<br>/reports]
    end
    subgraph App
        V --> C[Conversation<br>one turn at a time]
        A <-->|what was said, what to say| T[Agent endpoints<br>/tools and /hooks]
        T --> C
        C --> L[Rules<br>identity, wages, dates]
        L -->|own phone, and a clear yes for<br>days, money, leave, material| D[(SQLite)]
        L -->|someone else's phone| Q[To check]
        Q -->|approved| D
        C -->|danger, being checked until its own yes| D
        R -->|checked, then saved| D
        D --> P[Console pages<br>one site at a time]
    end
    C <--> X[Sarvam APIs]
    R <--> X
    P --> M([Manager, supervisor, guest])
```

## One request, step by step

Ramesh needs an advance. This is one example, from the first call to a finished task.

| Step | What happens | Done by |
| --- | --- | --- |
| 1. Listen | They say in Hindi that they need an advance | **Saaras** turns speech into text |
| 2. Who is calling | Their own phone names them. From an unknown phone, it asks for an employee ID | Code checks the phone. **Sarvam 105B** picks out a spoken ID or name |
| 3. What they want | An advance, and not a danger | **Prism** scores every topic, and danger, in one go |
| 4. Details | They gave no amount, so it asks how much. They say two thousand | **Sarvam 105B** fills in the request. Code sees what is missing |
| 5. Note and go on | "Noted: an advance of 2000 rupees. Anything else?" They say that this was all, hear it once more and are asked if everything is right | **Bulbul** speaks every reply |
| 6. Act | They say yes. The request is saved and waits for the manager, who approves it | Code knows a plain yes, **Prism** judges any other answer. Code saves it |
| 7. Follow up | Their next call begins with the answer. The manager pays them and marks it as paid, and it comes off what they are owed | Code keeps the answer. **Bulbul** says it |

Plain code does the arithmetic and never saves the same report twice.

## One turn in the browser

1. The browser sends a recording with an id. The same id sent twice gives the same answer and saves nothing twice.
2. Saaras turns it into text.
3. Prism scores every topic, danger, and yes or no in one request.
4. A danger comes first. The console shows that it is being checked, and the agent asks at once if it should alert the manager. A clear yes starts the alarm.
5. For each topic, Sarvam 105B fills in a fixed form, such as a day, an amount or a place.
6. Code checks the form, works out dates and money, and asks if something is missing.
7. It is noted, and the agent says only what it noted. Later words can change or take out any of it: the model reads only the new words, and code puts them in the place of the old ones. At the end one clear yes saves days, money, leave and material. When only words for the manager were noted, they are passed on without a question, unless the caller takes them back.

## One turn on the phone

```mermaid
sequenceDiagram
    participant W as Worker
    participant A as Sarvam Voice Agent
    participant K as Site Khabar
    W->>A: Calls Site Khabar
    A->>K: Who has this number?
    K-->>A: The name, and a greeting in their language
    A->>W: Greets them by name
    W->>A: Full day today, two hours overtime
    A->>K: Attendance
    K-->>A: Noted, and the words to say
    A->>W: Says what was noted, and asks if there is more
    W->>A: That is all
    A->>K: Finished
    K-->>A: Everything in one sentence, and one question
    A->>W: Is everything right?
    W->>A: Yes
    A->>K: Confirmed
    K-->>A: Saved, now on the console
```

1. When the call starts, the agent sends the caller's number. The app finds the worker and answers with their language and a greeting that follows the site's clock.
2. The agent listens, picks a tool, such as attendance, and fills in its fields.
3. The app checks the fields with the same rules as the browser line. It answers with a status and the exact words to say.
4. The agent speaks them. When the caller is done, one question covers everything. After a clear yes the agent calls `confirm`, and only then are days, money, leave and material saved. A danger has its own question, asked at once.

If the app does not answer during a call, the worker is told that nothing is saved and to call again in a little while. For a danger, they are told to move away and tell the supervisor now. [What happens when something is down](troubleshooting.md#when-something-is-down).

If the app does not know the number, it asks for an employee ID before anything else except a danger. [Connect a phone agent](phone-agent.md) has the full setup.

## Rules worth knowing

- **Models listen and word things. Code decides and counts.** No model adds up wages or picks who a caller is.
- **Yes has to be clear.** A plain yes or no is known by code, in every language. For other answers in the browser, the score for yes must be at least 0.9, or 0.8 for the question about a danger, and a lower one asks again. On the phone, the agent is told to pass on only a clear yes.
- **A phone is proof, a name is not.** `app/identity.py` holds that rule, and `app/review.py` holds what waits.
- **Times never touch pay.** Late, early and hours on site are worked out each time they are shown. Only the days and overtime a person confirmed or approved count for wages.
- **Each day keeps its wage.** What a day earned is saved with the day, and a raise does not change it. A day that is corrected later is worked out again at the wage of today.
- **A model never holds up a report.** Nothing stays half written while a model is thinking, and what a caller confirmed is written before the next question.
- **An alarm needs a yes or a person.** Without a clear answer a danger is neither dropped nor an alarm: it goes to the top of the console to be checked now.
- **A call without its last yes** leaves what was noted under To check.
- **Sites are kept apart in one place.** `app/sites.py` adds the site to every query a console page makes.

## What it is built with

| Part | What | Why |
| --- | --- | --- |
| Server | Python, FastAPI | One small program does everything |
| Records | SQLite, SQLModel | One file, easy to copy and keep safe |
| Console | HTMX, Jinja, Tailwind | Fast pages in English and Hindi, on a phone too |
| Tests | pytest, Playwright | Every spoken path, and the pages in a real browser |

## Where things are

- `app` is the product, with the spoken lines and site words in `app/words`
- `tests` has the automated tests, which reach at least 97 percent of the lines, and `evals` the check of the models with its answers
- `docs` has the guides, and `styles` the source of the look

| File | What it holds |
| --- | --- |
| `app/conversation.py` | One turn of a call, from the words to the reply |
| `app/greeting.py`, `app/who_is_talking.py` | The hello with the news, and who the caller is |
| `app/sorting.py`, `app/parts.py` | What was said, and one part for each thing in it |
| `app/filling.py`, `app/day_reports.py`, `app/earlier.py` | One record out of what was told, and changes to what is saved |
| `app/own_questions.py` | A worker's questions about pay, work and their own records |
| `app/noting.py`, `app/danger_talk.py` | The notes until the last yes, and the one question that does not wait |
| `app/from_outside.py` | The talk with a caller who is not on the list |
| `app/tools.py`, `app/hooks.py` | The same rules for a phone agent |
| `app/agent_input.py` | Reads what the phone agent sends, and never guesses |
| `app/rules.py` | Dates and wages |
| `app/hours.py` | Site hours, night shifts, and who was late or left early |
| `app/spoken_numbers.py`, `app/pins.py` | IDs and PINs said one digit at a time |
| `app/records.py` | What a confirmed report turns into, and how one is changed or cancelled |
| `app/identity.py`, `app/review.py` | Who is calling, and what needs a check |
| `app/phones.py` | Phone numbers from any country, kept in one form |
| `app/spoken_clips.py` | Two recorded lines in each language, for when speech or the network fails |
| `app/sarvam.py` | Every call to Sarvam, in one file |
| `app/words/` | The topics and every spoken line, one file for each language |
| `app/health.py`, `app/watch.py` | What is failing just now, the rest a failing service gets, and `/health` |
| `app/missed.py`, `app/call_log.py` | Calls that came while the app was off, kept for a check |
| `app/reading.py` | A worker's words in the reader's language, with the original |
| `app/live.py`, `app/waiting.py` | What renews by itself, and what is waiting for someone |
| `app/daily_copy.py` | A copy of the records for each of the last seven days |
| `app/undo.py` | Taking back the last step |
| `app/search.py` | Search over everything the reader may see |
| `app/hindi.py` | Puts a finished console page into Hindi |
| `app/models.py`, `app/db.py` | The tables, and bringing an older database up to date |
| `app/phone_app.py`, `app/manager_app.py` | What the [phone app](mobile.md) asks for, on a worker's phone and on the manager's |
| `app/app_phones.py` | The phones with the app, added with a code that works once |
| `mobile/` | The phone app itself |
| `app/templates/`, `styles/` | The pages and their look |
| `app/static/` | Small scripts for the menu, search, alerts and recording |

Of the other files in `app/`, those with a console page are named after it. The rest are helpers, and most say in their first line what they are for.
