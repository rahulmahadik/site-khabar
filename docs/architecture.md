# Architecture

Site Khabar is a voice AI agent: one Python app, one SQLite file, and Sarvam for speech and language. The pages are plain HTML from the server, with HTMX for the parts that change.

```mermaid
flowchart TB
    subgraph Speak
        W([Worker]) --> V[Browser line<br>/voice]
        W -. not connected yet .-> A[Sarvam Voice Agent]
        S([Supervisor]) --> R[Daily report<br>/reports]
    end
    subgraph App
        V --> C[Conversation<br>one turn at a time]
        A -.-> T[Agent endpoints<br>/tools and /hooks]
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

## One turn on the line

1. The browser sends a recording with an id. The same id sent twice gives the same answer and saves nothing twice.
2. Saaras turns it into text.
3. The Decisions API scores every topic, danger, and yes or no in one request.
4. A danger is written to the console now, before anything is confirmed.
5. For each topic, Sarvam 105B fills in a fixed form, such as a day, an amount or a place.
6. Code checks the form, works out dates and money, and asks if something is missing.
7. The record is read back. A clear yes saves it. Anything else does not.

## Rules worth knowing

- **Models listen and word things. Code decides and counts.** No model adds up wages or picks who a caller is.
- **Yes has to be clear.** The score for yes must be at least 0.9. A lower one asks again.
- **A phone is proof, a name is not.** `app/identity.py` holds that rule, and `app/review.py` holds what waits.
- **Times never touch pay.** Late, early and hours on site are worked out each time they are shown. Only the days and overtime a person confirmed or approved count for wages.
- **Each day keeps its wage.** What a day earned is saved with the day.
- **Sites are kept apart in one place.** `app/sites.py` adds the site to every query a console page makes.

## Where things are

| File | What it holds |
| --- | --- |
| `app/conversation.py` | What the line says and does in a call |
| `app/tools.py`, `app/hooks.py` | The same rules for a phone agent |
| `app/rules.py` | Dates and wages |
| `app/hours.py` | Site hours, night shifts, and who was late or left early |
| `app/spoken_numbers.py`, `app/pins.py` | IDs and PINs said one digit at a time |
| `app/records.py` | What a confirmed report turns into, and how one is changed or cancelled |
| `app/identity.py`, `app/review.py` | Who is calling, and what needs a check |
| `app/spoken_clips.py` | Two recorded lines in each language, for when speech or the network fails |
| `app/sarvam.py` | Every call to Sarvam, in one file |
| `app/words/` | The topics and every spoken line, one file for each language |
| `app/reading.py` | A worker's words in the reader's language, with the original |
| `app/live.py`, `app/waiting.py` | What renews by itself, and what is waiting for someone |
| `app/undo.py` | Taking back the last step |
| `app/search.py` | Search over everything the reader may see |
| `app/hindi.py` | Puts a finished console page into Hindi |
| `app/models.py`, `app/db.py` | The tables, and bringing an older database up to date |
| `app/templates/`, `styles/` | The pages and their look |
| `app/static/` | Small scripts for the menu, search, alerts and recording |

The other files in `app/` are one console page each, named after the page.
