# API

What a phone agent calls while a worker is speaking, the results that Sarvam sends back, and one check if the app is running. The pages of the console are not part of it.

This page is written by `uv run python -m app.api_docs`. The console shows the same under `/api-docs`, in the demo without a sign in, and the schema for other programs under `/api-docs/openapi.json`. [Connect a phone agent](phone-agent.md) shows how to set the tools up in Sarvam.

- Every field may be missing, empty or sent as text, such as "true" or "2.0". An empty one counts as not said, and anything unclear is asked about again.
- No day, sum, leave or material counts before the caller's yes. What has no yes, or comes from someone the agent does not know, waits for a person to check it.
- The same request sent twice does not make two records.
- If the app itself fails during a call, the answer is still 200, with the status failed and a line to say. It never claims that something was saved.

Except where it says otherwise, a request needs `Authorization: Bearer <AGENT_SECRET>`.

## The answer of a tool

| Field | What it is |
| --- | --- |
| `status` | What happened |
| `say` | What the agent reads to the caller, in the caller's language |
| `draft_id` | The open question, if there is one |
| `next_draft_id` | The next open question, if the same reply asks one more thing |

| Status | What it means |
| --- | --- |
| `ask` | say asks for something that is missing or unclear |
| `confirm` | say ends with a question that needs a yes or no. Send the answer to /tools/confirm with this draft_id |
| `done` | Noted or answered. Nothing is open |
| `saved` | Saved |
| `not_saved` | Nothing was saved |
| `identified` | The agent knows now who is calling |
| `pin` | say asks for the PIN |
| `message` | The agent cannot tell who is calling, and asks for a message. Send it to /tools/message |
| `failed` | The app could not do it. say tells the caller so |

## A call begins

### Start the call

`POST /tools/caller`

Says who is calling, what to greet them with, and their language. Call it before the first word.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |

```json
{
  "interaction_id": "call-1",
  "phone": "+910000000001",
  "language_name": "Hindi"
}
```

Answer:

```json
{
  "known": true,
  "verified": true,
  "employee_id": "1001",
  "name": "Ramesh Yadav",
  "site": "Neem Tower",
  "language": "hi-IN",
  "language_name": "Hindi",
  "first_language": "Hindi",
  "attendance_today": false,
  "draft_id": "",
  "greeting": "नमस्ते Ramesh Yadav जी"
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

### Find out who is calling

`POST /tools/identity`

For a phone that is not known. Takes an employee ID, or the words and name of someone new. A driver or a client who comes this way is still taken as a visitor.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `words` | string | What the caller said, complete and in their own language |
| `name` | string | The caller's name, as they said it |
| `name_en` | string | The same name in English letters |
| `site` | string | The site they work at |
| `employee_id` | string | The number on their worker card |

```json
{
  "interaction_id": "call-2",
  "phone": "+910000000099",
  "language_name": "Hindi",
  "employee_id": "1001"
}
```

Answer:

```json
{
  "status": "identified",
  "say": "धन्यवाद Ramesh Yadav। सुपरवाइज़र इसे एक बार देख लेंगे।",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

### Check a PIN

`POST /tools/pin`

Checks a worker's PIN on another phone, if the site uses PINs. After a wrong one it asks again, and stops after a few.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `pin` | string | The digits of the PIN |

```json
{
  "interaction_id": "call-2",
  "phone": "+910000000099",
  "pin": "0000"
}
```

Answer:

```json
{
  "status": "identified",
  "say": "पिन सही है। …",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

### Keep a message

`POST /tools/message`

Keeps the caller's words when the agent cannot tell who they are. A supervisor finds out later.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `for_employee_id` | string | Only if the caller speaks for another worker: that worker's ID |
| `for_another_worker` | boolean | The caller speaks for someone else |
| `summary` | string | What it is about, in the caller's language |
| `summary_en` | string | The same in English |

```json
{
  "interaction_id": "call-2",
  "phone": "+910000000099",
  "summary": "गेट के पास पानी भरा है",
  "summary_en": "Water near the gate"
}
```

Answer:

```json
{
  "status": "saved",
  "say": "ठीक है, सुपरवाइज़र के लिए लिख लिया। धन्यवाद। अपना ख़याल रखिए।",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

## What a worker tells

### Anything, in the caller's own words

`POST /tools/request`

The main one. The app sorts the words itself, also when they hold several things or change something noted before. With finished it reads everything back and asks for the one yes. When only words for the manager were noted, it passes them on without a question, unless the caller takes them back.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `words` | string | What the caller said, complete and in their own language |
| `finished` | boolean | The caller says that this was all |

```json
{
  "interaction_id": "call-1",
  "phone": "+910000000001",
  "language_name": "Hindi",
  "words": "आज पूरा दिन काम किया और दो हेलमेट चाहिए"
}
```

Answer:

```json
{
  "status": "done",
  "say": "ठीक है, मैंने लिख लिया: आज पूरा दिन; दो हेलमेट। और कुछ बताना है?",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

### Attendance and overtime

`POST /tools/attendance`

Notes a full or half day, with overtime.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `for_employee_id` | string | Only if the caller speaks for another worker: that worker's ID |
| `for_another_worker` | boolean | The caller speaks for someone else |
| `words` | string | What the caller said, complete and in their own language |
| `day` | `not_said` or `today` or `yesterday` or `earlier_day` | Which day it is about |
| `part` | `full` or `half` or `absent` or `not_said` | A full or a half day, or absent for a day they did not come. That goes to the manager as leave |
| `overtime_said` | boolean | The caller spoke about overtime |
| `overtime_hours` | number | Hours of overtime. 2.5 is two and a half hours |
| `overtime_minutes` | integer | Minutes of overtime, beside the hours |

```json
{
  "interaction_id": "call-1",
  "phone": "+910000000001",
  "day": "today",
  "part": "full",
  "overtime_said": true,
  "overtime_hours": 2
}
```

Answer:

```json
{
  "status": "done",
  "say": "ठीक है, मैंने लिख लिया: आज पूरा दिन, ओवरटाइम 2 घंटे। और कुछ बताना है?",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

### When they came and left

`POST /tools/times`

Notes the times as the worker says them. The app works out late, early and the hours.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `for_employee_id` | string | Only if the caller speaks for another worker: that worker's ID |
| `for_another_worker` | boolean | The caller speaks for someone else |
| `words` | string | What the caller said, complete and in their own language |
| `day` | `not_said` or `today` or `yesterday` or `earlier_day` | Which day it is about |
| `came` | string | When they came, as they said it |
| `came_part` | `not_said` or `morning` or `afternoon` or `evening` or `night` | The part of the day for that |
| `left` | string | When they left, as they said it |
| `left_part` | `not_said` or `morning` or `afternoon` or `evening` or `night` | The part of the day for that |

```json
{
  "interaction_id": "call-1",
  "phone": "+910000000001",
  "day": "today",
  "came": "8:30",
  "came_part": "morning"
}
```

Answer:

```json
{
  "status": "done",
  "say": "…",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

### The ride

`POST /tools/transport`

Notes the ride to or from the site: picked up, waiting, missed, late or dropped.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `for_employee_id` | string | Only if the caller speaks for another worker: that worker's ID |
| `for_another_worker` | boolean | The caller speaks for someone else |
| `words` | string | What the caller said, complete and in their own language |
| `way` | `not_said` or `to_site` or `from_site` | To the site or back from it |
| `status` | `not_said` or `picked_up` or `waiting` or `missed` or `late` or `dropped` | What happened with the ride |
| `at` | string | The time, as they said it |
| `at_part` | `not_said` or `morning` or `afternoon` or `evening` or `night` | The part of the day for that |

```json
{
  "interaction_id": "call-1",
  "phone": "+910000000001",
  "way": "to_site",
  "status": "missed"
}
```

Answer:

```json
{
  "status": "done",
  "say": "…",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

### A safety report

`POST /tools/safety`

For a danger, an approved worker is asked at once, and the yes starts the alarm on the console. From anyone else a person at the site has to confirm it.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `for_employee_id` | string | Only if the caller speaks for another worker: that worker's ID |
| `for_another_worker` | boolean | The caller speaks for someone else |
| `summary` | string | What it is about, in the caller's language |
| `summary_en` | string | The same in English |
| `danger` | boolean | Someone could get hurt. Taken as yes unless it is a clear no |
| `hurt` | boolean | Someone is hurt or trapped now, or there is a fire |

```json
{
  "interaction_id": "call-1",
  "phone": "+910000000001",
  "summary": "चौथी मंज़िल की रेलिंग टूटी है",
  "summary_en": "The railing on the fourth floor is broken",
  "danger": true
}
```

Answer:

```json
{
  "status": "confirm",
  "say": "चौथी मंज़िल की रेलिंग टूटी है। अभी मैनेजर को अलर्ट भेज दूँ?",
  "draft_id": "9a41",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

### Tools and gear

`POST /tools/equipment`

Notes a tool that is broken or missing, or gear that is needed.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `for_employee_id` | string | Only if the caller speaks for another worker: that worker's ID |
| `for_another_worker` | boolean | The caller speaks for someone else |
| `summary` | string | What it is about, in the caller's language |
| `summary_en` | string | The same in English |
| `item` | string | The tool or gear, in English |
| `name_said` | string | The same thing in the caller's word |
| `count` | integer | How many |

```json
{
  "interaction_id": "call-1",
  "phone": "+910000000001",
  "item": "helmet",
  "name_said": "हेलमेट",
  "count": 2,
  "summary": "दो हेलमेट चाहिए",
  "summary_en": "Needs two helmets"
}
```

Answer:

```json
{
  "status": "done",
  "say": "…",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

### How the work goes

`POST /tools/work-update`

Notes progress, or what holds the work up.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `for_employee_id` | string | Only if the caller speaks for another worker: that worker's ID |
| `for_another_worker` | boolean | The caller speaks for someone else |
| `summary` | string | What it is about, in the caller's language |
| `summary_en` | string | The same in English |
| `blocked` | boolean | The work cannot go on. Taken as yes unless it is a clear no |
| `finished_task` | boolean | The task they were given for today is finished |

```json
{
  "interaction_id": "call-1",
  "phone": "+910000000001",
  "summary": "तीसरी मंज़िल का प्लास्टर पूरा हुआ",
  "summary_en": "Plaster on the third floor is done",
  "blocked": false
}
```

Answer:

```json
{
  "status": "done",
  "say": "…",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

## What a worker asks for

### Ask for an advance

`POST /tools/advance`

Notes a request for money. The manager decides, and the worker hears the answer at their next call.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `for_employee_id` | string | Only if the caller speaks for another worker: that worker's ID |
| `for_another_worker` | boolean | The caller speaks for someone else |
| `summary` | string | What it is about, in the caller's language |
| `summary_en` | string | The same in English |
| `wants_money_now` | boolean | They ask for money. No means that they only speak of an earlier advance |
| `amount_rupees` | integer | The amount in whole rupees |

```json
{
  "interaction_id": "call-1",
  "phone": "+910000000001",
  "amount_rupees": 3000,
  "summary": "तीन हज़ार एडवांस चाहिए",
  "summary_en": "Needs an advance of 3000"
}
```

Answer:

```json
{
  "status": "done",
  "say": "…",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

### Ask for leave

`POST /tools/leave`

Notes a request for leave. One named day counts as one day.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `for_employee_id` | string | Only if the caller speaks for another worker: that worker's ID |
| `for_another_worker` | boolean | The caller speaks for someone else |
| `summary` | string | What it is about, in the caller's language |
| `summary_en` | string | The same in English |
| `first_day` | `not_said` or `today` or `tomorrow` or `day_after_tomorrow` or `monday` or `tuesday` or `wednesday` or `thursday` or `friday` or `saturday` or `sunday` or `date` | The first day of leave |
| `first_date` | integer | Its day of the month, if they said a date |
| `first_month` | integer | Its month as a number |
| `last_day` | `not_said` or `today` or `tomorrow` or `day_after_tomorrow` or `monday` or `tuesday` or `wednesday` or `thursday` or `friday` or `saturday` or `sunday` or `date` | The last day of leave |
| `last_date` | integer | Its day of the month, if they said a date |
| `last_month` | integer | Its month as a number |
| `number_of_days` | integer | How many days of leave |

```json
{
  "interaction_id": "call-1",
  "phone": "+910000000001",
  "first_day": "tomorrow",
  "number_of_days": 1,
  "summary": "कल छुट्टी चाहिए",
  "summary_en": "Leave tomorrow"
}
```

Answer:

```json
{
  "status": "done",
  "say": "…",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

### Ask for material

`POST /tools/material`

Notes material that is needed on the site.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `for_employee_id` | string | Only if the caller speaks for another worker: that worker's ID |
| `for_another_worker` | boolean | The caller speaks for someone else |
| `summary` | string | What it is about, in the caller's language |
| `summary_en` | string | The same in English |
| `material` | string | The material, in English |
| `name_said` | string | The same thing in the caller's word |
| `quantity` | number | How much |
| `unit` | string | The unit in English, such as bags |
| `unit_said` | string | The unit in the caller's word |
| `needed_day` | `not_said` or `today` or `tomorrow` or `day_after_tomorrow` or `monday` or `tuesday` or `wednesday` or `thursday` or `friday` or `saturday` or `sunday` or `date` | The day it is needed |
| `needed_date` | integer | Its day of the month, if they said a date |
| `needed_month` | integer | Its month as a number |

```json
{
  "interaction_id": "call-1",
  "phone": "+910000000001",
  "material": "Cement",
  "name_said": "सीमेंट",
  "quantity": 10,
  "unit": "bags",
  "unit_said": "बोरी",
  "summary": "दस बोरी सीमेंट चाहिए",
  "summary_en": "Needs ten bags of cement"
}
```

Answer:

```json
{
  "status": "done",
  "say": "…",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

### Ask about wages

`POST /tools/wages`

Tells what is earned and still to pay. Only to the worker's own phone.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `for_employee_id` | string | Only if the caller speaks for another worker: that worker's ID |
| `for_another_worker` | boolean | The caller speaks for someone else |
| `summary` | string | What it is about, in the caller's language |
| `summary_en` | string | The same in English |

```json
{
  "interaction_id": "call-1",
  "phone": "+910000000001"
}
```

Answer:

```json
{
  "status": "done",
  "say": "…",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

### Today's task

`POST /tools/todays-work`

Tells the worker's task for today from the plan.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |

```json
{
  "interaction_id": "call-1",
  "phone": "+910000000001"
}
```

Answer:

```json
{
  "status": "done",
  "say": "…",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

## Yes, no and take back

### Take something back

`POST /tools/cancel`

Takes back something the caller reported today. What is settled already goes to a supervisor.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `what` | `not_said` or `attendance` or `times` or `transport` or `advance` or `leave` or `material` or `equipment` or `work_update` or `safety` or `wages` | What to take back |

```json
{
  "interaction_id": "call-1",
  "phone": "+910000000001",
  "what": "advance"
}
```

Answer:

```json
{
  "status": "done",
  "say": "…",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

### The yes or no

`POST /tools/confirm`

Answers the question that is open: a danger, everything that was noted, or whether the caller speaks for someone else. Sent again, it gives the first answer again.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `draft_id` | string | The question that is answered, from the last reply |
| `answer` | `yes` or `no` | The answer, or empty if it was not clear |

```json
{
  "interaction_id": "call-1",
  "phone": "+910000000001",
  "draft_id": "9a41",
  "answer": "yes"
}
```

Answer:

```json
{
  "status": "saved",
  "say": "अलर्ट मैनेजर की स्क्रीन पर पहुँच गया। …",
  "draft_id": "9a41",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

## Emergency calls

### Are you safe?

`POST /tools/alert-answer`

What the worker answered on an emergency call. The app judges the words itself. Nobody counts as safe without a clear yes.

| Field | Type | What it is |
| --- | --- | --- |
| `emergency_call_id` | string | The id that came with the emergency call |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `answer` | `safe` or `needs_help` | The answer, or empty if it was not clear |
| `words` | string | What the caller said, complete and in their own language |

```json
{
  "emergency_call_id": "e-17",
  "language_name": "Hindi",
  "words": "हाँ, मैं बाहर हूँ"
}
```

Answer:

```json
{
  "status": "saved",
  "say": "दर्ज हो गया कि आप सुरक्षित हैं।",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **404:** There is no such call
- **503:** The secret is not set in .env, so the endpoint is off

## Calling back

### What they said on a call back

`POST /tools/call-back-answer`

Everything the person says on a call that tells the manager's answer, or on a call of the work round. The app first checks who is on the line: with a clear yes on the worker's own number, or with the employee ID, and the PIN if the worker has one. Only then the answer or the task is in the reply to say.

| Field | Type | What it is |
| --- | --- | --- |
| `call_back_id` | string | The number that came with the call back. In a call of the work round it begins with T |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `words` | string | What the caller said, complete and in their own language |

```json
{
  "call_back_id": "17",
  "language_name": "Hindi",
  "words": "1001"
}
```

Answer:

```json
{
  "status": "done",
  "say": "आपका 2000 रुपये का एडवांस मंज़ूर हो गया है।",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **404:** There is no such call
- **503:** The secret is not set in .env, so the endpoint is off

## Sales

### What a buyer said

`POST /tools/sales`

Everything a buyer says who enquires about a flat. The app answers from the facts sheet and saves the enquiry after a yes. Without words it gives the greeting.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id` | string | The id of the call. The same id always means the same call |
| `phone` | string | The caller's number, with country code. A worker is found by it |
| `language_name` | string | The language that the caller speaks now, in English, such as Hindi |
| `project` | string | The name of the project. Only needed with more than one site |
| `words` | string | Everything the buyer just said, word for word |

```json
{
  "interaction_id": "call-9",
  "phone": "+910000000081",
  "language_name": "Hindi",
  "project": "Neem Tower",
  "words": "2 BHK का दाम क्या है?"
}
```

Answer:

```json
{
  "status": "ask",
  "say": "2 BHK का दाम 62 लाख रुपये से शुरू है। सही दाम सेल्स वाले बताएँगे। आपको कौन सा फ़्लैट चाहिए?",
  "draft_id": "",
  "next_draft_id": ""
}
```

- **401:** The secret is wrong or missing
- **503:** The secret is not set in .env, so the endpoint is off

## Results from Sarvam

### A call has ended

`POST /hooks/call-end`

The transcript and length of a finished call. Needs the signature of Sarvam beside the secret, and it may not be older than five minutes.

| Field | Type | What it is |
| --- | --- | --- |
| `interaction_id`, needed | string | The id of the call. The same id always means the same call |
| `user_phone_number`, needed | string | The caller's number |
| `duration` | number | How long the call took, in seconds |
| `end_datetime` | string | When it ended, with the time zone |
| `interaction_transcript` | array | What was said, line by line |

```json
{
  "interaction_id": "call-1",
  "user_phone_number": "+910000000001",
  "duration": 64,
  "end_datetime": "2026-12-26T09:30:00+05:30",
  "interaction_transcript": [
    {
      "role": "user",
      "indic_text": "बस, इतना ही",
      "en_text": "That is all"
    }
  ]
}
```

Answer:

```json
{
  "ok": true
}
```

- **401:** The secret or the signature is wrong, or the signature is too old
- **422:** The result cannot be read
- **503:** The secret is not set in .env, so the endpoint is off

### An emergency call has ended

`POST /hooks/alert-call`

Whether the call was answered, and what was said if it broke off. It needs no secret, but the random key of that one call.

| Field | Type | What it is |
| --- | --- | --- |
| `attempt_id`, needed | string | The id of this try to call |
| `status` | string | How the call ended |
| `webhook_config`, needed | object | Sent back as it was given with the call. Its metadata holds emergency_call_id or call_back_id and the random key of that call, proof |
| `interaction_transcript` | object | What was said, line by line |

```json
{
  "attempt_id": "a-3",
  "status": "completed",
  "webhook_config": {
    "metadata": {
      "emergency_call_id": "e-17",
      "proof": "the random key of this call"
    }
  }
}
```

Answer:

```json
{
  "ok": true
}
```

- **401:** The key is not the one of this call
- **422:** The result cannot be read

### A call back has ended

`POST /hooks/call-back`

How one call back or one call of the work round ended: connected, no_answer, busy or failed. It needs no secret, but the random key of that one call. The transcript is not read.

| Field | Type | What it is |
| --- | --- | --- |
| `attempt_id`, needed | string | The id of this try to call |
| `status` | string | How the call ended |
| `webhook_config`, needed | object | Sent back as it was given with the call. Its metadata holds emergency_call_id or call_back_id and the random key of that call, proof |

```json
{
  "attempt_id": "a-4",
  "status": "no_answer",
  "webhook_config": {
    "metadata": {
      "call_back_id": 17,
      "proof": "the random key of this call"
    }
  }
}
```

Answer:

```json
{
  "ok": true
}
```

- **401:** The key is not the one of this call
- **422:** The result cannot be read

## Is it running?

### Health

`GET /health`

200 if records can be saved, and 503 if not. It says nothing about the site, so it needs no secret.

Answer:

```json
{
  "records": "ok",
  "sarvam": "ok"
}
```
