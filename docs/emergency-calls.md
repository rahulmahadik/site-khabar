# Emergency calls

The manager or a supervisor writes one message, checks it in every language, and starts the alert. The app then calls the approved workers of that site one after another and asks each one a single question: are you safe?

**Calls are off by default. Make one trial call to your own phone, then switch them on.** It does not replace the emergency services. In an emergency call 112.

## What it does

- A person starts it. A danger report never starts it by itself.
- It calls only approved workers of the open site who have agreed to be called. Tick this on the worker's page.
- Those marked present today are called first, then the rest.
- Each worker hears the checked message in their own language. The voice agent then asks: are you safe?
- Nobody counts as safe without a clear yes. Silence, "who is this?" and "perhaps" do not count.
- A no, a call for help or "yes, but my friend is hurt" puts the worker at the top as needing help, and it stays there even if a yes comes later.
- The page fills by itself. It shows the worker's own words, and the floor if they named one.
- A worker who missed the call can ring the normal line from their own phone while the alert is on. They are asked the same question before anything else.
- If a call breaks off, what the worker said until then can still count as a call for help, but never as safe.
- Whoever has not said that they are safe is called once more, after at least a minute. Nobody is called a third time.
- **Stop the alert** stops everyone who is still waiting. A call that is already ringing goes on.
- A double click changes nothing, and a second alert cannot start while one is on.

With 3 calls at once and about a minute for each, 40 people take around a quarter of an hour. A larger Sarvam plan allows more calls at once. For a large site use a siren as well.

## Before you start

You need a phone number that can call out, connected in Sarvam under **Deploy > Phone Numbers**. Renting one needs identity papers (KYC). Sarvam's docs say that rented numbers can be used in outgoing campaigns, and do not say it for single calls, so ask them before you pay. The app also needs an HTTPS address that Sarvam can reach.

Check the local rules for automatic calls. Call only people who agreed.

## 1. A second voice agent

Make a new agent for calling out. The agent of the phone line greets people who call in and does not fit here.

- **Languages:** the same eleven as the phone line.
- **Voice:** the voice of a woman in every language. The agent speaks of itself as a woman, and in Hindi, Marathi, Punjabi and Gujarati the verb shows it: "मैं माँग सकती हूँ".
- **Variable:** `emergency_call_id`, text, empty by default. The app fills it for each call.
- **First message:** anything short. The app replaces it with the checked message in the worker's language.

Instructions:

```text
You are the automatic safety call of a construction site. The first message has already told the worker what happened and asked if they are safe.
- If emergency_call_id is empty, this call only told the manager about a danger. Say goodbye and end the call.
- Listen until they have finished. Then call alert_answer with their complete words, exactly as they said them, in their language. Set answer to safe or needs_help only if it was clear. Never guess that someone is safe.
- Speak the text in say exactly as it is. If the status is ask, listen again and call alert_answer with the new words. If the status is saved, end the call, unless they go on speaking. Then call alert_answer once more.
- If they ask who is calling, say that you are an automatic voice for the site.
- If they ask not to be called, say that you understand, ask them to tell the supervisor, and end the call.
- Never say that help is coming. Never give medical advice. If someone is in danger, tell them to move away, tell the people near them and call 112.
- Speak the worker's language, in short sentences.
```

One tool, `alert_answer`:

| Setting | Value |
| --- | --- |
| Description | Use for everything the worker answers to: are you safe? |
| Type | API tool, `POST` to `<YOUR_ADDRESS>/tools/alert-answer` |
| Header | `Content-Type: application/json` |
| Auth | Bearer token, secret `AGENT_SECRET` |
| When it runs | During the conversation |
| Max wait | 10 seconds |
| Response template | `status: {{status}}, say: {{say}}` |
| `emergency_call_id` | text, the variable `@emergency_call_id` |
| `language_name` | text, `@language_name` |
| `words` | text. The worker's complete words, as they said them |
| `answer` | text, one of: `safe`, `needs_help`. Empty if it was not clear |

The app judges the words itself with Sarvam Prism. If the agent sends `safe` and the words do not say so clearly, the worker is asked again. Without `words` the app has to trust `answer`.

For workers who ring back, the agent of the phone line needs the sentence about "are you safe?" in its instructions. It is in [Connect a phone agent](phone-agent.md#5-instructions).

Save a version and note its number.

## 2. Settings

In `.env`:

| Setting | What to put there |
| --- | --- |
| `OUTBOUND_CALLS` | `on`. With anything else nobody is ever called |
| `OUTBOUND_TEST_NUMBERS` | Your own number first, with + and the country code. More numbers with commas between them. **While this is filled in, no other number is called**, whatever the page says. That includes the call to the manager |
| `SARVAM_VOICE_AGENTS_API_KEY` | From **Settings > API Key** in Voice Agents |
| `VOICE_AGENTS_ORG_ID`, `VOICE_AGENTS_WORKSPACE_ID` | Your organisation and workspace |
| `OUTBOUND_APP_ID`, `OUTBOUND_APP_VERSION` | The id of the second agent and the number of its version |
| `OUTBOUND_CONNECTION_ID`, `OUTBOUND_NUMBER` | The phone connection and the number it calls from |
| `PUBLIC_ADDRESS` | The HTTPS address of this app. Sarvam sends the result of each call there |
| `OUTBOUND_AT_ONCE` | Calls at the same time, 3 if left out. Sarvam's smallest plan allows 4, and people who call in count too |
| `EMERGENCY_CALLS_LIMIT` | The most calls for one alert, second calls included. 100 if left out |
| `MANAGER_PHONE` | Optional. Rung when a danger comes in |
| `MANAGER_LANGUAGE` | The language of that call, Hindi if left out. A code such as `ta-IN` |

If the dashboard does not show the connection id, ask Sarvam's support.

Sarvam does not sign the results of single calls. The app gives each call a random key instead and accepts only a result that brings it back.

## 3. Try it on your own phone

1. Fill in the settings with only your own number on the test list, and restart the app. **Settings** then shows **Calling workers** and **Test list** as on.
2. Add yourself as a worker with that number, approve yourself and tick that you agree to calls.
3. Open **Emergency alert** and write a message. The page must say "Test mode, calls only 1 number". Everyone else is marked "Would be called in real use".
4. Start it, answer, and say that you are safe. The page should show **Safe**. Try once without answering too: one more call comes after a minute.
5. Empty the test list only when the workers have agreed and you are ready to use it for real.

The demo never calls anyone, and says so. Its board fills with sample calls, one worker for each language, and you can answer as one of them by speaking or typing.
