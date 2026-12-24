"""Eight made-up workers. The phone numbers are not valid Indian numbers.

Two of them have the same name and share one phone, so only the employee ID tells them apart.
"""

from datetime import date

from sqlmodel import Session, select

from app.identity import FIRST_NUMBER
from app.models import PlanLine, Site, Worker

SITE = "Neem Tower"

# name, language, home state, trade, daily wage and overtime hour in rupees, today's work
WORKERS = [
    # fmt: off
    ("Ramesh Yadav", "hi-IN", "Bihar", "Mason", 800, 120, "Brick work, third floor", "तीसरी मंज़िल पर ईंट की चिनाई"),
    ("Sunita Devi", "hi-IN", "Jharkhand", "Helper", 500, 80, "Carry sand and cement, second floor", "दूसरी मंज़िल पर रेत और सीमेंट पहुँचाना"),
    ("Imran Ali", "hi-IN", "Uttar Pradesh", "Electrician", 900, 140, "Fix electrical pipes, first floor", "पहली मंज़िल पर बिजली की पाइप लगाना"),
    ("Bikash Mondal", "bn-IN", "West Bengal", "Bar bender", 850, 130, "Tie steel bars for the roof slab, fourth floor", "চতুর্থ তলার ছাদের রড বাঁধা"),
    ("Kamla Sahu", "hi-IN", "Chhattisgarh", "Painter", 700, 110, "Putty on the walls, first floor", "पहली मंज़िल की दीवार पर पुट्टी लगाना"),
    ("Prakash Behera", "od-IN", "Odisha", "Carpenter", 850, 130, "Centering work, fourth floor", "ଚତୁର୍ଥ ମହଲାରେ ସେଣ୍ଟରିଂ କାମ"),
    ("Kamla Sahu", "hi-IN", "Madhya Pradesh", "Helper", 500, 80, "Carry bricks, second floor", "दूसरी मंज़िल पर ईंट पहुँचाना"),
    ("Ganesh Pawar", "mr-IN", "Maharashtra", "Plumber", 900, 140, "Lay the water pipeline, second floor", "दुसऱ्या मजल्यावर पाण्याची पाइपलाइन बसवणे"),
    # fmt: on
]

# Worker 7 uses the phone of worker 5.
SHARED_PHONES = {7: 5}


def seed(session: Session, today: date) -> None:
    if session.exec(select(Worker)).first():
        return
    site = Site(name=SITE, pay_day=7)
    session.add(site)
    session.flush()
    for number, (name, language, home, trade, wage, overtime, work, spoken) in enumerate(WORKERS, 1):
        worker = Worker(
            name=name,
            number=FIRST_NUMBER + number - 1,
            phone=f"+91{SHARED_PHONES.get(number, number):010d}",
            language=language,
            home_state=home,
            trade=trade,
            site_id=site.id,
            verified=True,
            agreed_to_calls=True,
            daily_wage_paise=wage * 100,
            overtime_hour_paise=overtime * 100,
        )
        session.add(worker)
        session.flush()
        session.add(PlanLine(worker_id=worker.id, day=today, text=work, spoken=spoken))
    session.commit()
