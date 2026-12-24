from fastapi import APIRouter, Depends, Request

from app.auth import signed_in
from app.templating import templates

router = APIRouter(prefix="/help", dependencies=[Depends(signed_in)])

HELP = [
    ("Workers call", "mic", [
        ("What can a worker say?", "Attendance, overtime, wages, an advance, leave, material, a danger, a broken tool, or how the work is going. In their own language, in any order."),
        ("When is it saved?", "Only after it is read back and the worker says a clear yes. A danger goes on the Today page at once, even before the yes."),
        ("What if the line does not know the caller?", "It asks for the employee ID and reads back the name. If it still cannot tell, it keeps a message under To check."),
    ]),
    ("Every day", "calendar-check", [
        ("Start with Today", "Danger first, then reports to check, then issues and requests that need someone."),
        ("Look at To check", "These came from another phone or from someone new. Approve what is true. Nothing here counts before that."),
        ("Write tomorrow's plan", "One line for each worker. They hear it when they ask what their work is, and can say when it is done."),
        ("Speak the daily report", "Up to 28 seconds: work done, people and what is stuck. Check it, then save it."),
    ]),
    ("Money", "wallet", [
        ("How are wages worked out?", "Days and overtime from the attendance register, at the wage of that day. A new wage never changes old days."),
        ("Who can say yes to money and leave?", "Only the manager. The worker hears the answer at the start of their next call."),
        ("What if a day is wrong?", "Tap the day in Attendance and correct it. The change is listed under Changes."),
    ]),
    ("If something is wrong", "triangle-alert", [
        ("The line does not hear", "Allow the microphone for this page, then speak close to the phone. If it still fails, check the Sarvam key in Settings."),
        ("There is no sound", "Read the reply on the screen. The record is still saved after a yes."),
        ("Someone is in danger now", "Go to them or phone them. This console is a record. It does not replace emergency services, 112."),
    ]),
]  # fmt: skip


@router.get("")
def help_page(request: Request):
    return templates.TemplateResponse(request, "help.html", {"groups": HELP})
