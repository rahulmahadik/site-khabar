# Sarvam products used

Every call to a Sarvam model is in [`app/sarvam.py`](../app/sarvam.py). Calling out is in `app/outbound.py`.

| Product | Model | Where it is used | Why |
| --- | --- | --- | --- |
| Voice Agents, incoming calls | A Sarvam Voice Agent | The phone line | It hears, speaks and holds the call. It calls the app's endpoints for every decision. See [Connect a phone agent](phone-agent.md) |
| Saaras, speech to text | `saaras:v4` | Every turn on the browser line | Workers mix languages in one sentence. A list of site words, such as shuttering and TMT, helps it hear them |
| Sarvam Prism (Decisions API) | `sarvam-prism` | Topics, danger, yes or no, joining repeat reports | It returns a score, so the app can ask again when it is not sure |
| Chat | `sarvam-105b` | Filling in each record, the daily report, wording the morning summary, and a worker's own words in the reader's language | It follows a strict JSON form, and keeps to what was said: "someone could fall" does not become "someone fell" |
| Dictate | Default model | The supervisor's daily report and spoken announcements | It gives finished text, with numbers as digits |
| Token Factory, open models | `gemma4` | The same work as `sarvam-105b`, only when that model fails or is resting | The line keeps filling in records. The same request and the same checks in code apply |
| Content Studio (voice cloning, beta) | Default model | An announcement in the voice of the manager or supervisor who recorded it | Workers hear a voice they know, in their own language. Off until someone reads a consent sentence |
| Bulbul, text to speech | `bulbul:v4-flash` | Every reply on the browser line, and the spoken morning summary | One voice for each language |
| Mayura, translate | `mayura:v1` | Plans, announcements, emergency alerts, the summary in other languages. The backup for workers' words | Staff speak or write once |
| Document AI | Extract | Delivery challans | It gives a confidence for each field, so unsure ones are marked |

## Built, not tried for real yet

- **Voice Agents, calls out.** Used for [emergency calls](emergency-calls.md) and for ringing the manager, one call at a time through the instant outbound API. Tested with faked calls only.

## When Sarvam cannot be reached

Attendance, danger and every other report by phone need no call from the app to a Sarvam model.

A request gets one more try, and only after a quick failure, never after a slow one. Three failures in a row give that service a rest of 30 seconds, so nobody waits for it. The console then shows one message until things work again.

| If this fails | What happens |
| --- | --- |
| Speech to text | The browser sends the same recording once more by itself after a quick failure. If that fails too, the worker hears a ready-made line that it may not have arrived, and can send it again. Each step waits 8 seconds at most |
| Sorting the words | The same, and a danger word in them still goes on the console |
| Sarvam 105B | The same request goes to an open model on Token Factory. The console says calmly that the backup is in use |
| Own voice | Workers hear the announcement in the usual voice |
| Speech | The reply is shown as text, and a ready-made line says so |
| Translation | The original words are kept and translated later. For plans and announcements, the page says which languages are missing |
| Reading a challan | The page says so, and the material can be added by hand |
| Summary wording | A plain summary made by code is used |
| Joining repeats | Each report stays its own issue |
