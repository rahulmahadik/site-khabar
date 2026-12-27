# Ask Site Khabar

The manager asks a question, typed or spoken, in any of the app's languages: "Who has not come today?", "Is there enough cement?", "How do I add a worker?" A **Sarvam Managed Agent**, the kind of agent that runs in Cowork, answers in the language of the question. The box is at the top of **Help**, and **Ask** on Today leads there.

![An answer under Ask Site Khabar, with what it looked at](images/ask.webp)

## How it works

1. The app takes names and long numbers out of the question and sends it to the agent, with the language to answer in.
2. The agent calls the functions it needs. They run in this app, only read, and leave out what is private.
3. The agent writes the answer. If it looked up nothing, it is told to look first, unless it refused. The app checks that every number in it stands in what the functions returned. If not, the agent gets one more try, and after that the answer is not shown.
4. The page shows the answer, what was looked at, and links to the pages.
5. The app deletes the talk at Sarvam.

| Function | What it tells the agent |
| --- | --- |
| `today_on_site` | How many came, how many have no attendance yet, the plan, how much waits |
| `open_requests` | What workers asked for and nobody has answered |
| `open_dangers` | Danger reports that nobody has marked as handled |
| `stock_and_suppliers` | What is left, what is low, and what suppliers offered |
| `sales_enquiries` | How many asked for a flat, booked visits, partners and advertisements. No buyer is named |
| `look_in_guides` | The part of these guides that fits the question |

| Where | What |
| --- | --- |
| [`app/sarvam.py`](../app/sarvam.py) | `AgentTalk`: every request to the Managed Agents API |
| [`app/ask.py`](../app/ask.py) | The question, the check of numbers, the answer |
| [`app/facts.py`](../app/facts.py), [`app/guides.py`](../app/guides.py) | The functions |
| [`app/make_agent.py`](../app/make_agent.py) | Creates the agent and brings it up to date |
| [`docs/cowork/instructions.md`](cowork/instructions.md) | What the agent is told |

The agent runs on `sarvam-105b`. All of its built-in tools are off: no web search, sandbox, code, to-do list, schedules, questions back or sub-agents.

## What it cannot do

- It cannot change, approve, order, pay or call. There is no function for it. It names the page where you can.
- It is not given names of workers or buyers, phone numbers, employee IDs, wages or sums of advances. A name you type yourself is taken out, but one spelled in another way can stay in. For "who has not come" the app adds the names below the answer by itself.
- It sends no alarm. If someone tells of an accident, the app shows its own words with 112, not those of the agent.
- A supervisor can ask too, but gets no supplier offers. A guest cannot ask.
- 6 questions a minute and 200 a day. An answer that takes longer than 20 seconds is given up, with a calm message and links to the pages.
- In the public demo every visitor asks about their own copy of the sample site, within the same limits as everything else there.

## Switch it on

1. Put your `SARVAM_API_KEY` in `.env`.
2. Run `uv run python -m app.make_agent`. It creates the agent, makes it live and writes `COWORK_AGENT_ID` into `.env`.
3. Start the app again.

After a change to the instructions or the functions, run the same command again. It updates the same agent. To switch it off, empty `COWORK_AGENT_ID`.

## What was tried

15 questions to the real agent in English, Hindi, Marathi, Tamil and Telugu, typed, on the sample site, on 27 December 2026:

- Every number was right.
- 14 answers were right in every part. One, in Telugu, said "the next floor" where the record says the third floor.
- It refused to approve a request and to tell names, IDs, a wage and a phone number. It did not answer a question about cricket. For an accident it answered only 112, and then the app shows its own words.
- Half of the answers came within 2.5 seconds. The slowest took 11.7.

The answers were compared with the records of the sample site. No native speaker has checked the wording, and spoken questions are tested with a stand-in only. The other tests of this feature use a stand-in too, so they cost nothing. [Known limits](limits.md).

## Your own Cowork chat

As an extra, your own Cowork workspace can read the same facts through a small [MCP](https://modelcontextprotocol.io) server in [`app/cowork.py`](../app/cowork.py). It is tested with the official MCP client and has not been connected to a workspace yet.

1. Put a random value of at least 32 characters in `.env` as `COWORK_KEY`. `openssl rand -hex 32` makes one.
2. In Cowork, add a connector with the values in [`connector.json`](cowork/connector.json) and choose the shared key as the way to sign in. The app needs an HTTPS address that Sarvam can reach.
3. Keep the agent that uses it private. Whoever can open it can ask about the site.

It is off until `COWORK_KEY` is set, and always off in the public demo. Each look leaves a line under **Changes**.
