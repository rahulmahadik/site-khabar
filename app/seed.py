"""Eight made-up workers. The phone numbers are not valid Indian numbers."""

from sqlmodel import Session, select

from app.models import Site, Worker

SITE = "Neem Tower"

# name, language, trade, daily wage and overtime hour in rupees, current work
WORKERS = [
    ("Ramesh Yadav", "hi-IN", "Mason", 800, 120, "तीसरी मंज़िल पर ईंट की चिनाई"),
    ("Sunita Devi", "hi-IN", "Helper", 500, 80, "दूसरी मंज़िल पर रेत और सीमेंट पहुँचाना"),
    ("Imran Ali", "hi-IN", "Electrician", 900, 140, "पहली मंज़िल पर बिजली की पाइप लगाना"),
    ("Bikash Mondal", "bn-IN", "Bar bender", 850, 130, "চতুর্থ তলার ছাদের রড বাঁধা"),
    ("Mitali Das", "bn-IN", "Painter", 700, 110, "প্রথম তলার দেয়ালে পুট্টি লাগানো"),
    ("Prakash Behera", "od-IN", "Carpenter", 850, 130, "ଚତୁର୍ଥ ମହଲାରେ ସେଣ୍ଟରିଂ କାମ"),
    ("Sasmita Nayak", "od-IN", "Helper", 500, 80, "ଦ୍ୱିତୀୟ ମହଲାରେ ଇଟା ପହଞ୍ଚାଇବା"),
    ("Ganesh Pawar", "mr-IN", "Plumber", 900, 140, "दुसऱ्या मजल्यावर पाण्याची पाइपलाइन बसवणे"),
]


def seed(session: Session) -> None:
    if session.exec(select(Worker)).first():
        return
    site = Site(name=SITE)
    session.add(site)
    session.flush()
    for number, (name, language, trade, wage, overtime, work) in enumerate(WORKERS, 1):
        session.add(
            Worker(
                name=name,
                phone=f"+91{number:010d}",
                language=language,
                trade=trade,
                site_id=site.id,
                verified=True,
                agreed_to_calls=True,
                daily_wage_paise=wage * 100,
                overtime_hour_paise=overtime * 100,
                current_work=work,
            )
        )
    session.commit()
