# Where else this could work

**These are ideas. None of them is built or tested.** Site Khabar is built and tested for construction sites only.

The steps would stay the same. Someone speaks, it is noted, one yes at the end saves what counts, it goes to the right person, and everyone hears the news.

## Field repair

| Place | What someone says | What happens next |
| --- | --- | --- |
| 1. Internet and cable providers | "The line is cut where they are digging the road" | The field team gets a call, and customers who ring hear that it is already known |
| 2. Electricity | "A wire is down near the school" | Danger goes first: the caller is told to stay away, and asked if the control room should be alerted |
| 3. Water supply | "No water in our lane since morning" | Calls from one lane become one problem, and it stays open until the water is back |
| 4. Roads and drains | "The drain outside the market is blocked" | It goes to the team for that area, and the caller hears when it is closed |
| 5. Lift, AC and machine repair | "The lift in the second building has stopped" | It asks which building and what broke, and the manager picks who goes |

## Food and farms

| Place | What someone says | What happens next |
| --- | --- | --- |
| 6. Milk collection and distributors | "I gave twelve litres, and yesterday nobody came to collect" | The litres are noted and saved after a yes, and the missed pickup goes to the route manager |
| 7. Farms and tea gardens | "I came today and picked twenty kilos" | The day and the weight are saved after a yes, and the supervisor sees who came |
| 8. Fishing and market groups | "Our boat is back, all four of us" | The group sees who is still out, and everyone hears the weather notice |

## Factories and transport

| Place | What someone says | What happens next |
| --- | --- | --- |
| 9. Factories | "The cover on the press is loose" | Danger goes first, and one yes alerts the shift supervisor |
| 10. Mines and quarries | "Stones are falling near the east side" | Danger goes first: the caller is told to move away and tell the people nearby |
| 11. Warehouses and delivery | "Three boxes came broken" | It is noted against the delivery, and the store manager answers |
| 12. Bus and truck fleets | "The bus has broken down, I will be an hour late" | The depot sees it, and can send another bus or driver |

## People and places

| Place | What someone says | What happens next |
| --- | --- | --- |
| 13. Schools | "I cannot come tomorrow" or "The bus is late" | The office finds another teacher, and parents hear a late bus or a holiday in their language |
| 14. Hospital support staff | "The trolley on the second floor is broken" or "I need someone for my night shift" | It goes to the ward manager. It never gives medical advice |
| 15. Housing societies | "The pump is not working" | Repeat calls become one problem, and residents hear when it is fixed |
| 16. Security and cleaning teams | "Nobody has come to take over from me" | The supervisor sees the empty post and sends someone |
| 17. Hotels, events and wedding crews | "We are ten chairs short in the hall" | It goes to the person in charge of that hall, and stays open until it is done |

## Public notices

| Place | What someone says | What happens next |
| --- | --- | --- |
| 18. Village and city offices | "Water will come from six to eight tomorrow" | People who have registered hear it in their language. The same way fits health camps and flood warnings |

## What would change

| Part | Only a change of words | Needs new code |
| --- | --- | --- |
| **Topics** | In [`construction.toml`](../app/words/construction.toml): the name of the place, what each topic we have means, its label, whether it goes to the supervisor or the manager, and whether it needs an answer | A new topic, such as litres of milk: what to ask, what to read back, where to save it, and the phone agent's tool. Also anyone to send it to besides a supervisor or a manager |
| **Words** | The words to listen for and the danger words. The spoken lines in ten languages, which say "site" and "supervisor" | A few instructions to the models and some page texts name a construction site, and those are in the code |
| **People** | The names, phones, languages and jobs, typed on the Workers page | Other kinds of people, such as customers, parents or residents. The app knows workers, supervisors, a manager and visitors |
| **Pages** | Nothing | There is no setting to hide a page, such as wages or stock. The safety gear list is also in the code |
| **Calls to a field team** | Nothing | Today a person starts the emergency alert, for all approved workers of a site. Calling one team about one report is not built |

What could stay as it is: knowing the caller, noting and changing by voice, the one yes, danger first, joining repeat reports, announcements, reports to check and the change log.

## Calling people

- Call only people who agreed to be called.
- Say at the start that it is an AI.
- Make it easy to stop the calls.
- Follow the calling rules of the place.

Automatic calls to a field team are the same idea as the [emergency alert](emergency-calls.md), which has not been tried on real phones yet. This is not for political campaign calls.
