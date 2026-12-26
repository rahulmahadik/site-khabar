# Calling a worker back

A worker asks for an advance, leave, material or a tool, or corrects something. The manager approves, refuses or asks a question, with a few words of their own. A second button, **Call and tell the worker**, lets the voice agent ring the worker and say it.

**This is built and tested with faked calls only. No real call has been made.** It is off until you switch it on.

## What it does

- It calls only after a person has pressed the button, and only this one worker. Approving or refusing alone calls nobody.
- It says that it is the site's voice AI agent and for whom it calls. Nothing yet about money or leave.
- The worker has to say their employee ID, and their PIN if the site uses PINs. The line does not say the ID first.
- Then it tells the answer in one or two sentences, in the worker's language. The manager's own words are translated by Sarvam.
- A question is asked, and the worker's answer goes back to the request in their own words, with a reading in the manager's language. Nothing is decided from it.
- If someone else picks up, or the ID is wrong twice, it only says "please ask them to call the site line".
- A danger that is said in such a call waits on **Today** for a person to confirm it.

## When it does not call

- Between 9 at night and 7 in the morning. A press at night waits for the morning.
- If the worker has not agreed to calls, has left, or has a sample number.
- If a test list is set and the number is not on it.
- When the limit for the day is reached. It counts every try.
- While an emergency alert is calling.
- When the answer has changed, or the worker has already heard it in a call of their own.

There are at most two tries, ten minutes apart, and the second only if nobody was reached. Whoever hangs up is not called again. After that the worker hears it once, the next time they call the line.

The request shows how it went: heard, answered, no answer, busy, hung up, or someone else picked up. Every step is in the change log. Sarvam has no result of its own for hanging up, so the app takes a connected call in which the answer was never told as hung up.

A supervisor and a guest cannot use it.

## Setting it up

It uses the second voice agent and the settings of [Emergency calls](emergency-calls.md). Do that first.

**1. One more variable** in that agent: `call_back_id`, text, empty by default. The app fills it for each call.

**2. In its instructions**, change the line that starts "If emergency_call_id is empty" to "If emergency_call_id and call_back_id are both empty", and add at the end:

```text
If call_back_id is filled in, this is not a safety call. The first message has only asked the person for their employee ID.
- After everything they say, call call_back_answer with their complete words. Never use alert_answer in this call.
- Speak the text in say exactly as it is. If the status is ask, listen and call call_back_answer again. If the status is done or failed, say it and end the call.
- Never say what the call is about yourself. Never say an employee ID or a PIN, and never help the person to guess one.
- If they ask who is calling, say that you are the voice AI agent of the site.
- If they are silent, call call_back_answer with empty words.
```

**3. One more tool**, `call_back_answer`:

| Setting | Value |
| --- | --- |
| Description | Use for everything the person says when call_back_id is filled in |
| Type | API tool, `POST` to `<YOUR_ADDRESS>/tools/call-back-answer` |
| Header | `Content-Type: application/json` |
| Auth | Bearer token, secret `AGENT_SECRET` |
| When it runs | During the conversation |
| Max wait | 10 seconds |
| Response template | `status: {{status}}, say: {{say}}` |
| `call_back_id` | text, the variable `@call_back_id` |
| `language_name` | text, `@language_name` |
| `words` | text. Their complete words, as they said them. Numbers as digits |

**4. In `.env`:**

| Setting | What to put there |
| --- | --- |
| `CALL_BACKS` | `on`. With anything else no worker is called back, even if emergency calls are on |
| `CALL_BACKS_A_DAY` | The most tries in a day, 20 if left out |

Save a version of the agent, put its number in `OUTBOUND_APP_VERSION`, and restart the app. **Settings** then shows **Calling workers back** as on.

## Try it on your own phone

1. Keep only your own number on the test list.
2. Add yourself as a worker with that number, approve yourself and tick that you agree to calls.
3. Call the line, ask for an advance, and approve it with a reason under **Requests**.
4. Press **Call and tell the worker**. Try once with a wrong ID and once without picking up.

In the demo the call is pretended, and says so. You play the worker: pick up, let it ring, be someone else, or answer.

## What Sarvam hears

The agent hears the whole call, with the employee ID and the PIN, and its transcript can hold them. The app does not read or keep that transcript.
