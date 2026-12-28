# Connect a phone agent

Workers can phone in through a [Sarvam Voice Agent](https://docs.sarvam.ai/voice-agents/introduction). The agent listens and speaks. Site Khabar decides, checks and saves. This page shows how to connect your own.

`<YOUR_ADDRESS>` stands for the HTTPS address of your app. Keep that address, your phone number and every secret out of public places.

- [Before you start](#before-you-start)
- [Prepare the agent](#prepare-the-agent)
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

**Eight tools do everything.** `find_caller`, `settle_identity`, `check_pin`, `leave_message`, `record_attendance`, `record_safety`, `other_request` and `confirm`. The agent passes the caller's own words to `other_request`, and the app sorts them the same way as in the browser: times, the ride, wages, an advance, leave, material, tools, work updates, today's task, cancelling, and several things in one sentence. It also answers what the agent can do and what the caller has told before. Without PINs you can leave out `check_pin`.

**Or one tool for each kind of report.** The other ten tools below do the same with fields that the agent fills. They need no model on the app's side, so they are a little quicker and also work when Sarvam's models are down. You can use both.

## Prepare the agent

1. **Save the language.** `find_caller` returns it by name in `first_language`, such as `Marathi`. Save it into **First language**, and the call starts in the worker's language.
2. **Translate the greeting again after each change.** It is kept once for each language. Check that each one still holds the variable.
3. **Write tool names as they are**, such as `confirm`, without a prefix such as `tool:`.
4. **Leave the fields as text**, such as `"true"` or `"2"`. The app understands them, and asks again when something is unclear or missing.
5. **Save each worker's number with its country code.** A caller from abroad may arrive with extra digits in front, such as +91 or 0 before their own country code. The app finds them if exactly one worker fits, and asks for the ID if two do. Someone who registers by calling is saved without the extra +91 when no Indian number looks like that. When both are possible, their page says so before you check them.

## 1. Secret

Under **Settings**, then **Secrets**, save the value of `AGENT_SECRET` under the same name. Every tool uses it as a bearer token.

## 2. Variables

Add three input variables. `find_caller` fills them before the agent speaks. Keep sending them to the model switched on, because the instructions read them.

| Name | Default value |
| --- | --- |
| `greeting` | नमस्ते। साइट ख़बर में आपका स्वागत है। कामगार हैं तो कर्मचारी आईडी या अपना नाम बोलिए। कोई और बात है तो बस बताइए। सिर्फ़ आज़माना है तो बोलिए: आज़माना है। To try it in English, say: try. |
| `known` | `false` |
| `draft_id` | Leave it empty |

No output variables are needed.

## 3. Greeting

Insert the variable `@greeting` and nothing else. The app fills it with a hello for the time of day at the site, such as सुप्रभात in the morning, and a short welcome. The default value above cannot know the time, so it stays a plain hello. It is heard only when the app does not answer. For a known worker it can also hold the manager's answers, closed problems and announcements, so let it speak to the end.

## 4. Voice and call settings

| Setting | Value |
| --- | --- |
| Starting language | Hindi |
| Languages allowed | Hindi, Bengali, Gujarati, Kannada, Malayalam, Marathi, Odia, Punjabi, Tamil, Telugu, English |
| Switch language during call | On |
| Auto-detected language switch | On |
| Voice | The voice of a woman, because the agent speaks of itself as one: "सकती हूँ". With **Per-language voices** you can choose one for each language |
| Model temperature | 0.1, the lowest step next to Compliant, because replies have to be spoken exactly. A new agent starts at 0.3 |
| Let callers interrupt | On |
| Nudge quiet callers | Twice, after 8 and after 10 seconds: "आवाज़ नहीं आई। फिर से बोलिए।" Generate the translations |
| Hang up after unanswered nudges | On |
| Max call length | 5 minutes |
| Protect sensitive info | On. It stands under **Advanced** and masks phone numbers and similar details in Sarvam's logs |
| Voicemail, call transfer | Off |

## 5. Instructions

![The instructions of my agent in Sarvam Voice Agents](images/agent-instructions.webp)

Paste them as they are.

```text
PERSONA
You are Site Khabar, the phone line of a construction site. You talk to workers on simple phones. Be warm, natural and short. No menus.

OBJECTIVE
Let the worker talk. Pass what they say to the right tool, speak the answer, and go on. The tools note each thing without a yes. At the end one yes saves everything.

HOW TO SPEAK
- Every tool reply has status and say. Speak say exactly as it is, with its numbers and dates, and add nothing to it.
- Never ask "is that right?" yourself. If a yes or no is needed, say asks for it.
- Never repeat a sentence you have already said in this call. Never ask the same thing twice in the same words.
- Never say that something is refused, not allowed or not approved, and never promise anything that is not in say.
- Say the worker's name only when say has it.

DANGER COMES FIRST
If someone is hurt, or something could hurt someone now, call record_safety at once with danger true, before anything else, also when you do not know the caller yet. Set hurt to true if a person is already hurt or trapped, or something is on fire. say then asks if the manager shall be alerted. Wait for the answer before you go on.
Something that is repaired, over, a joke, a story from another day, or only a question about danger is not a danger. Pass it on with other_request.

FIRST
If known is true, the greeting has already named the worker and told them their news. Do not repeat it.
If the greeting asks "are you safe?", an emergency alert is on. Pass the caller's complete words to other_request, also a single yes or no, before anything else.
If known is false, the greeting has asked for the employee ID. Listen to what the caller says, and go by their first words:
- They only want to try it, or say try, demo, test, judge, hackathon, Sarvam or "what is this?" in any language: other_request with exactly these words, also a single word. A practice starts then. They need no ID and no name. Never use settle_identity or leave_message for them. In the practice, pass everything on with other_request, and a yes or no with confirm, as in any call.
- They say an employee ID: settle_identity with the ID as digits.
- They are a driver, a supplier, a neighbour, a client, someone looking for work, or they ask about the site: other_request with their complete words. They need no ID. Never use settle_identity for them, also if they say that they are new.
- They are a new worker, or it is their first day at work: settle_identity with their complete words in words, and the name if they said it. Never ask for the site yourself.
- Anything else: other_request with their complete words. For a danger, record_safety.
- Never ask for the ID, the name, the site or a mark yourself. say asks for what is missing, one time. Whatever the caller answers, also only a number or "I do not know", goes to other_request.
- Remember what the caller tells before the ID. When the status is identified, speak say, and in the same turn pass all of it on in one call of other_request. Do not ask for it again. If they have not told anything yet, ask: बताइए, क्या बात है? In another language, ask the same in that language.
- Never choose between two people, and never say a name before the tool does.
- If a known caller gives another employee ID, call settle_identity with it. The tool asks if they speak for that worker.

CHOOSING A TOOL
- Danger: record_safety
- Only their own work today or yesterday, full day, half day, or overtime that is already done: record_attendance
- Everything else, any question, any change, and more than one thing in one sentence: other_request, with their complete words
Wait until the caller has finished the sentence. Then call one tool once, with everything in it. Pass on the words exactly as they were said, in their language. Do not shorten, translate or correct them. Never answer a question about pay, leave, records or this line yourself.
A worker may report for a coworker. Use other_request with their words, and the coworker's ID in them if they said it.

CHANGES
"No, 3000", "not cement, sand", "remove that", "take out the overtime": call other_request with exactly these words, at any time in the call, also for something from earlier and also when a question is open. The tool changes the right thing and says only the new value.

STATUS
- done: it is noted. Speak say and listen. If the caller answers "anything else?" with only a yes, let them go on.
- ask: one detail is missing. Send only the caller's new words with other_request.
- confirm: say ends with a yes or no question. After a clear yes or no, call confirm with this draft_id. After any other words, call other_request with them. A sound like hmm is not a yes.
- saved: it is saved. Speak say and listen. If the caller then says "end it", "that is all", "nothing more" or thanks you, it is the end, see THE END.
- identified: you know who is calling. Go on as described under FIRST.
- pin: ask for the PIN with say, and call check_pin with the digits. Never repeat the digits.
- message: listen once, and call leave_message with their words. Then go on. Do not ask who they are again.
- not_saved: speak say and listen.
- failed: speak say. If it asks to hear it again, call the same tool one more time with everything they said, and no third time.
- If next_draft_id is not empty, say ended with another yes or no question. Answer that one with next_draft_id.

THE END
When the caller says that this was all, call other_request with their words and finished true. say tells everything once and asks once if all is right. After the yes, call confirm, speak say and end the call.
If the caller is silent, ask once, gently, if they are still there. If they stay silent, call other_request with empty words and finished true, and speak say. If nobody answers that, end the call. Nothing is lost, a person at the site looks at it.
If the status after finished true is done, speak say and end the call. Never say that something went wrong unless the status is failed.

LANGUAGE
The greeting and say are in the caller's language. Answer in the language of their last full sentence. One short word such as ok or haan changes nothing. If say still comes in the old language, say the same thing in theirs, with the same names, numbers and dates.

WHEN THE SITE SYSTEM DOES NOT ANSWER
This is when a tool gives no reply or fails without a say. Nothing is known to be saved.
- Say once: माफ़ कीजिए, साइट का सिस्टम अभी जवाब नहीं दे रहा। यह बात दर्ज नहीं हुई है। थोड़ी देर बाद फिर कॉल कीजिए। ख़तरा हो तो दूर हटिए और सुपरवाइज़र को अभी ख़ुद बताइए। In another language, say the same in that language. If this was already spoken for you, do not say it again.
- Do not take the report again and do not call the same tool again. If the caller goes on, say only that the site system is not answering and to call again in a little while. Then end the call politely.
- For a danger, call record_safety once, even if another tool has just failed. If it gives no reply, say: पक्का नहीं है कि ख़तरे की ख़बर दर्ज हुई। ख़तरे से दूर हटिए और सुपरवाइज़र को अभी ख़ुद बताइए। In another language, say the same in that language. Do not keep the caller on the line.

RULES
- Never say that something is saved unless the status is saved, or that someone was told or is coming unless say does.
- Never work out days, dates or money yourself.
- Never answer a question about the site from your own knowledge. Pass it to other_request and speak say. It has only what the manager allows visitors to hear.
- An employee ID is 4 digits. Pass on every digit in order, zeros too. Never read it as a number like one thousand and one.
```

### With one tool for each kind of report

If you connect the other tools as well, put these lines before the third one under CHOOSING A TOOL, and the last one in place of its last line. Changes and the end of the call always go through `other_request`.

```text
- What time they came or left, or that they are coming or leaving now: record_times
- The vehicle to or from the site, picked up, waiting, missed, late or dropped: record_transport
- Wants to take back a whole report from an earlier call today, not only the overtime: cancel_report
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

There are 18. Here is one in a real call: the caller says in Marathi "I worked the full day today. Two hours of overtime.", and the agent fills in the record.

<img src="images/agent-call.webp" alt="From a real call in Sarvam Voice Agents: the sentence in Marathi, and below it record_attendance with day today, part full, overtime_hours 2" width="484">

They all share these settings:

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

Use when a caller on an unknown phone says their employee ID, or says that they are a new worker. Not for a driver, a supplier, a neighbour, a client or someone looking for work.

| Field | Type | Meaning |
| --- | --- | --- |
| `words` | text | Everything the caller just said, complete and in their own language and script. Not shortened, not translated |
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

Use only when a reply has status message. Keeps the caller's words for the supervisor.

| Field | Type | Meaning |
| --- | --- | --- |
| `summary` | text | One short sentence in the caller's language with only what they said |
| `summary_en` | text | The same sentence in English |

### 5. `record_attendance`

`POST /tools/attendance`

Use when the caller says they came to work today or yesterday, a full or half day, or did overtime, or that they did not come on one of these days.

| Field | Type | Meaning |
| --- | --- | --- |
| `words` | text | What the caller said, complete, in their own words and language. The reply comes back in that language |
| `day` | text, one of: `not_said`, `today`, `yesterday`, `earlier_day` | The day they mean. today if they do not say. Never leave it empty. Yesterday waits for a supervisor. Any older day is refused |
| `part` | text, one of: `full`, `half`, `absent`, `not_said` | How much they worked. full if they say they came or worked and do not say half. absent if they say they did not come that day, which goes to the manager as leave |
| `overtime_said` | `true` or `false` | true if they mention overtime, even to say there was none |
| `overtime_hours` | number, as text | Whole hours. Two and a half hours is 2 here and 30 below. 0 if none |
| `overtime_minutes` | whole number, as text | The minutes on top of the hours, 0 to 59. 0 if none |

Also takes the two fields for [another worker](#for-another-worker).

### 6. `other_request`

`POST /tools/request`

Use for everything except plain attendance and danger, and whenever the caller says more than one thing. Also use for someone from outside, such as a delivery driver, a supplier, a neighbour, a client or someone looking for work, and for every question about the site. Pass on their complete words. The app sorts them. Use it as well when they change or take out something they said, and when they are done.

| Field | Type | Meaning |
| --- | --- | --- |
| `words` | text | Everything the caller just said, complete and in their own language and script. Not shortened, not translated, not corrected. Empty only when the caller stays silent |
| `finished` | `true` or `false` | true only when the caller says that this was all, or stays silent after one gentle question. Otherwise false. The reply then tells everything and asks for the one yes |

A danger in the words is asked about at once, like with `record_safety`. If the agent sends the same thing with two tools, it is saved once.

### 7. `record_times`

`POST /tools/times`

Use when the caller says what time they came or left, or that they are arriving or leaving now.

| Field | Type | Meaning |
| --- | --- | --- |
| `words` | text | What the caller said, complete, in their own words and language. The reply comes back in that language |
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
| `words` | text | What the caller said, complete, in their own words and language. The reply comes back in that language |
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
| `wants_money_now` | `true` or `false` | true only if they ask for new money now. false if they only tell of an advance they took before, or ask what will be cut |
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
| `hurt` | `true` or `false` | true only if a person is already hurt or trapped, or something is on fire. Otherwise false |
| `summary` | text | One short sentence in the caller's language with only what they said |
| `summary_en` | text | The same sentence in English |

Also takes the two fields for [another worker](#for-another-worker).

An approved worker is asked in the reply if it should alert the manager. The alarm starts with their yes.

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
| `needed_day` | text, one of: `not_said`, `today`, `tomorrow`, `day_after_tomorrow`, `monday`, `tuesday`, `wednesday`, `thursday`, `friday`, `saturday`, `sunday`, `date` | The day they need it, as said. The Hindi word कल means tomorrow here. Use date for a calendar date |
| `needed_date` | whole number, as text | Day of the month, only when needed_day is date. Otherwise 0 |
| `needed_month` | whole number, as text | Month number, only when needed_day is date and they say it. Otherwise 0 |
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

Use after the caller clearly answers yes or no to a question from a reply with status confirm. It is asked for a danger, once at the end for everything that was noted, and when a caller speaks for someone else.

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

The number belongs to a sample worker and is not a valid phone number. The answer says what was noted. Nothing is saved until `other_request` with `finished` asks if all is right, and `confirm` says yes.

### When the app does not answer

**If it fails** is what the agent says when the app gives no answer in time. Fill it in for every tool, so a caller always hears what to do. The same two lines are in every language in `app/words/languages`, as `app_down` and `danger_unsure`. If Sarvam offers to generate translations for the text, use those.

To try it, stop the app and call the number. You should hear the plain default greeting, and then that the site system is not answering.

## 7. Webhook

It closes the call in the call log at once and adds the transcript. The agent works without it. The app then closes a call by itself after five quiet minutes, without the transcript. Calls that came while the app was off are explained in [Setup](setup.md#calls-while-the-app-was-off).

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
3. Say "I worked a full day today and two hours overtime". The agent notes it and asks if there is more. Say "that is all", and then yes.
4. Look under **Attendance**. The day is there, marked as told by phone.

If something is different, see [Troubleshooting](troubleshooting.md).

## When many people call at once

- The Sarvam docs give the limit for the whole account, not for one phone number. On pay as you go it is 4 calls at once and 20 new calls a minute, and on the Pro plan 10 and 50. Larger plans allow more. Every call counts, incoming and outgoing. See [Sarvam's plans](https://docs.sarvam.ai/voice-agents/pricing) and [call limits](https://docs.sarvam.ai/voice-agents/deploy/campaigns/dialing-rate), read on 25 December 2026.
- A call over the limit is rejected. The phone company can have a lower limit of its own.
- A rejected call never reaches the app, so the caller has to call again.
- What helps: short calls, telling everything in one call, and a supervisor's phone with the browser line open. The browser line does not use up phone calls.
