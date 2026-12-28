# The Khabar

The supervisor does not put off asking, the worker does not put off telling, and the office does not put off writing it down.

Khabar means news. The page **The Khabar** is the news of one site for one day, on one page and in about a minute when it is read aloud. It is for the manager and the supervisor. Today comes first, and the days before are one tap away.

## What it says

In this order, and only what there is: dangers, what is still waiting, what is done, what is not finished, what is stuck and why, what else was told about the work, who needs help or material, who did not answer, and one line about who came. A danger that is still open always comes first, whenever it was told. If somebody told of it again, both are read. A call to everybody in an emergency stands there too, with how many are safe, need help or have not answered. As long as the calls go on it stays in the news of today, also after midnight. An alert that was only tried out comes last. A danger that was closed in Issues or marked as handled is called settled, on the day it was told and on the day it was settled.

Each heading says how many there are. A part with more than three lines begins with that number in one sentence. The page shows the first 50 lines of a part, and all dangers.

## Where each line comes from

Plain code puts the lines together from the records: the [work round](work-round.md), the plan, the reports, the daily report, the stock and the attendance. No model writes or changes a line.

Tap a line to see its source: the words of the person in their own language, the meaning beside them, the time, and how it was told. A line without words says so, for example "Counted from the records. Nobody said this." Work is called done by the worker only if the worker said it, and the supervisor can check it on the site. A tick by the supervisor is shown as that, and work that was opened again says so. Silent people are named, but nobody who is on leave or has left. What somebody told from another phone says that it needs a check.

Phone numbers and PINs are covered with dots in every line and every source, on the page and in the sound. A PIN is any number of four digits or more in the same sentence as a word for PIN, in all eleven languages. An amount in such a sentence is covered too.

Words without a translation are shown as they were said, and the line says so.

The page shows the records as they are now. A danger of last week that was closed today stands there as settled. To approve something, follow the line to its own page.

## Still waiting

Work on a site is rarely refused, it is put off. This part shows what was put off, since when and who it waits for. What waits longest comes first, whoever it is about. The days are counted from the saved date, in the time of the site. Nobody is ranked.

| What waits | Counted from | Next step |
| --- | --- | --- |
| A request for an advance, leave or material, or a wish | The day it was asked. If the manager asked back, it is the day of the question, and the line says if the worker has not heard it yet | **Answer the request**, for the manager. A supervisor reads that it waits for the manager |
| An issue of an earlier day that nobody has started on | The day it was told or opened again, or the day the manager asked back | **Open in Issues** |
| A task that the worker called half done, stuck or not started on an earlier day | The first of these days | **Ask again** if the work round can still call about it today, else **Open in the plan** |
| Reports that a person has to check | The oldest of them | **Check it** |

A task that moved to another day keeps its first date. It goes away when it is done, when it is taken off the plan, or when the worker has left. The page looks back 14 days for such tasks and says so if there are older ones. If the worker has told about the task again today, it stands with the answers of today, with the days it has been open. If its task was then moved to another day, it stands here. Silence is not counted as put off: whoever did not answer is named above.

## Listening

Tap **Listen to the news**. Only then is it spoken, in the language of the page, English or Hindi. At most 12 lines and 130 words are read. If there is more, the last sentence says how many more lines stand on the page. Dangers that did not fit are counted in a sentence of their own, and so are the urgent things of the daily report. A line that cannot be heard any more, because the news has changed, is left out. A danger is never left out like this: if its sound fails, the page says so beside it and in the sound, and the news goes on.

Each line is its own sound and is kept in memory, so the same words are paid for only once until the app starts again. Without a Sarvam key it stays silent, and everything can be read on the page. In the public demo the app speaks the news of the sample site by itself, a week of it, for at most 15 rupees a day, and keeps it in files, so everybody hears it, also when the free tries of the day are used up ([`news_sound.py`](../app/news_sound.py)).

## In the demo

Tap **See it work** and go through the day: the evening is this news, with your own answer in it. Or tap **Answer as a worker**, answer, and then **See the news of today**: your own answer stands first in its part, marked with "You, as" and the name.
