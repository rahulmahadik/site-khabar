# Sarvam products used

Every call from the app to a Sarvam model is in [`app/sarvam.py`](../app/sarvam.py). Calling out is in [`app/outbound.py`](../app/outbound.py). Voice Agents call the app instead, in [`app/tools.py`](../app/tools.py).

| Product | Model | Where it is used | Why | Code |
| --- | --- | --- | --- | --- |
| Voice Agents, incoming calls | A Sarvam Voice Agent | The phone line | It hears, speaks and holds the call. It calls the app's endpoints for every decision. See [Connect a phone agent](phone-agent.md) | [`tools.py`](../app/tools.py) |
| Saaras, speech to text | `saaras:v4` | Every turn on the browser line | Workers mix languages in one sentence. A list of site words, such as shuttering and TMT, helps it hear them | [`conversation.py`](../app/conversation.py) |
| Sarvam Prism (Decisions API) | `sarvam-prism` | Topics, danger, yes or no, joining repeat reports | It returns a score, so the app can ask again when it is not sure | [`conversation.py`](../app/conversation.py), [`repeats.py`](../app/repeats.py) |
| Chat | `sarvam-105b` | Splitting a sentence into reports, filling in each one, picking out a spoken ID or name, the daily report, wording the morning summary, and a worker's own words in the reader's language | It follows a strict JSON form, and keeps to what was said: "someone could fall" does not become "someone fell" | [`parts.py`](../app/parts.py), [`reading.py`](../app/reading.py), [`sales_talk.py`](../app/sales_talk.py), [`adverts.py`](../app/adverts.py) |
| Dictate | Default model | The supervisor's daily report and spoken announcements | It gives finished text, with numbers as digits | [`reports.py`](../app/reports.py), [`notices.py`](../app/notices.py) |
| Token Factory, open models | `gemma4` | The same work as `sarvam-105b`, only when that model fails or is resting | The agent keeps filling in records. The same request and the same checks in code apply | [`sarvam.py`](../app/sarvam.py) |
| Content Studio (voice cloning, beta) | Default model | An announcement in the voice of the manager or supervisor who recorded it | Workers hear a voice they know, in their own language. Off until someone reads a consent sentence | [`own_voice.py`](../app/own_voice.py) |
| Bulbul, text to speech | `bulbul:v4-flash` | Every reply on the browser line, and the spoken morning summary | One voice for each language | [`voice.py`](../app/voice.py), [`morning.py`](../app/morning.py) |
| Mayura, translate | `mayura:v1` | Plans, announcements, emergency alerts, the summary in other languages. The backup for workers' words | Staff speak or write once | [`plan.py`](../app/plan.py), [`notices.py`](../app/notices.py), [`alerting.py`](../app/alerting.py) |
| Document AI | Extract | Delivery notes and a buyer's documents | It gives a confidence for each field, so unsure ones are marked | [`stock.py`](../app/stock.py), [`papers.py`](../app/papers.py) |
| Cowork (Managed Agents) | An agent on `sarvam-105b` with six functions of this app | [Ask Site Khabar](helper.md): the manager asks about the site or the app, typed or spoken, and gets an answer in the same language | It picks what to look up by itself. The functions run in this app, only read and leave out private things. The app checks each number in the answer and deletes the talk at Sarvam | [`ask.py`](../app/ask.py), [`facts.py`](../app/facts.py), `AgentTalk` in [`sarvam.py`](../app/sarvam.py) |

## Languages

The agent speaks ten Indian languages and English. Sarvam can hear 12 more, but Bulbul has no voice for them, so the agent could not read anything back in them. They are left out.

## Built, not tried for real yet

- **Voice Agents, calls out.** Used for [emergency calls](emergency-calls.md) and for ringing the manager, one call at a time through the instant outbound API. Tested with faked calls only.
- **Your own Cowork chat.** The [extra connector](helper.md#your-own-cowork-chat) is tested with the official MCP client. It has not been connected to a Cowork workspace yet.

## When Sarvam cannot be reached

Attendance and danger by phone need no call from the app to a Sarvam model. Other reports by phone do, because the app sorts the caller's own words.

A request gets one more try, and only after a quick failure, never after a slow one. Three failures in a row give that service a rest of 30 seconds, so nobody waits for it. The console then shows one message until things work again.

| If this fails | What happens |
| --- | --- |
| Speech to text | The browser sends the same recording once more by itself after a quick failure. If that fails too, the worker hears a ready-made line that it may not have arrived, and can send it again. Each step waits 8 seconds at most |
| Sorting the words | The same, and a danger word in them still goes on the console |
| Sarvam 105B | The same request goes to an open model on Token Factory. The console says calmly that the backup is in use |
| Own voice | Workers hear the announcement in the usual voice |
| Speech | The reply is shown as text, and a ready-made line says so |
| Translation | The original words are kept and translated later. For plans and announcements, the page says which languages are missing |
| Reading a delivery note | The page says so, and the material can be added by hand |
| Summary wording | A plain summary made by code is used |
| Joining repeats | Each report stays its own issue |
| Ask Site Khabar | A calm message with links to the pages that have the answer |
