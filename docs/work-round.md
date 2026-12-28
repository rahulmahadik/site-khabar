# The work round

The supervisor says once who does what. The voice agent tells each worker by phone, and calls once more in the afternoon to ask how far it is. The page **Work round** shows the answers of the day: done, half done, stuck, not started, no answer.

**Calls are off by default. Make one trial call to your own phone, then switch them on.** The list and giving work by speaking need no calls.

## Giving work

Say or type it in one go, in any of the eleven languages: "Ramesh plasters the third floor, Sunita carries cement." The agent repeats every name and task, says which old task would be replaced, and saves only after a yes. If a name fits two workers or nobody, or a number is not clear, it asks. More than 200 signs for one worker is too long, and it says so. If Sarvam does not answer, type the work into the **Plan** as always.

## How the calls go

The agent calls one worker after the other, until 9 in the evening. A call that has not gone out by then is dropped, and the next day starts with its own tasks.

- The first call tells the task, the second asks how far it is. If nobody picked up the first time, the second does both. There is never a third call about the same task. A changed task is a new one, also when only a sign of its text changes.
- **Call now** on the list starts the first call. In the afternoon, at the time in the settings, everyone with an open task is asked by itself, one after the other.
- On a number that belongs to one worker only, the agent asks "Am I speaking with Ramesh?" A clear yes is enough to hear the task and to say how far it is. No ID and no PIN are needed.
- After a no, or if somebody else picked up, it does not say a word about the work. It says that it will call again, and ends the call. After the second and last call it asks them to tell the worker to call the site line.
- If two workers share the number, or a yes comes with another name, it asks for the employee ID first, and the PIN if the site uses PINs.
- **Done** means that the worker said so clearly, in this call or in a call of their own, and the supervisor can check it on the site. A bare yes, "almost" or silence is never done. If it sounds like done right after the task was told, the agent asks once more. What stays unclear is shown as **To check**, with their words. A tick by the supervisor is shown as that.
- If material is missing, has not come or is still on the way, the agent offers to ask the manager for it, and does so only after a yes. It is then in The Khabar under **Still waiting**. What this worker already waits for is not asked again: the agent says that the request is with the manager and waits for a yes. If the manager approved it in the last three days and it has only not come yet, the worker hears that.
- After "yes, fifty bags" the request is for 50 bags, and the agent says so. The amount counts only if a single number above one stands right before a unit such as bags or kilos, and nothing else was said that could change it. What else a worker says is kept in their words.
- A danger goes first, as in every call, also before it is clear who picked up.
- **"Do not call me"** ends the call and every later one about work or answers. A worker says it in a call that the agent makes. The list and the worker's page show it, and safety alerts still ring. A worker can also tell the manager at any time: taking the tick off the worker's page ends every call, the safety alerts too. Only the manager can switch calls on again, after asking the worker. "Not now, call me in the evening" does not end the calls.

It keeps the rules of [calling a worker back](call-back.md): only workers who agreed, from 7 in the morning to 9 at night, one call at a time, emergencies first, the same limit for the day and the same test list. Whoever is on leave is not asked.

## Switch it on

Set up [emergency calls](emergency-calls.md) and [calling back](call-back.md) first. The phone agent needs nothing new. Then in `.env`:

| Setting | What to put there |
| --- | --- |
| `WORK_ROUND` | `on`. With anything else nobody is called about work |
| `WORK_ROUND_AT` | When the afternoon calls begin, `16:00` if left out |
| `CALL_BACKS_A_DAY` | Shared with the calls back. Without it 20 tries a day, which is enough for ten workers with two calls each |

In the demo no phone rings. Tap **Answer as the worker** and answer with a ready sentence or your own words.
