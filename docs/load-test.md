# Load test

How many calls and open consoles one copy of the app can take. The app and the callers ran on **one laptop**, so this shows where the app itself gets slow, and not what a server or the internet does.

- **No real models.** A stand-in answers for Sarvam and waits as long as the real ones took in the [Benchmarks](benchmarks.md). Sarvam's own limits for requests a minute are not part of this. They come much earlier: a phone line takes 4 calls at once on Sarvam's smallest plan, and 10 on the next one.
- **One call** is what a phone agent sends: who is calling, a day with overtime, some helmets, "that is all", and the yes. The yes is always sent twice at the same moment. Between them the caller listens and speaks for 6 to 12 seconds. In the morning rush nobody pauses.
- **An open console** asks for news every five seconds and opens another page now and then.
- The phone agent gives up on a tool after ten seconds, so later answers are counted.

## Results

<!-- short: written by evals/benchmarks.py -->

| Scene | Whole calls | Requests a second | Phone tool, middle | Slow | Later than 10 s | Console, slow | Errors | Most memory |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10 calls at once | 10 | 1.7 | 0.02 s | 1.4 s | 0 | 122 ms | 0 | 174 MB |
| 50 calls at once | 50 | 6.0 | 0.02 s | 1.1 s | 0 | 300 ms | 0 | 276 MB |
| 100 calls at once | 100 | 11.5 | 0.02 s | 1.3 s | 0 | 569 ms | 0 | 309 MB |
| 50 calls, 50 open consoles | 50 | 10.1 | 0.02 s | 1.3 s | 0 | 472 ms | 0 | 460 MB |
| Morning rush, 60 without pauses | 453 | 91.4 | 0.07 s | 1.3 s | 0 | 308 ms | 0 | 246 MB |
| Morning rush, 150 without pauses | 392 | 59.1 | 1.75 s | 4.5 s | 0 | 4131 ms | 0 | 306 MB |
| Morning rush, 300 without pauses | 342 | 33.9 | 4.97 s | 11.0 s | 259 | 10351 ms | 0 | 356 MB |

Records that got a yes: 2794. Lost: 0. Double: 0. Without a yes: 0.

<!-- short: end -->

The middle is so short because most requests need no model. The slow end is a request that carries words, and nearly all of that time is the wait for the models.

**Where it gets slow:** at about 90 requests a second, which is 60 people talking without any pause. With 150 the answers take seconds, and with 300 one in eight comes too late for the phone. Nothing was lost or saved twice even then.

## Without a break

25 calls at once and 10 open consoles for half an hour, to see if memory keeps growing or records go missing.

<!-- long: written by evals/benchmarks.py -->

| Scene | Whole calls | Requests a second | Phone tool, middle | Slow | Later than 10 s | Console, slow | Errors | Most memory |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Without a break | 1190 | 6.4 | 0.02 s | 1.2 s | 0 | 136 ms | 1 | 423 MB |

Records that got a yes: 2380. Lost: 0. Double: 0. Without a yes: 0.

<!-- long: end -->

Memory rose from 130 MB to about 285 MB in the first half and was at 261 MB at the end. One request of 11,773 lost its connection.

## What I changed after it

- **Every call has its own database connection** while it waits for the models. With 15 shared ones, 100 calls held each other up, and the console with them.
- **What the line says after a failure is looked up on the side**, so one failing call does not slow down the others.
- **Several things told in one breath are read at the same time.** With the real models, five things take 2.7 seconds and not 3.5.

## Run it again

```sh
uv run python -m evals.load               # free, about six minutes
uv run python -m evals.load --long 30     # free, half an hour
uv run python -m evals.benchmarks         # writes the tables above again
```
