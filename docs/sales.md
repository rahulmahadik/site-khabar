# Sales

For the people who sell the flats of a project. Someone asks about a flat in their own language, and the sales person finds it under **Sales**: who, which flat, what budget, and when they want to come.

## Fill in the facts sheet

Open **Sales** and press **Fill it in**. The manager writes the name and the place, the price from for each flat, the planned possession month and the RERA number. The agent tells buyers only what stands there.

## Talk as a buyer

1. Press **Talk as a buyer**, choose the language and enter the buyer's phone number.
2. Speak. The agent asks for the flat, the budget, the area, the day of the visit, the name, and how they heard about the project. Someone can say it all in one sentence.
3. Ask back at any time: the price, the flats, the possession date, the RERA number, the place.
4. The agent reads everything back. It is saved after a yes. After a no, nothing is kept.

## What the agent does not do

- It never promises a price, a discount or a date. It says "starts from" and "planned", and that the sales person decides.
- It does not know what is not on the facts sheet. It says so, and the question stands with the enquiry as **Please answer when you call**.
- It does not book the visit. The sales person calls, agrees the time and books it.
- It does not listen for a danger on the site. Use the workers' line for that.

## Answer an enquiry

Open it, press the number to call, and choose **Called** or **Closed**. Managers and supervisors see enquiries. Guests do not.

## Book a visit and ask how it was

1. Agree the day and time with the buyer, enter it under **Book the visit** and press **Book**. The visit stands under **Visits** on the Sales page. The app sends no message to the buyer.
2. When they came, choose **Visited**.
3. Press **Ask the buyer** and hand over the phone or computer. The buyer says in their own language how it was. The agent says in one sentence what it understood, and asks if that is right.
4. It then asks if others may read it, with the first name. Without a clear yes it stays private.

Under **After the visit** you see the buyer's own words, the short summary, if they are happy, and what to improve.

A review comes on the public page only if the buyer agreed **and** the manager pressed **Show it publicly**. **Take it down** hides it again. The page opens with the same code as the feedback poster. Read a review before you show it: the buyer may have said something private.

## On the phone

Buyers can also call, with a Sarvam Voice Agent of its own. It is built and tested without a real call. It has one tool, `POST /tools/sales`, with the same secret as the [workers' agent](phone-agent.md).

| Field | What it holds |
| --- | --- |
| `interaction_id` | The ID of the call |
| `phone` | The caller's number |
| `language_name` | The language of the call, such as `Hindi` |
| `project` | The name of the project. Only needed with more than one site |
| `words` | Everything the buyer just said, word for word. Empty at the start of the call |

The answer has `say`, which the agent speaks word for word, and `status`: `ask` to go on, `done` to end the call, `failed` if something is missing.

## What is kept

- An enquiry stays until it is closed and older than the time chosen under **Settings**.
- What a buyer said after the visit goes together with their enquiry.
- A talk that never came to a yes is removed when the next talk starts, one day later at the earliest.
