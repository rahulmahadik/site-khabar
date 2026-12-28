# The phone app

Site Khabar in one app, for the worker and for the manager. It is a choice: a call or the browser does the same for a worker. The rules stay on the server, and the app shows what it says.

One app for Android and iPhone, from the same code. The Android app is [ready to download](#installing-it-on-android), the iPhone app is [built from the source](../mobile/README.md).

![Five screens of the app in front of a construction site at sunset](images/app-wide.webp)

## The worker

| Speak | My requests | My pay |
| --- | --- | --- |
| <img src="images/app-talk.webp" alt="Three tickets with what the worker has just told" width="220"> | <img src="images/app-requests.webp" alt="An approved advance with the words of the manager" width="220"> | <img src="images/app-pay.webp" alt="The pay of the month and a dot for each day" width="220"> |

- **Adding the phone.** The manager opens the worker's page and presses **Add phone**. The worker opens the app, taps the small code button under the two faces and scans the code. In an app you built yourself, **I am a worker** opens the camera. The code works once and for ten minutes. The manager can switch the phone off again on the same page.
- **Speak** starts a talk. The agent greets the worker, tells any news and listens. Press and speak, up to 28 seconds at a time, or type. A recording without a voice in it is not sent.
- What was noted drops in as tickets, and one **Yes** saves it all. In a danger the whole screen turns red.
- **My requests** shows what was asked for, how far it is (sent, seen, answered), and the manager's reason or question in the worker's language. A button reads it out.
- **My pay** shows what was earned this month and what is still to pay, the days worked, overtime and advances. If the site uses PINs, it asks for the PIN first.
- Without internet the app says that it was **not** sent, and keeps it as long as the app is open, also several things in the order you said them. Each tap on **Send again** sends one, so send them before closing the app. In danger, move away and tell the supervisor yourself.

The worker side speaks all 10 Indian languages and English.

## The manager

| Today | Requests | Roll-call |
| --- | --- | --- |
| <img src="images/app-today.webp" alt="Today with a danger first" width="220"> | <img src="images/app-answer.webp" alt="One request with the worker's own words" width="220"> | <img src="images/app-roll-call.webp" alt="The answers of a roll-call, person by person" width="220"> |

- Sign in with the address of your console and the manager's password. The [app to download](../README.md#phone-app) has the address of my demo filled in. Type your own over it.
- **Today** has the open dangers first, who is present, and the numbers of the day.
- **Requests** shows one at a time. Approve, refuse or ask a question, or swipe right for yes and left for no. You have four seconds to undo it. Press the microphone to say a few words of your own, and read them before you send them.
- **Call and tell the worker** is a button of its own after that. It works only if [calling back](call-back.md) is set up, and all its rules hold here too.
- **Roll-call** shows who is safe, who needs help and who has not answered. It is started only on the console.

The buttons are in the language chosen on the first page. What the server writes itself, such as the reason why a call is not possible, is in English or Hindi. The app does not ring for a danger, so keep the console open for that.

## Safety

- The key of a phone is kept in the safe storage of the phone. The server keeps only a hash of it.
- The app talks only to a server with HTTPS, unless it is a test build.
- The code of **Add phone** is read on the phone by Google's ML Kit, which can send Google figures about its own use. The picture stays on the phone.
- A worker's phone sees the records of that one worker and nothing of the manager.
- The app asks for the microphone and the camera, and for nothing else.
- Movement stops if the phone is set to remove animations.

## The demo

Tap **I am a worker**, and a worker of the demo who speaks the chosen language is there, ready to talk. For the manager, choose **I am the manager**, leave the password empty and press **Sign in**. There you can also choose any other worker. The app opens a private copy of the demo and keeps nothing of it on the phone. If you built the app yourself, choose **I am the manager** and type the address of a demo first.

## Installing it on Android

[Download the app](https://github.com/rahulmahadik/site-khabar/releases/latest/download/site-khabar.apk), open the file and allow your browser to install it. Google Play Protect may ask too. The checksum is beside the file in the [release](https://github.com/rahulmahadik/site-khabar/releases/latest).

## Building it

How to run it, test it and sign it with your own key is in [mobile/README.md](../mobile/README.md).
