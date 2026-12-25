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
        L -->|own phone, clear yes| D[(SQLite)]
        L -->|someone else's phone| Q[To check]
        Q -->|approved| D
        C -->|danger, before the yes| D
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
| 1. Listen | He says in Hindi that he needs an advance | **Saaras** turns speech into text |
| 2. Who is calling | His own phone names him. From an unknown phone, it asks for an employee ID | Code checks the phone. **Sarvam 105B** picks out a spoken ID or name |
| 3. What he wants | An advance, and not a danger | **Decisions API** scores every topic, and danger, in one go |
| 4. Details | He gave no amount, so it asks how much. He says two thousand | **Sarvam 105B** fills in the request. Code sees what is missing |
| 5. Read back | "A request for an advance of 2000 rupees. This is not an approval. Shall I record it for the manager?" | **Bulbul** speaks every reply |
| 6. Act | He says yes. The request is saved and waits for the manager, who approves it | **Decisions API** makes sure the yes is clear. Code saves it |
| 7. Follow up | His next call begins with the answer. The manager pays him and marks it as paid, and it comes off what he is owed | Code keeps the answer. **Bulbul** says it |

Plain code does the arithmetic and never saves the same report twice.

## One turn in the browser

1. The browser sends a recording with an id. The same id sent twice gives the same answer and saves nothing twice.
2. Saaras turns it into text.
3. The Decisions API scores every topic, danger, and yes or no in one request.
4. A danger is written to the console now, before anything is confirmed.
5. For each topic, Sarvam 105B fills in a fixed form, such as a day, an amount or a place.
6. Code checks the form, works out dates and money, and asks if something is missing.
7. The record is read back. A clear yes saves it. Anything else does not.

## One turn on the phone

```mermaid
sequenceDiagram
    participant W as Worker
    participant A as Sarvam Voice Agent
    participant K as Site Khabar
    W->>A: Calls the line
    A->>K: Who has this number?
    K-->>A: The name, and a greeting in their language
    A->>W: Greets them by name
    W->>A: Full day today, two hours overtime
    A->>K: Attendance
    K-->>A: The words to read back
    A->>W: Reads it back and asks if it is right
    W->>A: Yes
    A->>K: Confirmed
    K-->>A: Saved, now on the console
```

1. When the call starts, the agent sends the caller's number. The app finds the worker and answers with their language and a greeting that follows the site's clock.
2. The agent listens, picks a tool, such as attendance, and fills in its fields.
3. The app checks the fields with the same rules as the browser line. It answers with a status and the exact words to say.
4. The agent speaks them. After a clear yes it calls `confirm`, and only then is the record saved. A danger is already on the console.

If the app does not answer during a call, the worker is told that nothing is saved and to call again in a little while. For a danger, they are told to move away and tell the supervisor now. [What happens when something is down](troubleshooting.md#when-something-is-down).

If the app does not know the number, it asks for an employee ID before anything else except a danger. [Connect a phone agent](phone-agent.md) has the full setup.

## Rules worth knowing

- **Models listen and word things. Code decides and counts.** No model adds up wages or picks who a caller is.
- **Yes has to be clear.** In the browser, the score for yes must be at least 0.9, and a lower one asks again. On the phone, the agent is told to pass on only a clear yes.
- **A phone is proof, a name is not.** `app/identity.py` holds that rule, and `app/review.py` holds what waits.
- **Times never touch pay.** Late, early and hours on site are worked out each time they are shown. Only the days and overtime a person confirmed or approved count for wages.
- **Each day keeps its wage.** What a day earned is saved with the day.
- **A model never holds up a report.** Nothing stays half written while a model is thinking, and what a caller confirmed is written before the next question.
- **Sites are kept apart in one place.** `app/sites.py` adds the site to every query a console page makes.

## Where things are

| File | What it holds |
| --- | --- |
| `app/conversation.py` | What the line says and does in a call |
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
| `app/templates/`, `styles/` | The pages and their look |
| `app/static/` | Small scripts for the menu, search, alerts and recording |

The other files in `app/` are one console page each, named after the page.
