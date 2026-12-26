# The Android app

A small app for the few people who want one. Most workers need none: they call the line or use the browser. The app holds no rules of its own. It shows what the server says.

**I have tried it only on an emulator, with made-up people.** Not on a real phone yet, and not with a real voice. There is no iPhone app.

![Five screens of the app in front of a building site at sunset](images/app-wide.webp)

## The worker

| Speak | My requests | My pay |
| --- | --- | --- |
| <img src="images/app-talk.webp" alt="Three tickets with what the worker has just told" width="220"> | <img src="images/app-requests.webp" alt="An approved advance with the words of the manager" width="220"> | <img src="images/app-pay.webp" alt="The pay of the month and a dot for each day" width="220"> |

- **Adding the phone.** The manager opens the worker's page and presses **Add phone**. The worker opens the app, chooses "I am a worker" and scans the code. The code works once and for ten minutes. The manager can switch the phone off again on the same page.
- **Speak** starts a talk. The line greets the worker, tells any news and listens. Press and speak, up to 28 seconds at a time, or type. A recording without a voice in it is not sent.
- What was noted drops in as tickets, and one **Yes** saves it all. In a danger the whole screen turns red.
- **My requests** shows what was asked for, how far it is (sent, seen, answered), and the manager's reason or question in the worker's language. A button reads it out.
- **My pay** shows what was earned this month and what is still to pay, the days worked, overtime and advances. If the site uses PINs, it asks for the PIN first.
- Without internet the app says that this was **not** sent, and offers to send it again. It keeps nothing for later, so press it before closing the app. In danger, move away and tell the supervisor yourself.

The worker side speaks all ten Indian languages of the line and English.

## The manager

| Today | Requests | Roll-call |
| --- | --- | --- |
| <img src="images/app-today.webp" alt="Today with a danger on top" width="220"> | <img src="images/app-answer.webp" alt="One request with the worker's own words" width="220"> | <img src="images/app-roll-call.webp" alt="The answers of a roll-call, person by person" width="220"> |

- Sign in with the address of your console and the manager's password. The app has no address of its own.
- **Today** has the open dangers on top, who is present, and the numbers of the day.
- **Requests** shows one at a time. Approve, refuse or ask a question, or swipe right for yes and left for no. You have four seconds to undo it. Press the microphone to say a few words of your own, and read them before you send them.
- **Roll-call** shows who is safe, who needs help and who has not answered. It is started only on the console.
- **Call and tell the worker** is a button of its own after that. It works only if [calling back](call-back.md) is set up, and all its rules hold here too.

The buttons are in the language chosen on the first page. What the server writes itself, such as the reason why a call is not possible, is in English or Hindi. The app does not ring for a danger, so keep the console open for that.

## Safety

- The key of a phone is kept in Android's own safe storage. The server keeps only a hash of it.
- The released app talks only to a server with HTTPS.
- A worker's phone sees the records of that one worker and nothing of the manager.
- The app asks for the microphone and the camera, and for nothing else.
- Movement stops if the phone is set to remove animations.

## The demo

Choose **I am the manager**, type the address of a demo, leave the password empty and press **Sign in**. Then choose who to be: the manager or a made-up worker. The app opens a private copy of the demo and keeps nothing of it on the phone.

## Building it

How to run it, test it and sign it with your own key is in [mobile/README.md](../mobile/README.md).
