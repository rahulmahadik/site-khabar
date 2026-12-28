"""The walkthrough shown in the demo. Each step is a real page with sample records."""

STEPS = [
    ("/today", "Two workers told the agent that the railing on the third floor is broken. It asked each of them at once if it should alert you, and the yes put it here, near the top."),
    ("/help", "Ask Site Khabar in your own words about today's attendance, open requests and dangers, stock and flat enquiries, such as: is there enough cement? It looks into the records and shows you where."),
    ("/voice", "This is the worker's side. Pick a worker and start the call. Speak, type or tap a ready sentence. The agent notes each thing. Days, money, leave and material are saved after a yes."),
    ("/calls", "Every call keeps its words, and shows which records came out of it."),
    ("/issues", "Two workers reported the same railing. It became one issue. When it is closed, both hear so on their next call."),
    ("/review", "A name is not proof. Reports from another phone wait here and count only after a check. A danger from someone unknown is at the top, and starts the alarm only when a person confirms it."),
    ("/visitors", "A driver, a neighbour and a client called Site Khabar too. They need no ID, and what they say changes no other record by itself."),
    ("/attendance", "Attendance fills itself as workers speak. Below it is who came late and who missed the vehicle. Tap any day to correct it."),
    ("/wages", "Wages are added up from the attendance. Each worker has a payslip to print."),
    ("/reports", "The supervisor spoke for half a minute. It became work done, people and what is stuck."),
    ("/work-round", "The supervisor says once who does what. The agent tells each worker, and later asks how far it is. Tap Answer as the worker and say what they would say."),
    ("/ask-suppliers", "A worker needs cement. Choose suppliers, and the agent asks each one for stock, price and day. You pick, and only then it is ordered. No phone rings here."),
    ("/sales", "Buyers ask about a flat in their own language too. After one yes the enquiry is here, with site visits, partners and advertisements."),
    ("/announcements", "Say it once. Each worker hears it in their own language at the start of their next call, and this page shows who has heard it."),
    ("/settings/supervisors", "Each supervisor has their own login, so approvals and changes carry a name. Turning one off signs them out at once."),
    ("/print/poster", "A poster for the gate. Visitors scan the code and write a few words in their own language, or call Site Khabar."),
    ("/emergency", "In an emergency every approved worker is asked one thing in their own language: are you safe? Write a message, start it and watch the board fill. Here nobody is called. You can answer as one of the workers yourself."),
    ("/summary", "Each morning the owner gets a short summary, in any of the workers' languages."),
    ("/print/week", "The whole week on one page, ready to print. That is the end of the tour."),
]


def step_at(path: str) -> dict | None:
    if path.startswith("/suppliers/ask/"):
        path = "/ask-suppliers"
    paths = [step[0] for step in STEPS]
    if path not in paths:
        return None
    number = paths.index(path)
    return {
        "number": number + 1,
        "of": len(STEPS),
        "text": STEPS[number][1],
        "next": paths[number + 1] if number + 1 < len(STEPS) else None,
    }
