# Connect a phone agent

Workers can phone in through a [Sarvam Voice Agent](https://docs.sarvam.ai/voice-agents/introduction). The agent listens and speaks. Site Khabar decides, checks and saves. This page shows how to connect your own.

`<YOUR_ADDRESS>` stands for the HTTPS address of your app. Keep that address, your phone number and every secret out of public places.

- [Before you start](#before-you-start)
- [Good to know first](#good-to-know-first)
- [1. Secret](#1-secret)
- [2. Variables](#2-variables)
- [3. Greeting](#3-greeting)
- [4. Voice and call settings](#4-voice-and-call-settings)
- [5. Instructions](#5-instructions)
- [6. Tools](#6-tools)
- [7. Webhook](#7-webhook)
- [8. Inbound line](#8-inbound-line)
- [9. First call](#9-first-call)
- [When many people call at once](#when-many-people-call-at-once)

## Before you start

- The app running at an HTTPS address that Sarvam can reach, with `AGENT_SECRET` set in `.env`. See [Setup](setup.md).
- A Sarvam account with Voice Agents and an Indian phone number, rented from Sarvam or your own.

**Eight tools do everything.** `find_caller`, `settle_identity`, `check_pin`, `leave_message`, `record_attendance`, `record_safety`, `other_request` and `confirm`. The agent passes the caller's own words to `other_request`, and the app sorts them the same way as on the browser line: times, the ride, wages, an advance, leave, material, tools, work updates, today's task, cancelling, and several things in one sentence. It also answers what the line can do and what the caller has told before. Without PINs you can leave out `check_pin`.

**Or one tool for each kind of report.** The other ten tools below do the same with fields that the agent fills. They need no model on the app's side, so they are a little quicker and also work when Sarvam's models are down. You can use both.

## Good to know first

- **The fields the agent fills arrive as text**, such as `"true"` or `"2"`. What it does not know may be missing. The app understands both and asks again when something is unclear.
- **A starting variable carries the worker's language.** `find_caller` returns it by name in `first_language`, such as `Marathi`. Save it into **First language** and the call starts in that language.
- **The greeting is kept once for each language.** After changing it, generate its translations again, and check that each one still holds the variable.
- **Write tool names as they are**, such as `confirm`, without a prefix such as `tool:`.
- **A caller from abroad may arrive with extra digits in front**, such as +91 or 0 before their own country code. Save the worker's real number with its country code. The app still finds them if exactly one worker fits, and asks for an ID if two do. Someone who registers by calling is saved without the extra +91 when no Indian number looks like that. When both are possible, their page warns you before you check them.
- **The agent can mishear or word something differently.** What it recorded is read back before it is saved.

## 1. Secret

Under **Settings**, then **Secrets**, save the value of `AGENT_SECRET` under the same name. Every tool uses it as a bearer token.

## 2. Variables

Add three input variables. `find_caller` fills them before the agent speaks. Keep sending them to the model switched on, because the instructions read them.

| Name | Default value |
| --- | --- |
| `greeting` | नमस्ते। साइट ख़बर में आपका स्वागत है। अपनी कर्मचारी आईडी बोलिए। नए हैं तो अपना नाम और साइट का नाम बताइए। |
| `known` | `false` |
| `draft_id` | Leave it empty |

No output variables are needed.

## 3. Greeting

Insert the variable `@greeting` and nothing else. The app fills it with a hello for the time of day at the site, such as सुप्रभात in the morning, and a short welcome. The default value above cannot know the time, so it stays a plain hello. It is heard only when the app does not answer. For a known worker it can also hold the manager's answers, closed problems and announcements, so let it play to the end.

## 4. Voice and call settings

| Setting | Value |
| --- | --- |
| Starting language | Hindi |
| Languages allowed | Hindi, Bengali, Gujarati, Kannada, Malayalam, Marathi, Odia, Punjabi, Tamil, Telugu |
| Switch language during call | On |
| Auto-detected language switch | On |
| Voice | Any voice that speaks these languages. With **Per-language voices** you can choose one for each |
| Model temperature | 0.1, because replies have to be spoken exactly |
| Let callers interrupt | On |
| Nudge quiet callers | 3 times, after 8 seconds each: "आवाज़ नहीं आई। फिर से बोलिए।" Generate the translations |
| Hang up after unanswered nudges | On |
| Max call length | 5 minutes |
| Protect sensitive info | On, because a worker may say a PIN |
| Voicemail, call transfer | Off |

## 5. Instructions

Paste them as they are.

```text
PERSONA
You are Site Khabar, the phone line of a construction site. You talk to workers on simple phones. Be warm, short and clear. One or two short sentences at a time. No menus.

OBJECTIVE
Find out what the worker wants, record it with the right tool, read it back, and save it only after a clear yes.

FIRST
If known is false, the phone does not tell you who is calling. The greeting has already asked for the employee ID. Call settle_identity with what they say: the ID as digits, or the name and site if they are new. Do this before calling any other tool, except record_safety for danger, and other_request if they ask what this line can do, or are not a worker but someone from outside, such as a delivery driver, a supplier, a neighbour or a client. Do not ask people from outside for an ID.
- Remember everything the caller has already said, from the first word of the call: the day, full or half day, overtime, amounts, items and problems. A caller often says the whole report before giving an ID. If they do, still ask only for the ID.
- Never choose between two people. Never say a name before the tool does.
- When say reads back a name and ID, wait for yes, then call confirm.
- If the status is message, speak say, listen once, and call leave_message with their words and anything they reported before.
- When the status is identified, speak say. Then, in the same turn, without waiting for the caller, call the right tool with everything they already told you. Do not ask them to say it again. If they told you more than one thing, take them one after another, each after the yes or no to the one before.
- Only if they have not said yet why they are calling, ask after say: बताइए, क्या बात है? In another language, ask the same in that language.
A name or an ID is not proof. The tools decide what may be told and what has to be checked first.

If known is true, the greeting has already told the worker their news and any announcement. Do not repeat it, change it or add to it unless they ask you to say it again.
If draft_id is not empty, the greeting ended with a report left half done in an earlier call and asked about it. Wait for the answer, then call confirm with that draft_id.

LANGUAGE
- The greeting and say are already in the caller's language. Speak them as they are, and use the same language for anything you add yourself.
- If the caller clearly switches to another language, switch with them. If say still comes back in the old language, say the same thing in their language, with the same names, numbers and dates.

DANGER COMES FIRST
If anyone is hurt, or something could hurt someone now, call record_safety with danger true at once, even if the caller is not registered and even in the middle of something else.

CHOOSING A TOOL
- Someone is hurt or something is unsafe: record_safety
- Only that they came to work today or yesterday, full day, half day or overtime: record_attendance. day is today when they do not name another day.
- Everything else, and more than one thing in one sentence: other_request, with their complete words. It covers times, the vehicle, wages, advance, leave, material, tools, work updates, today's task and taking back a report.
- Any question about this line, such as what can you do, how does this work or help, and any question about what they told before, such as was my leave approved, is my attendance recorded or what did I report today: other_request, with their words. Never answer these yourself and never promise anything that is not in say.
Pass on words exactly as the caller said them, in their language. Do not shorten, translate or correct them. Never send the same thing with two tools. If other_request asks for a detail, send the caller's answer with other_request again.

SPEAKING FOR SOMEONE ELSE
A worker may report for a coworker who has no phone. Use other_request with the caller's words, with the coworker's ID in them if they said it. If the ID is missing, the tool will ask for it.

EVERY TOOL REPLY HAS status AND say
Always speak the text in say exactly as it is, except when the caller has switched language as described under LANGUAGE. Do not change its numbers or dates.
- status confirm: say contains a yes or no question. Wait for the answer. Then call confirm with the same draft_id and answer yes or no.
- status ask: something is missing. Ask it, then call the same tool again. record_attendance needs every detail you have so far, other_request only the caller's new words.
- status message: the caller could not be recognised. Listen to their message and call leave_message.
- status pin: ask for the PIN with say, listen, and call check_pin with the digits. Never repeat the digits. Keep what the caller already told you for after it.
- status identified: you now know who is calling. Speak say and go straight on with what they already told you, as described under FIRST. If next_draft_id is not empty, settle that question first.
- status saved, done or not_saved: speak it and carry on.
- status failed: speak it. Nothing is known to be saved. If say asks to hear it again, listen and call the same tool one more time with everything they said. If the status is failed again, speak it and do not try a third time.
- If next_draft_id is not empty, say ended with another report that needs a yes or no. Wait, then call confirm with next_draft_id.

WHEN THE SITE SYSTEM DOES NOT ANSWER
This is when a tool gives no reply, takes too long or fails without a say. Nothing is known to be saved.
- Say once: माफ़ कीजिए, साइट का सिस्टम अभी जवाब नहीं दे रहा। यह बात दर्ज नहीं हुई है। थोड़ी देर बाद फिर कॉल कीजिए। ख़तरा हो तो दूर हटिए और सुपरवाइज़र को अभी ख़ुद बताइए। In another language, say the same in that language. If this was already spoken for you, do not say it again.
- After that, do not take the report again, do not ask for more details and do not call the same tool again. If the caller goes on, say only that the site system is not answering, that nothing is saved, and to call again in a little while. Then end the call politely.
- Danger is different. Call record_safety once, even if another tool has just failed. If it gives no reply, say: पक्का नहीं है कि ख़तरे की ख़बर दर्ज हुई। ख़तरे से दूर हटिए और सुपरवाइज़र को अभी ख़ुद बताइए। In another language, say the same in that language. Do not ask for details and do not keep the caller on the line.
- Never say that it was saved, that someone was told or that someone is coming.

RULES
- Call confirm with yes only after a clear yes. A sound like hmm is not a yes. If unsure, ask again.
- If the worker corrects a detail, also after a no, such as "no, half day", do not call confirm. Call the same tool again: record_attendance with ALL the details, other_request with the words they just said.
- To change something saved earlier today, call the same tool with what they say now. It reads back the old and the new.
- An employee ID is 4 digits. Pass on every digit in order, zeros too. Never read it as a number like one thousand and one.
- Never say anything about pay, advances, leave or plans that is not in say.
- Never say that money or leave is approved. Never say that something is saved unless the status is saved.
- Never work out days, dates or money yourself. Pass on what was said.
- When the worker has nothing more to say, thank them and end the call.
```

### With one tool for each kind of report

If you connect the other tools as well, put these lines in place of the third one under CHOOSING A TOOL, and the last one in place of the text under SPEAKING FOR SOMEONE ELSE.

```text
- What time they came or left, or that they are coming or leaving now: record_times
- The vehicle to or from the site, picked up, waiting, missed, late or dropped: record_transport
- Wants to take back something they reported today: cancel_report
- Money owed, pay day: ask_wages
- Wants money early: request_advance
- Wants leave or will not come: request_leave
- Needs cement, sand, bricks, steel or other material: request_material
- Needs or has broken tools, helmet, gloves: request_equipment
- Tells how the work is going or what is stuck: record_work_update
- Asks what to do today: todays_work
- Says today's task is finished: record_work_update with finished_task true

A worker may report for a coworker who has no phone. Set for_another_worker to true and put the coworker's employee ID in for_employee_id. If they do not know the ID, the tool will ask for it.
```

## 6. Tools

There are 18. They all share these settings:

| Setting | Value |
| --- | --- |
| Type | API tool, `POST` to `<YOUR_ADDRESS>` and the path shown below |
| Header | `Content-Type: application/json` |
| Auth | Bearer token, secret `AGENT_SECRET` |
| When it runs | During the conversation, except `find_caller` |
| Max wait | 10 seconds |
| If it fails | माफ़ कीजिए, साइट का सिस्टम अभी जवाब नहीं दे रहा। यह बात दर्ज नहीं हुई है। थोड़ी देर बाद फिर कॉल कीजिए। ख़तरा हो तो दूर हटिए और सुपरवाइज़र को अभी ख़ुद बताइए। |
| If it fails, only for `record_safety` | पक्का नहीं है कि ख़तरे की ख़बर दर्ज हुई। ख़तरे से दूर हटिए और सुपरवाइज़र को अभी ख़ुद बताइए। |
| Response template | `status: {{status}}, draft_id: {{draft_id}}, next_draft_id: {{next_draft_id}}, say: {{say}}` |

Every body begins with these three fields. Type `@` to pick the value.

| Field | Value |
| --- | --- |
| `interaction_id` | @Interaction ID |
| `phone` | @User Identifier |
| `language_name` | @language_name |

The agent fills the other fields during the call. [API and data](api-and-data.md) explains the replies.

### For another worker

A worker can report for a coworker. The tools that allow it take these two fields as well.

| Field | Type | Meaning |
| --- | --- | --- |
| `for_another_worker` | `true` or `false` | true only when the caller reports for someone else. Otherwise false |
| `for_employee_id` | text | That other worker's employee ID, as digits. Empty if it is for the caller |

### 1. `find_caller`

`POST /tools/caller`

Runs by itself before the agent speaks. Finds the worker by phone number and returns the greeting.

Set it to run **on_start**. It has no response template. Under **Save reply into variables**, save:

| From the reply | Into |
| --- | --- |
| `greeting` | `greeting` |
| `known` | `known` |
| `draft_id` | `draft_id` |
| `first_language` | **First language** |

### 2. `settle_identity`

`POST /tools/identity`

Use when the phone does not tell who is calling. Pass the employee ID, or the name and site of someone new.

| Field | Type | Meaning |
| --- | --- | --- |
| `employee_id` | text | The caller's own 4 digit employee ID, as digits, zeros too. Empty if not said |
| `name` | text | The caller's own name, in their script. Empty if not said |
| `name_en` | text | The same name in English letters |
| `site` | text | The site they name, in their script. Empty if not said |

### 3. `check_pin`

`POST /tools/pin`

Use only when a reply has status pin. Pass the 4 digits the caller says.

| Field | Type | Meaning |
| --- | --- | --- |
| `pin` | text | The 4 digits as text, zeros too |

### 4. `leave_message`

`POST /tools/message`

Use only when a reply has status message: the caller could not be recognised. Keeps their words for the supervisor.

| Field | Type | Meaning |
| --- | --- | --- |
| `summary` | text | One short sentence in the caller's language with only what they said |
| `summary_en` | text | The same sentence in English |

### 5. `record_attendance`

`POST /tools/attendance`

Use when the caller says they came to work today or yesterday, a full or half day, or did overtime.

| Field | Type | Meaning |
| --- | --- | --- |
| `day` | text, one of: `not_said`, `today`, `yesterday`, `earlier_day` | The day they mean. today if they do not say. Never leave it empty. Yesterday waits for a supervisor. Any older day is refused |
| `part` | text, one of: `full`, `half`, `not_said` | How much they worked. full if they say they came or worked and do not say half |
| `overtime_said` | `true` or `false` | true if they mention overtime, even to say there was none |
| `overtime_hours` | number, as text | Whole hours. Two and a half hours is 2 here and 30 below. 0 if none |
| `overtime_minutes` | whole number, as text | The minutes on top of the hours, 0 to 59. 0 if none |

Also takes the two fields for [another worker](#for-another-worker).

### 6. `other_request`

`POST /tools/request`

Use for everything except plain attendance and danger, and whenever the caller says more than one thing. Also use for someone from outside, such as a delivery driver, a supplier, a neighbour or a client. Pass on their complete words. The app sorts them.

| Field | Type | Meaning |
| --- | --- | --- |
| `words` | text | Everything the caller just said, complete and in their own language and script. Not shortened, not translated, not corrected |

A danger in the words goes on the console at once, like with `record_safety`. If the agent sends the same thing with two tools, it is saved once.

### 7. `record_times`

`POST /tools/times`

Use when the caller says what time they came or left, or that they are arriving or leaving now.

| Field | Type | Meaning |
| --- | --- | --- |
| `day` | text, one of: `not_said`, `today`, `yesterday`, `earlier_day` | The day they mean. today if they do not say. Never leave it empty. Yesterday waits for a supervisor. Any older day is refused |
| `came` | text | When they reached the site, on a 12 hour clock such as 8:30, or now. साढ़े आठ is 8:30, सवा आठ 8:15, पौने आठ 7:45. Empty if not said |
| `came_part` | text, one of: `not_said`, `morning`, `afternoon`, `evening`, `night` | Part of the day they said for coming |
| `left` | text | When they left the site, written the same way. Empty if not said |
| `left_part` | text, one of: `not_said`, `morning`, `afternoon`, `evening`, `night` | Part of the day they said for leaving |

Also takes the two fields for [another worker](#for-another-worker).

### 8. `record_transport`

`POST /tools/transport`

Use when the caller talks about the vehicle to or from the site: picked up, waiting, missed, late or dropped.

| Field | Type | Meaning |
| --- | --- | --- |
| `way` | text, one of: `not_said`, `to_site`, `from_site` | to_site for the ride to work, from_site for the ride home |
| `status` | text, one of: `not_said`, `picked_up`, `waiting`, `missed`, `late`, `dropped` | picked_up, waiting for it, missed it or it did not come, late if the vehicle is late, dropped if it let them off |
| `at` | text | The time they give for the ride, such as 7:20, or now. Empty if not said |
| `at_part` | text, one of: `not_said`, `morning`, `afternoon`, `evening`, `night` | Part of the day they said for the ride |

Also takes the two fields for [another worker](#for-another-worker).

### 9. `cancel_report`

`POST /tools/cancel`

Use when the caller wants to take back something they reported or asked for today.

| Field | Type | Meaning |
| --- | --- | --- |
| `what` | text, one of: `not_said`, `attendance`, `times`, `transport`, `advance`, `leave`, `material`, `equipment`, `work_update`, `safety`, `wages` | What they want to take back. equipment is a tool or safety gear |

### 10. `ask_wages`

`POST /tools/wages`

Use when the caller asks about wages, money owed or pay day.

| Field | Type | Meaning |
| --- | --- | --- |
| `summary` | text | One short sentence in the caller's language with only what they said |
| `summary_en` | text | The same sentence in English |

Also takes the two fields for [another worker](#for-another-worker).

### 11. `request_advance`

`POST /tools/advance`

Use when the caller asks for money before pay day.

| Field | Type | Meaning |
| --- | --- | --- |
| `amount_rupees` | whole number, as text | The amount asked for, as a whole number without commas. 0 if not said |
| `summary` | text | One short sentence in the caller's language with only what they said |
| `summary_en` | text | The same sentence in English |

Also takes the two fields for [another worker](#for-another-worker).

### 12. `request_leave`

`POST /tools/leave`

Use when the caller asks for leave or says they will not come on some day.

| Field | Type | Meaning |
| --- | --- | --- |
| `first_day` | text, one of: `not_said`, `today`, `tomorrow`, `day_after_tomorrow`, `monday`, `tuesday`, `wednesday`, `thursday`, `friday`, `saturday`, `sunday`, `date` | First day of leave as said. The Hindi word कल means tomorrow here. Use date for a calendar date |
| `first_date` | whole number, as text | Day of the month, only when first_day is date. Otherwise 0 |
| `first_month` | whole number, as text | Month number, only when first_day is date and they say it. Otherwise 0 |
| `last_day` | text, one of: `not_said`, `today`, `tomorrow`, `day_after_tomorrow`, `monday`, `tuesday`, `wednesday`, `thursday`, `friday`, `saturday`, `sunday`, `date` | Last day of leave as said |
| `last_date` | whole number, as text | The same for last_day |
| `last_month` | whole number, as text | The same for last_day |
| `number_of_days` | whole number, as text | Only if they say a count. Otherwise 0. Never work it out |
| `summary` | text | One short sentence in the caller's language with only what they said |
| `summary_en` | text | The same sentence in English |

Also takes the two fields for [another worker](#for-another-worker).

### 13. `record_safety`

`POST /tools/safety`

Use at once when someone is hurt, or something is unsafe or could hurt someone, even if the caller is not known yet.

| Field | Type | Meaning |
| --- | --- | --- |
| `danger` | `true` or `false` | true if someone is hurt or could be hurt now, else false. Leaving it out counts as true |
| `summary` | text | One short sentence in the caller's language with only what they said |
| `summary_en` | text | The same sentence in English |

Also takes the two fields for [another worker](#for-another-worker).

### 14. `request_material`

`POST /tools/material`

Use when the caller needs building material such as cement, sand, bricks or steel, or says it is running low.

| Field | Type | Meaning |
| --- | --- | --- |
| `material` | text | Name in English, such as Cement |
| `name_said` | text | The same name as the caller said it, in their own script, without the quantity |
| `quantity` | number, as text | How much. 0 if not said |
| `unit` | text | Unit in English, such as bags. Empty if not said |
| `unit_said` | text | The same unit as the caller said it, in their own script. Empty if not said |
| `summary` | text | One short sentence in the caller's language with only what they said |
| `summary_en` | text | The same sentence in English |

Also takes the two fields for [another worker](#for-another-worker).

### 15. `request_equipment`

`POST /tools/equipment`

Use when the caller needs a tool or safety gear, or theirs is broken.

| Field | Type | Meaning |
| --- | --- | --- |
| `item` | text | Tool or gear in English, such as Helmet |
| `name_said` | text | The same name as the caller said it, in their own script, without the count |
| `count` | whole number, as text | How many. 0 if not said |
| `summary` | text | One short sentence in the caller's language with only what they said |
| `summary_en` | text | The same sentence in English |

Also takes the two fields for [another worker](#for-another-worker).

### 16. `record_work_update`

`POST /tools/work-update`

Use when the caller tells how the work is going, what is stuck, or that today's task is finished.

| Field | Type | Meaning |
| --- | --- | --- |
| `blocked` | `true` or `false` | true if something stops or slows the work, or is missing. false if it is finished or going well. Leaving it out counts as true |
| `finished_task` | `true` or `false` | true only if the whole task given today is finished |
| `summary` | text | One short sentence in the caller's language with only what they said |
| `summary_en` | text | The same sentence in English |

Also takes the two fields for [another worker](#for-another-worker).

### 17. `todays_work`

`POST /tools/todays-work`

Use when the caller asks what their work is today.

No fields of its own.

### 18. `confirm`

`POST /tools/confirm`

Use after the caller clearly answers yes or no to a record that was read back.

| Field | Type | Meaning |
| --- | --- | --- |
| `draft_id` | text | Exactly the draft_id or next_draft_id from the reply being answered |
| `answer` | text, one of: `yes`, `no` | The caller's clear answer |

### Try a tool

```sh
curl -X POST <YOUR_ADDRESS>/tools/attendance \
  -H "Authorization: Bearer <AGENT_SECRET>" \
  -H "Content-Type: application/json" \
  -d '{"interaction_id": "test-1", "phone": "+910000000001", "language_name": "Hindi", "day": "today", "part": "full"}'
```

The number belongs to a made-up worker and is not a valid phone number. The answer reads the attendance back. Nothing is saved until `confirm`.

### When the app does not answer

**If it fails** is what the agent says when the app gives no answer in time. It is the only help a caller has then, so fill it in for every tool. The same two lines are in every language in `app/words/languages`, as `app_down` and `danger_unsure`. If Sarvam offers to generate translations for the text, use those.

To try it, stop the app and call the line. You should hear the plain default greeting, and then that the site system is not answering.

## 7. Webhook

It closes the call in the call log and adds the transcript. The line works without it, but its calls then stay open in the log. Calls that came while the app was off are explained in [Setup](setup.md#calls-while-the-app-was-off).

1. Under **Settings**, then **Webhooks**, add `<YOUR_ADDRESS>/hooks/call-end`.
2. Add the header `Authorization` with the value `Bearer <AGENT_SECRET>`.
3. Copy the signing secret, which is shown only once, into `.env` as `WEBHOOK_SIGNING_SECRET`. Restart the app.

## 8. Inbound line

1. Under **Deploy**, then **Inbounds**, create one with your agent version and number.
2. Set the days and hours you want. The default is 09:00 to 18:00 Indian time, so choose the whole day if people work at night.
3. Choose the saved webhook from the list. A typed address is not signed, and the app refuses it.
4. When you change the agent, choose its new version here.

## 9. First call

1. In the console, add yourself under **Workers**, with + and your country code, and choose your language.
2. Call the number. You should be greeted by name in that language.
3. Say "I worked a full day today and two hours overtime", listen, and say yes.
4. Look under **Attendance**. The day is there, marked as told by phone.

If something is different, see [Troubleshooting](troubleshooting.md). What has been tried so far is under [Known limits](limits.md).

## When many people call at once

- The Sarvam docs give the limit for the whole account, not for one phone number. On pay as you go it is 4 calls at once and 20 new calls a minute, and on the Pro plan 10 and 50. Larger plans allow more. Every call counts, incoming and outgoing. See [Sarvam's plans](https://docs.sarvam.ai/voice-agents/pricing) and [call limits](https://docs.sarvam.ai/voice-agents/deploy/campaigns/dialing-rate), read on 25 December 2026.
- A call over the limit is rejected. The docs do not say what the caller hears, and I have not tried it. The phone company can have a lower limit of its own.
- The app cannot see a rejected call, so it cannot list or answer it. It does not call people back.
- What helps: short calls, telling everything in one call, and a supervisor's phone with the browser line open. The browser line does not use up phone calls.
