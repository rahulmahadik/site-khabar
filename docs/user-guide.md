# User guide

Site Khabar is the multilingual voice AI agent for construction companies. This guide is for the site manager, the supervisor and the worker. Every name, number and record in the pictures is sample data.

- [Site manager](#site-manager)
- [Supervisor](#supervisor)
- [Worker](#worker)
- [मज़दूर के लिए](#मज़दूर-के-लिए)

All pages can be read in English or Hindi. Use the language button in the side menu, or under **More** on a phone.

![The Today page in Hindi](images/hindi.webp)

What a worker said shows in the language you read, with their own words below it. A translation is made the first time a page needs it, and is there a few seconds later.

**Find anything.** Press `/`, or Ctrl+K (Cmd+K on a Mac), on any page and start typing. Results come as you type. Use the arrow keys and Enter to open one, and Escape to close.

![Search results for "railing", grouped by type](images/search.webp)

### On a smartphone

| Talk to the agent | Today | Attendance in Hindi, dark |
| --- | --- | --- |
| ![A call on a phone, with one big microphone button](images/phone-call.webp) | ![The Today page on a phone](images/phone-today.webp) | ![Attendance on a phone, in Hindi and dark](images/phone-attendance.webp) |

- **Talk to the agent.** Tap the big button and speak, then tap again to stop. It is amber when it is your turn, red while it listens, and spins while it works. The small button on its left says the last answer again.
- **Unknown number** lets you choose the language of the first words. The choice is kept in that browser.
- **If the microphone is blocked**, the page says how to allow it.
- **Call from this phone** shows under **Talk to the agent** only when the site's own number is filled in under **Settings**.
- **Put it on the home screen.** Open the browser's menu and choose **Install** or **Add to Home Screen**. It needs an HTTPS address.
- **Without internet** the page says so. Nothing is kept on the phone to be sent later, so send it again when the internet is back.

**The menu** folds down to icons with the button at its top, and stays that way until you open it. The numbers in it, such as those on **To check**, **Requests** and **Issues**, are what is waiting.

## Site manager

### Start with Today

![The Today page with a danger report, four counts and a chart](images/today.webp)

From top to bottom: dangers, reports that need checking, today's counts, and what is waiting for someone. Until the day is over, a count says "so far" next to yesterday's number.

**Today** and **To check** renew themselves every few seconds. A danger also shows at the top of whichever page is open:

| What it says | What it means | What to do |
| --- | --- | --- |
| Being checked with the worker | The agent is asking the worker right now. No sound | Wait a moment |
| Possible accident, being checked | Someone may be hurt or trapped, or there is a fire. With a sound | Go there or ring, do not wait |
| New danger report | The worker said yes. Red, with a sound | Deal with it, then choose **Mark as handled** |
| Could not be confirmed, please check now | No clear answer, or the call ended | Ring the worker or look, then choose **Confirm danger** or **False alarm** |

If the worker says that it was a mistake, it goes away by itself. A danger that is marked as handled stays on **Today**, in **Issues** and in **The Khabar** as "handled, repair still open", until you choose **Close** in **Issues**. **Issues** keeps how each one ended, and the weekly report counts the false ones. Under **Settings** you can turn the sound off, or allow a notification that shows over other windows. Both work only while a page is open in a browser. After you close a danger, and after approving or refusing, **Undo** is there for 20 seconds in case it was a mistake. It is refused if someone changed the record since.

![A new danger shows on whichever page is open](images/danger-alert.webp)

**If something is down**, a yellow message at the top of every page says what still works. Fill in attendance by hand under **Attendance** until it goes away by itself. What was saved before is safe.

### Ask Site Khabar

![An answer under Ask Site Khabar, with what it looked at](images/ask.webp)

Choose **Ask** on Today, or open **Help**. Type or speak a question in any of the languages, or tap a ready one:

- Who has not come today?
- What is waiting for me?
- Is there enough cement?
- How do I add a worker?

It looks into the records or the guides and answers in the language of the question. Under each answer stands what it looked at, with a link. Look at the page named under the answer before you act. It cannot change, approve, order or call. It tells you the page where you can.

It is not given the names of your workers, so for "who" it gives the number, and the app adds the names from your own records below.

### Answer requests

![A request for an advance with buttons to approve or refuse](images/requests.webp)

Advances, leave and material wait here. Only the manager can approve or refuse. The worker hears the answer at the start of their next call. After you hand over an advance, choose **Mark as paid**, and it is taken off what the site owes them. Approving a change to an advance that is already paid does not change the payment, so correct that yourself.

**Add a reason or ask** opens one request. Write a reason with your answer, or ask the worker a question, such as "How much do you need this week?". This calls nobody. Then **Call and tell the worker** lets the voice agent ring them, if calling back is set up. About material or tools it first asks if it speaks with the worker. About an advance, leave or pay it asks for the employee ID, before it says a word about the answer. The page shows what they will hear, how the call went and what they answered. If the call does not reach them, they hear it on their next call. You can change the answer until they have heard it. The same link is on some reports under **To check**. [Calling a worker back](call-back.md) has all the rules.

### Ask suppliers

This works in the demo only. It has sample suppliers and demo calls, and no phone rings.

1. On a request for material, press **Ask suppliers** and tick one to three.
2. Read the answers side by side: stock, price, day, delivery charge and the sum of both. The page names the cheapest and the fastest. **Condition** is something the supplier wants first, such as an advance. The agent never promises or pays it.
3. Press **Pick this one**, read it once more and press **Yes, order it**. The agent calls again and asks for a clear yes.
4. **Ordered** stands there only after that yes. Until then it is **Waiting for the supplier**, and you can pick them again or pick someone else.
5. The worker hears on the next call that it is ordered. When it comes, read its delivery note under **Stock**. It is compared with the order, and what is different is shown.

**Answer as this supplier** lets you answer the call in your own words.

### Answer enquiries from buyers

To see what a buyer hears, open **Sales** and press **Talk as a buyer**.

Each line under **Sales** is an enquiry: the buyer, the flat, the budget and the preferred site visit. Open it, call them and press **Called**. A question the agent could not answer stands there too. More in [Sales](sales.md).

### Check wages

![The wage sheet for one month](images/wages.webp)

Wages come from the attendance register, at the wage of that day. A raise does not change days that are already marked. Only a day you correct after a raise gets the new wage. **Payslip** opens one worker's month, ready to print. **Download CSV** gives the whole sheet. There is no tax, provident fund or other deduction, so a payslip here is a record and not a legal document.

![A payslip](images/payslip.webp)

To record money you paid, open the worker under **Workers** and use **Record a payment**.

### Add people and sites

Open **Workers** and choose **Add worker**. Type the name, the phone number, the language and the daily wage, then choose **Save**. The app gives the next free employee ID by itself.

Workers can also register by calling. A worker who registered by voice is **Waiting for approval**. Until the manager chooses **Approve**, everything they tell goes to **To check** and counts nowhere. **Refuse** takes them off the list.

**Phone numbers can be from any country.** Type +, then the country code, then the number. Spaces, dashes and brackets are fine, and so is 00 in place of +. A 10 digit number without a country code is taken as Indian. The number is how the agent knows who is calling, and the language you choose is the one it speaks with them. The phone line speaks the 10 Indian languages and English.

Each worker gets a 4 digit employee ID that is unique on the site. It is printed on the payslip. Tell them the number, because the agent asks for it when they call from another phone.

If workers often call from another phone, turn on worker PINs under **Settings**. Then set a 4 digit PIN on each worker's page and tell it to them in person. PINs are off by default, and attendance and money still wait for your check.

Fill in when work starts and ends under **Settings**, and the app shows who came late or left early. If work ends after midnight, the whole shift counts for the day it began. Add the length of the break, and it is taken off the time on site for anyone who was there more than five hours. This never changes pay. A site has one set of work hours, and changing them also changes what is shown as late on past days. Without them, a night shift is not recognised, and what is told after midnight counts for the new day.

**Old records** under **Settings** removes old calls, checked reports, closed issues, closed visitor entries and enquiries, daily reports, summaries, plans, rides, announcements and emergency alerts after the time you choose. It is off until you choose one, and what it removes cannot be brought back.

Under **Settings** you can also change the site name and the pay day, and add another site. Each site has its own workers and records. All sites share one clock.

### Give supervisors a login

Open **Settings**, then **Manage logins**. Add each supervisor by name and choose one site or every site. The password is shown once, so write it down or hand it over then. They sign in with their name and that password, and their name shows on what they approve and change.

- A supervisor can change the password to one of their own under **Settings**, then **Change password**. That signs them out everywhere else.
- **New password** replaces a forgotten one. The old one stops working.
- **Turn off** signs them out at once. **Turn on** gives them a new password.
- The manager and the guest each have one shared password.
- Set `MANAGER_NAME` in `.env` to show your own name too.

### When someone leaves

Open the worker and choose **Mark as left**. They are no longer counted, planned for or called. Their history and what they are owed stay. If they come back, choose **They came back**. If they ask you to, **Remove their details** takes away their name, phone and words for good.

With more than one site, **Move to another site** is in the same place. Their days, wages and reports go with them, and no longer show on the old site. If their employee ID is already used there, they get a new one, so tell them the number.

### Read the morning summary

![The morning summary with the facts behind it](images/summary.webp)

It is written after six each morning from yesterday's records. Read it, or hear it in English or any of the workers' languages. Code counts the facts below it and puts the text together from them.

### Hear the news of the site

Open **The Khabar** in the evening and tap **Listen to the news**. It tells you in about a minute what is still waiting, what got done, what is stuck and why, who needs help or material and who did not answer. Open dangers come first. What waits for your yes says for how many days, with a button to the page where you answer. Tap a line to see the words it comes from, or go from there to the page where you can act. Supervisors see it too. [More about it](khabar.md).

### Print

**Weekly report** puts the week on one page. Every safety issue also has an **Incident report**, with space to fill in the cause and the action by hand.

![The weekly report](images/weekly.webp)

## Supervisor

### Check who sent it

![Reports from phones that do not belong to the worker](images/review.webp)

A report lands under **To check** when it came from a phone that is not the worker's own, when one worker reported for another, when the caller is new, when a worker tells yesterday's attendance or times a day late, or when a worker changes the overtime of a day that is already marked. The labels say what to look at, such as "The register says full day". Nothing here counts until you approve it.

**Danger to confirm** is at the top of this page. A danger from someone who is not an approved worker starts no alarm and no call. It waits here, with a yellow line on **Today**. Go and look, or send someone. **Confirm danger** then makes it a real danger with the alarm, the call to the manager and an open issue. **Not real** closes it with your reason. What one phone number said is one item, however many times it called.

"The app was not answering during this call" means that these are only the worker's words. Ask the worker, then fill it in yourself.

### Stop a number that is a nuisance

The manager can choose **block this number** on a call, or next to a report or a danger under **To check**. The caller then hears one short line, and nothing else they say is saved. A danger is still taken and waits to be confirmed. If it is a worker's own number, the page asks again first. A hidden number cannot be blocked. **Settings** lists the blocked numbers and has **Unblock**. Both steps are written under **Changes**.

A number that belongs to no approved worker can call 10 times a day. After that the agent asks the caller to speak to the supervisor. Change this under **Settings**. If you have more than one site, the highest limit counts, because the agent does not know yet which site a new caller means.

### Visitors

![What a driver, a neighbour and a client told](images/visitors.webp)

A delivery driver, a supplier, a neighbour or a client can use the same line without an ID. It asks for their name or company and what they want to say. A mark from 1 to 5 is up to them. It says this once and keeps it after a yes.

**Visitors** shows it with their own words and the translation. Complaints and marks of 1 or 2 start under **To follow up**. **Make it an issue** and **Note the delivery** are one tap each, and nothing else changes attendance, wages, stock or issues. A noted delivery is listed on the **Stock** page as a reminder, so add the material there yourself. The manager can delete an entry with its words.

![The poster with a square code, in English, Hindi and Tamil](images/poster.webp)

**What visitors may hear.** Under **Settings**, the manager writes up to six short texts: what the site is, the address or a landmark, the gate and timings, whom to ask for, how to deliver, and how to ask for work. The agent reads out only these words, in the caller's language. Any other question is noted under **Visitors**, and the agent offers that you call back. It never calls a visitor itself, so **Today** shows who is waiting for a call.

**Someone who only wants to try it** says "try", "demo", "I am a judge" or "what is this?", in any of the languages. A practice of about a minute starts at once, without an ID or a name. They tell a day, change it, ask for an advance and say yes. Then they hear how the news of the evening would tell it, and that nothing was saved. Whoever is silent or unsure gets a sentence to say. It goes into no attendance, pay, report or **Today**. The words stay in the call log like those of every call. If they tell of a danger, it is on the console at once like any other, and the agent asks if it is real. Only a clear no takes it away again. After the practice they can hear more or leave a message.

**Someone new on their first day** only says so and gives their name. With one site they are not asked for it. The agent tells them that they are waiting for approval and that the supervisor will tell them where to work, and **Today** shows that a new worker is waiting.

**A poster for the gate.** Under **Settings**, type the number of your phone line if you have one, choose a third language and press **Make the poster**. The square code opens a short feedback page in the phone's browser, in 10 Indian languages and English, without a sign in. What is sent there also lands under **Visitors**. Open the console with its public address before you print, because the code holds that address. **Close the feedback page** makes printed posters stop working, and the next poster gets a new code.

### Attendance

![The week, one row for each worker](images/attendance.webp)

Workers fill this in by speaking. Choose a day to correct it. A worker can still tell yesterday's attendance in a call, and it waits under **To check**. Older days can only be changed here. On a site that works by day, what is told after midnight counts for the new day, so whoever worked late says "yesterday".

Below the week, **Transport and times** shows what workers told about their ride and when they came and left on the chosen day. The small print says when they told it. Choose a day in the week to correct the times. Times never change the day, the overtime or the pay. If someone should be paid less or more for a day, change the day itself.

![Who came late, left early or missed the vehicle](images/times.webp)

Rides that are late, missed or still awaited show on **Today** until the worker says something newer. Nobody is called or sent a message about them.

### Plan the work

![One line of work for each worker](images/plan.webp)

Write the task and the place in English. It is translated when you save. A worker who asks "what is my work today" hears it in their own language, and can say when it is finished.

### Speak the daily report

![Saved daily reports](images/reports.webp)

Choose **Speak a report** and talk for up to 2 minutes: what was done, where, how many people came, and what is stuck. Check what was written, then save. Only what you said gets a line. If something fits into no line, the page shows it, so you can say it again in other words. To correct something, speak again before saving. A new number replaces the old one, so say the total.

### Announce something

Open **Announcements**, then **New announcement**. Speak for up to 2 minutes in English or any of the 10 Indian languages, or type it.

1. Read your words and each translation. Correct any line. If you change the message itself, it is translated again for you to check.
2. Choose the whole site or some workers, and the last day it should play.
3. Choose **Confirm and announce**, or **Cancel**. Nothing is saved before that.

Each worker hears it once, in their own language, at the start of their next call. Nobody is called for it. **Who has heard it** lists the names. It counts as heard when it plays, because the agent cannot tell if someone was listening. A message for chosen workers is told only on their own phone, and guests do not see it.

**In your own voice.** After it is announced, choose **Use my own voice** under the announcement, tap the button and read the sentence on the page, with its code. It is off unless you do this, and only for your own voice. You need your own login for it. The recording is used once and not kept by this app. Listen to each language on the same page, and choose **Delete this voice** to go back to the usual one. It is deleted by itself when the announcement stops. Workers hear it on the browser line. On the phone line they hear the usual voice. The code and the words cannot prove whose voice it is, so the change log keeps who agreed.

### Issues, stock and gear

![Two issues, one reported by two workers](images/issues.webp)

![Materials with what is left and what is low](images/stock.webp)

- **Issues** stay listed until someone closes them. Several workers reporting one problem make one issue. Two small things of the same kind in one sentence are sometimes kept as one report.
- **Stock** can be filled in by hand or from a photo of the delivery note. You check every row before it is added.
- **Safety gear** shows who has what, and who is still without.
- **Closed issues** are told to the worker who raised them, once, at the start of their next call. The agent also asks them to say so if it is not really solved.
- **A caller the agent cannot understand** three times in a row can leave a message. It waits in To check, where you choose what it is about.

### Emergency alert

Write the message once and check it in every language before anyone is called. Each worker is asked one thing: are you safe? The page fills by itself and shows who needs help first, then whose answer was not clear and who did not answer, and who is safe at the end, with their own words and the floor if they named it. Nobody counts as safe without a clear yes. Whoever missed the call can ring the agent and answer there.

![The roll-call of a sample site, where whoever needs help comes first](images/roll-call.webp)

Those marked present today are called first. Whoever has not said that they are safe is called once more. **Stop the alert** stops everyone still waiting. Calls go out only when calling is set up. [Emergency calls](emergency-calls.md) explains the setup and how to try it with only your own number.

## Worker

Site Khabar is a voice AI agent that listens and answers aloud. You need no app and no reading. If your site has a phone line, call its number. A keypad phone is enough for that. You can also speak in the browser on the site's smartphone or computer.

The agent greets you by name if it knows your phone, with good morning, good afternoon or good evening in your language.

1. Say what you want in your own language. For example: "I worked a full day today and two hours overtime".
2. The agent says in a few words what it noted, and asks if there is more. Go on, or say what is wrong, such as "no, 3000". You can change something from earlier too.
3. When you are done, say "that is all". The agent reads everything back once. Say **yes**, and it is saved. No day, money, leave or material is saved without your yes. If you only asked the agent to tell the manager something, it goes on when you say that there is nothing else. Changed your mind? Say "do not tell the manager", and nothing is sent.

### One call, word for word

| | In Hindi | In English |
| --- | --- | --- |
| Worker | आज पूरा दिन काम किया और दो घंटे ओवरटाइम | Worked the full day today, and two hours of overtime |
| Agent | ठीक है, मैंने लिख लिया: आज पूरा दिन, ओवरटाइम 2 घंटे। और कुछ बताना है? | Okay, I have noted full day today, overtime 2 hours. Anything else? |
| Worker | दो हज़ार एडवांस चाहिए | I need an advance of two thousand |
| Agent | अच्छा जी, मैंने लिख लिया: 2000 रुपये का एडवांस। और क्या लिखूँ? | Alright, I have noted an advance of 2000 rupees. What else shall I note? |
| Worker | नहीं, तीन हज़ार | No, three thousand |
| Agent | जी, अब यह लिखा है: 3000 रुपये का एडवांस। और कोई बात? | Got it, now it is an advance of 3000 rupees. Is there more? |
| Worker | बस, इतना ही | That is all |
| Agent | आज पूरा दिन, ओवरटाइम 2 घंटे; 3000 रुपये का एडवांस। सब सही है? | Full day today, overtime 2 hours; an advance of 3000 rupees. Is everything right? |
| Worker | हाँ | Yes |

Days, money, leave and material are saved after one yes at the end. A message only for the manager is passed on when the worker says that this was all, and not if they take it back. If the call breaks off before the yes, the notes wait for a person and nothing is lost.

**A danger does not wait for the end.** The agent asks at once: "The railing on the third floor is broken. Shall I send the alert to the manager now?" If someone is hurt, it first says: call 112 now. The agent does not call for help itself. The manager's screen shows calmly that it is being checked, and the yes makes it a red alarm. Without a clear answer it goes to the top as "please check now".

### What you can say

This works in the browser and on the phone line.

| You can say | What happens |
| --- | --- |
| I came to work today, full day or half day | Your attendance is saved. If you forgot yesterday, say so and the supervisor checks it |
| I came at half past eight, or I am leaving now | Your time is noted. It does not change your pay |
| The vehicle has not come, I missed it, or it picked me up | The site sees who is still waiting |
| How much money is due to me? | You hear your days, what you earned and what is left |
| I need an advance of 2,000 rupees | The manager gets the request |
| I need leave from tomorrow for three days | The manager gets the request |
| The railing on the third floor is broken | The agent asks at once if it should alert the manager. Your yes sends the alert. Say "by mistake" to take it back |
| I need a helmet, or we are out of cement | It is noted for the site |
| What is my work today? | You hear your task and place |
| No, half day | The agent changes it and says only the new value |
| Not cement, sand, or remove that | What was noted is changed or taken out, also something from earlier in the call |
| Make my advance 1,000, or cancel my leave | What you asked for today is changed or cancelled after your yes |
| The wall I told you about is on the third floor, not the second | The agent reads the old and the new, and changes the report after your yes |
| My work is finished | Your task is marked as done after your yes |
| Please ask the manager to raise my pay, or the food is not good | The manager gets it under Requests, in your own words, and you hear the answer on your next call |
| Wait a moment, or say that again | The agent waits, or says its last words once more |
| What can you do? | You hear a few examples. Say "tell me more" for the rest |
| Was my leave approved? Is my attendance marked? What did I report today? | You hear what is on record, only on your own phone |

You can change or cancel what you reported yourself today. If you ask for another advance or more of the same material, the agent first asks whether to change the first one. Say no, and it offers the new one as a separate request. If it is already approved or paid, or it is about safety, it waits in To check, and nothing changes until someone approves it. The old value stays in the change log. A new detail about a danger is added to it.

If the agent does not understand you, it asks one short question about what it heard. If that does not help, it offers to pass your words to the manager. Unclear words are never saved without your yes.

If the call drops or goes quiet before your last yes, nothing is lost. What you told waits for the supervisor, who checks it.

If the agent says that the site system is not answering, nothing is saved. Call again in a little while. If someone is in danger, do not wait for the agent: move away and tell the supervisor now.

If the site closes a problem you raised, you hear it at the start of your next call. If it is not really solved, say so.

If you call from someone else's phone, the agent asks for your employee ID. Say it one digit at a time. The agent reads your name back, so say so if it is not you. What you say is saved, but the supervisor checks it first. Money is never told on another person's phone.

**If someone is in danger, move away and tell the people near you first. For an emergency, call 112.**

![What a worker told, noted in one call](images/call-read-back.webp)

![After one yes, everything is saved](images/call-saved.webp)

## मज़दूर के लिए

साइट ख़बर एक वॉइस एआई एजेंट है, जो आपकी बात सुनता है और बोलकर जवाब देता है। कोई ऐप नहीं चाहिए और पढ़ना ज़रूरी नहीं है। आपकी साइट की फ़ोन लाइन हो तो उसके नंबर पर कॉल कीजिए। साइट के फ़ोन या कंप्यूटर के ब्राउज़र में भी बोल सकते हैं।

एजेंट आपका फ़ोन पहचानता है तो आपका नाम लेकर नमस्ते कहता है, और सुबह सुप्रभात भी।

1. अपनी भाषा में अपनी बात बोलिए। जैसे: "आज पूरा दिन काम किया और दो घंटे ओवरटाइम"।
2. एजेंट थोड़े शब्दों में बताएगा कि क्या लिखा, और पूछेगा कि और कुछ है क्या। आगे बोलिए, या ग़लती हो तो बताइए, जैसे "नहीं, तीन हज़ार"। पहले बताई बात भी बदल सकते हैं।
3. बात पूरी हो जाए तो "बस, इतना ही" बोलिए। एजेंट सब कुछ एक बार सुनाएगा। **हाँ** बोलिए और सब दर्ज हो जाएगा। हाज़िरी, पैसा, छुट्टी या सामान आपके हाँ के बिना सेव नहीं होता। सिर्फ़ मैनेजर तक कोई बात पहुँचानी हो, तो "और कुछ नहीं" बोलते ही वह चली जाती है। मन बदल जाए तो "मैनेजर को मत बताओ" बोलिए, फिर कुछ नहीं भेजा जाता।

एजेंट को बात समझ न आए तो वह एक छोटा सवाल पूछता है। फिर भी न समझे तो पूछता है कि क्या आपकी बात ऐसे ही मैनेजर तक पहुँचा दे।

आज अपनी बताई बात आप बोलकर बदल या रद्द कर सकते हैं। जो मंज़ूर हो चुकी है या जिसका पैसा मिल चुका है, उसे पहले सुपरवाइज़र जाँचेगा।

आख़िरी हाँ से पहले कॉल कट जाए तो भी आपकी बात खोती नहीं। वह सुपरवाइज़र के पास रहती है, जो उसे देखकर पक्की करते हैं।

एजेंट कहे कि साइट का सिस्टम जवाब नहीं दे रहा, तो कुछ दर्ज नहीं हुआ है। थोड़ी देर बाद फिर कॉल कीजिए। ख़तरा हो तो एजेंट का इंतज़ार मत कीजिए: दूर हटिए और सुपरवाइज़र को अभी बताइए।

साइट वाले आपकी बताई समस्या निपटा दें, तो अगली कॉल की शुरुआत में आप यह सुनेंगे। सच में न निपटी हो तो बताइए।

नीचे लिखी हर बात ब्राउज़र में होती है और फ़ोन लाइन से जुड़ी है।

| आप बोल सकते हैं | क्या होगा |
| --- | --- |
| आज काम पर आया, पूरा दिन या आधा दिन | आपकी हाज़िरी दर्ज होगी। बीते कल की भूल गए हों तो बताइए, सुपरवाइज़र जाँच करेगा |
| साढ़े आठ बजे आया, या अब निकल रहा हूँ | आपका समय लिखा जाएगा। इससे मज़दूरी नहीं बदलती |
| गाड़ी नहीं आई, छूट गई, या मिल गई | साइट को दिखेगा कि कौन इंतज़ार में है |
| मेरे कितने पैसे बाक़ी हैं? | आप अपने दिन, कमाई और बाक़ी पैसे सुनेंगे |
| मुझे दो हज़ार रुपये एडवांस चाहिए | अर्ज़ी मैनेजर के पास जाएगी |
| मैनेजर से बोलो पगार बढ़ा दें, या खाना ठीक नहीं है | आपकी बात आपके ही शब्दों में मैनेजर के पास जाएगी, और जवाब अगली कॉल में सुनेंगे |
| कल से तीन दिन की छुट्टी चाहिए | अर्ज़ी मैनेजर के पास जाएगी |
| तीसरी मंज़िल की रेलिंग टूटी है | एजेंट तुरंत पूछेगा कि मैनेजर को अलर्ट भेज दूँ? हाँ बोलिए तो अलर्ट जाएगा। ग़लती से बोला हो तो बता दीजिए |
| हेलमेट चाहिए, या सीमेंट ख़त्म है | साइट के लिए दर्ज होगा |
| आज मेरा काम क्या है? | आप अपना काम और जगह सुनेंगे |
| मेरा काम पूरा हो गया | आपके हाँ के बाद काम पूरा लिखा जाएगा |
| तुम क्या कर सकते हो? | आप कुछ उदाहरण सुनेंगे। बाक़ी के लिए बोलिए: और बताइए |
| छुट्टी मंज़ूर हुई? हाज़िरी लगी? आज मैंने क्या बताया? | जो दर्ज है वह सुनेंगे, सिर्फ़ अपने दर्ज फ़ोन पर |

किसी और के फ़ोन से बोल रहे हैं तो एजेंट आपकी कर्मचारी आईडी पूछेगा। आपकी बात दर्ज होगी, पर पहले सुपरवाइज़र जाँच करेगा। पैसे की बात दूसरे के फ़ोन पर कभी नहीं बताई जाती।

**कोई ख़तरे में है तो पहले दूर हटिए और पास के लोगों को बताइए। इमरजेंसी में 112 पर कॉल कीजिए।**
