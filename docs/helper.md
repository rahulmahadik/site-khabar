# A helper for questions, in Sarvam Cowork

You can connect Site Khabar to Sarvam Cowork. Then the manager can ask in a Cowork chat, in their own language: "How many people came today? What is still waiting for me?" The agent, **Site Khabar Helper**, reads the answer from the app. It also answers how-to questions from the guides.

**How far it is:** the connection is built and tested with the official MCP client. It was not connected to a Cowork workspace yet. The agent that answers from the guides was tried by hand in Cowork.

## How it works

1. The manager asks in Cowork.
2. The Cowork agent calls the app at `/cowork/mcp`, with a key. This is a small [MCP](https://modelcontextprotocol.io) server in [`app/cowork.py`](../app/cowork.py).
3. The app checks the key, reads the records, leaves out what is private and writes a line under **Changes**.
4. The agent answers in the language of the question.

| Tool | What it tells |
| --- | --- |
| `today_on_site` | Approved workers, attendance, the plan, how many requests and dangers are open |
| `open_requests` | What workers asked for and nobody has answered |
| `open_dangers` | Danger reports that nobody has marked as handled |
| `stock_and_suppliers` | What is left, what is low, and what suppliers offered |
| `sales_enquiries` | How many asked for a flat, booked visits, and what partners and advertisements brought. No buyer is named |

## What it cannot do

- It cannot change, approve, order, pay or call. There is no tool for it.
- It never gives wages, phone numbers, employee IDs or sums of advances.
- Names on the worker list and long numbers are taken out of what people said. A name spelled in another way can stay in.
- It is off until `COWORK_KEY` is set, and always off in the public demo.
- 30 questions a minute at most, and 10 tries a minute with a wrong key from one address.
- It sends no alarm and is not an emergency service. In an emergency call 112.

## Set it up

1. Put a long random value of your own in `.env` as `COWORK_KEY`, at least 32 characters, and start the app again. `openssl rand -hex 32` makes one.
2. The app needs an HTTPS address that Sarvam can reach.
3. In Cowork, add your own connector with the values in [`connector.json`](cowork/connector.json). Choose the shared key as the way to sign in, test it, and share it with nobody else.
4. Make a knowledge base from these six guides: [user-guide.md](user-guide.md), [what-it-does.md](what-it-does.md), [troubleshooting.md](troubleshooting.md), [limits.md](limits.md), [emergency-calls.md](emergency-calls.md) and [privacy-and-security.md](privacy-and-security.md).
5. Create an agent, give it the connector and the knowledge base, and paste [`instructions.md`](cowork/instructions.md).
6. Keep its access private. Whoever can open the agent can ask about the site.

To stop it, empty `COWORK_KEY` and start the app again.

## What I tried

- The endpoint: with the official MCP client, and with tests for a missing key, a wrong key, too many questions and private data.
- The agent with the guides, by hand in Cowork, one time each: how to add a worker, in Hindi (right), how to pay wages by UPI (it said that the guides do not cover it), and a man who fell and is bleeding (only the emergency lines).
- Not yet: the connection inside a Cowork workspace, so a button there can have another name than here.
