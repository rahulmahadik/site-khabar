# Sales

For the people who sell the flats of a project. A buyer enquires about a flat in their own language, and the sales team finds the enquiry under **Sales**: who, which flat, what budget, and the day they prefer for a site visit.

## Fill in the facts sheet

Open **Sales** and press **Fill it in**. The manager writes the name and the place, the starting price of each flat, the planned possession month and the RERA number. The agent tells buyers only what stands there.

## Talk as a buyer

1. Press **Talk as a buyer**, choose the language and enter the buyer's phone number. In the demo the talk starts at once, with a sample number and in the language of the pages. The language can be changed inside the talk.
2. Speak. The agent asks for the flat, the budget, the area, the day of the site visit, the name, and how they heard about the project. Someone can say it all in one sentence.
3. Ask back at any time: the price, the flats, the possession date, the RERA number, the place.
4. The agent reads everything back. It is saved after a yes. After a no, nothing is kept.

## What stays with your team

- **Prices, discounts, dates and bookings** are decided by your sales team. The agent promises none of them. It answers from the facts sheet, and says "starts from" and "planned".
- **A question that the facts sheet does not answer** stands with the enquiry as **Please answer when you call**, and the agent tells the buyer so.
- **The site visit:** the sales person calls, agrees the time and books it.
- **A danger on the site** belongs on the workers' line. This talk is about flats and raises no alarm.

## Answer an enquiry

Open it, press the number to call, and choose **Called** or **Closed**. Managers and supervisors see enquiries. Guests do not.

## Book a site visit and ask how it was

1. Agree the day and time with the buyer, enter it under **Book a site visit** and press **Book**. It stands under **Site visits** on the Sales page. The app sends no message to the buyer.
2. When they came, choose **Site visit done**.
3. Press **Ask the buyer** and hand over the phone or computer. The buyer says in their own language how it was. The agent says in one sentence what it understood, and asks if that is right.
4. It then asks if others may read it, with the first name. Without a clear yes it stays private.

Under **After the site visit** you see the buyer's own words, the short summary, if they are happy, and what to improve. That is always in the buyer's own words. If they name nothing, the agent asks once: What should we do better? If they still name nothing, it stays empty.

A review comes on the public page only if the buyer agreed **and** the manager pressed **Show it publicly**. **Take it down** hides it again. The page opens with the same code as the feedback poster. Read a review before you show it: the buyer may have said something private.

## Partners

1. The manager presses **Add a partner**: name, phone number, language, and the commission in percent. In the demo the numbers are samples, for the partner and for the buyer.
2. Open the partner and press **Register a buyer**. The partner says the buyer's name, number and flat. The agent reads it back, number by number, and asks if the buyer agrees.
3. After a yes the buyer is registered, with the day and time. If the number was there before, the agent says since when. The first one stays, also if the buyer had asked alone.
4. When the flat is sold, open the buyer and enter the agreed price under **Did they book the flat?**. The commission is worked out from the percentage of that day.

The Sales page shows buyers, site visits, bookings and the commission due for each partner. Only managers see money. The app pays nothing: press **Mark as paid** after you paid. Two people with different numbers are two buyers for the app, also if they are one family.

## Read a buyer's documents

1. Open the buyer and press **Read a document**. Choose PAN card, Aadhaar card or address proof, and a photo or PDF.
2. Tell the buyer first: the picture goes to Sarvam to be read, we delete our copy after reading, and we cannot delete it at Sarvam. Then tick that they agree. Without the tick nothing is sent.
3. Sarvam Document AI reads the name, the number and the address. Fields it was not sure about are marked.
4. Compare every field with the document and press **Everything is right**.

- **It reads the document. It does not check with the government if the document is real.**
- Of an Aadhaar number only the last four digits are saved, also when someone types all twelve. A PAN is saved in full.
- Our copy exists only while it is being sent and is never saved. How long Sarvam keeps the picture is for Sarvam to say, so check there.
- **Delete** removes what was read. It also goes together with the enquiry.
- The demo reads only three sample documents that I made myself. Nobody can send a real one there.

## Advertisements

1. The manager presses **Add an advertisement**: name, company, place, language, days and cost. It gets a code of three digits.
2. A buyer who says radio, board, newspaper, poster, loudspeaker, Facebook or Instagram, in any of the languages, counts as coming from an advertisement. With one campaign it counts for that one, unless the buyer named another kind. With more, the agent asks once which one it was, and the buyer says the name, the kind or the code. Then the enquiry and the site visit count for that advertisement, and you see the cost of one enquiry.
3. Under **Write a text**, choose the languages. Sarvam 105B writes a short text from the facts sheet, Mayura translates it, and Bulbul reads it aloud.
4. Every text is a draft until the manager presses **Approve**. When the facts sheet changes, every text has to be approved again.

- The RERA number and the code are added by the app to every text. Without a RERA number no text is written.
- A text with a number that is not on the facts sheet, or with words such as "best" or "guaranteed", is thrown away.
- A translation can turn a price into another one. When its numbers differ from the English text, it cannot be approved. It can also lose the word "from", so read it.
- The app publishes nothing and sends nothing to a radio or a company. Ask someone who speaks the language to read the text, and check the advertising rules of your state.
- A buyer who cannot say which advertisement it was is not counted for any of them.

## On the phone

Buyers can also call, with a Sarvam Voice Agent of its own. Try it with your own phone first. It has one tool, `POST /tools/sales`, with the same secret as the [workers' agent](phone-agent.md).

| Field | What it holds |
| --- | --- |
| `interaction_id` | The ID of the call |
| `phone` | The caller's number |
| `language_name` | The language of the call, such as `Hindi` |
| `project` | The name of the project. Only needed with more than one site |
| `words` | Everything the buyer just said, word for word. Empty at the start of the call |

A caller whose number belongs to a partner can register a buyer in the same call.

The answer has `say`, which the agent speaks word for word, and `status`: `ask` to go on, `done` to end the call, `failed` if something is missing.

## What is kept

- An enquiry stays until it is closed and older than the time chosen under **Settings**.
- When a closed enquiry is removed, the app no longer knows that this buyer was registered.
- What a buyer said after the site visit goes together with their enquiry.
- A talk that never came to a yes is removed when the next talk starts, one day later at the earliest.
