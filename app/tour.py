"""The walkthrough shown in the demo. Each step is a real page with made-up records."""

STEPS = [
    ("/", "A worker saw a loose railing and said so on the line. It came here at once, before anything else."),
    ("/voice", "This is the worker's side. Pick a worker and start the call. Speak, type or tap a ready sentence, then say yes to save it."),
    ("/calls", "Every call keeps its words, and shows which records came out of it."),
    ("/issues", "Two workers reported the same railing. It became one issue. When it is closed, both hear so on their next call."),
    ("/review", "A name is not proof. Reports from another phone wait here and count only after a check."),
    ("/visitors", "A driver, a neighbour and a client called the same line. They need no ID, and what they say changes no other record by itself."),
    ("/attendance", "Attendance fills itself as workers speak. Below it is who came late and who missed the vehicle. Tap any day to correct it."),
    ("/wages", "Wages are worked out by plain code from attendance. Each worker has a payslip to print."),
    ("/reports", "The supervisor spoke for half a minute. It became work done, people and what is stuck."),
    ("/announcements", "Say it once. Each worker hears it in their own language at the start of their next call, and this page shows who has heard it."),
    ("/settings/supervisors", "Each supervisor has their own login, so approvals and changes carry a name. Turning one off signs them out at once."),
    ("/summary", "Each morning the owner gets a short summary, in any of the workers' languages."),
    ("/print/week", "The whole week on one page, ready to print. That is the end of the walkthrough."),
]


def step_at(path: str) -> dict | None:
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
