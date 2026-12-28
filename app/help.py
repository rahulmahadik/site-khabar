from fastapi import APIRouter, Depends, Request

from app.auth import signed_in
from app.languages import HINDI
from app.templating import templates

router = APIRouter(prefix="/help", dependencies=[Depends(signed_in)])

HELP = [
    ("Workers call", "mic", [
        ("What can a worker say?", "Attendance, overtime, when they came or left, the ride to the site, wages, an advance, leave, material, a danger, a broken tool, or how the work is going. In their own language, in any order."),
        ("Can they call from a phone?", "Yes, once a Sarvam Voice Agent with a phone number is connected. The setup guide shows how. Without one, they speak in the browser under Talk to the agent."),
        ("Which phone numbers can I add?", "From any country. Type + and the country code first, such as +91 or +65. A 10 digit number without it is taken as Indian."),
        ("When is it saved?", "At the end of the call. The agent notes each thing and reads everything back once. Days, money, leave and material are saved after one clear yes. A message only for you is passed on when the worker says that this was all, unless they take it back."),
        ("What happens when a worker tells of a danger?", "The agent asks at once if it should alert you. A yes makes it a red alarm. Without a clear answer it says: please check now. One press closes a false alarm."),
        ("What if the call drops?", "What was noted without a last yes waits under To check, so nothing is lost."),
        ("What if the agent says the site system is not answering?", "Nothing was saved. The worker should call again in a little while. For a danger they are told to move away and tell the supervisor now."),
        ("What if the agent does not know the caller?", "It asks for the employee ID, or for the name and site of someone new. If it still cannot tell, it keeps a message under To check."),
    ]),
    ("Every day", "calendar-check", [
        ("Start with Today", "Danger first, then reports to check, then issues and requests that need someone."),
        ("Look at To check", "These came from another phone or from someone new. Approve what is true. Nothing here counts before that."),
        ("Write tomorrow's plan", "One line for each worker. They hear it when they ask what their work is, and can say when it is done."),
        ("Ask when you are not sure", "At the top of this page. It answers questions about the site and the app in your language, and says what it looked at."),
        ("Speak the daily report", "Up to 2 minutes: work done, people and what is stuck. Check it, then save it."),
    ]),
    ("Money", "wallet", [
        ("How are wages worked out?", "Days and overtime from the attendance register, at the wage of that day. A new wage changes an old day only if you change that day."),
        ("Who can say yes to money and leave?", "Only the manager. The worker hears the answer at the start of their next call."),
        ("Does coming late change pay?", "No. Late, early and hours on site are only shown. Pay follows the day and the overtime, which you can correct."),
        ("What if a day is wrong?", "Tap the day in Attendance and correct it. The change is listed under Changes."),
    ]),
    ("If something is wrong", "triangle-alert", [
        ("The agent does not hear", "Allow the microphone for this page, then speak close to the phone. If it still fails, check the Sarvam key in Settings."),
        ("A yellow message says something is failing", "It says what still works. Fill in attendance by hand until it goes away by itself. What was saved before is safe."),
        ("There is no sound", "Read the reply on the screen. Everything is still saved after the yes."),
        ("Someone is in danger now", "If a life is at risk, call 112 now. Then go to them or phone them. This is only a record and calls no emergency service."),
    ]),
]


# To tap under Ask Site Khabar, in English and in Hindi.
QUESTIONS = {
    False: ["Who has not come today?", "What is waiting for me?", "Is there enough cement?", "How do I add a worker?"],
    True: ["आज कौन नहीं आया?", "मेरे लिए क्या बाकी है?", "क्या सीमेंट काफ़ी है?", "मज़दूर कैसे जोड़ें?"],
}


@router.get("")
def help_page(request: Request):
    return templates.TemplateResponse(request, "help.html", {"groups": HELP, "questions": QUESTIONS[request.state.reader.language == HINDI]})
