"""Fill the database with FICTIONAL demo data so every screen can be explored.

Usage:  python manage.py seed_demo          (adds data only if the DB is empty)
        python manage.py seed_demo --reset  (wipes school data first)

The school profile is set for Ideal School and College, Motijheel, Dhaka. All
students, teachers, phone numbers and marks below are randomly generated and do
not describe real people. Edit the school profile in Academic setup.
"""
import datetime
import random
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from sms.models import (
    AcademicYear, Attendance, ChangeLog, ChatMessage, ClassLevel, Exam, FAQ, HelpQuestion, Mark, Notice, SchoolProfile, Section,
    Student, Subject, Teacher, TeachingAssignment,
)

User = get_user_model()

MALE_FIRST = ["Rafiul", "Tanvir", "Imran", "Shakib", "Arif", "Nayeem", "Sabbir", "Fahim", "Mehedi", "Rakib",
              "Tahmid", "Zubayer", "Ariyan", "Samiul", "Nahid", "Raihan", "Asif", "Farhan", "Sourav", "Ashik",
              "Joy", "Mahir", "Tawsif", "Rifat"]
FEMALE_FIRST = ["Nusrat", "Tasnim", "Sadia", "Mim", "Farzana", "Jannat", "Maisha", "Ritu", "Anika", "Sumaiya",
                "Nabila", "Tamanna", "Ishrat", "Rumana", "Labiba", "Samira", "Priya", "Mahiya", "Afrin", "Shifa",
                "Tanjila", "Orpita", "Nishat", "Zarin"]
SURNAMES = ["Rahman", "Hossain", "Islam", "Ahmed", "Chowdhury", "Khan", "Uddin", "Akter", "Sarker", "Mia",
            "Alam", "Karim", "Haque", "Talukder", "Bhuiyan", "Siddique", "Mondal", "Das", "Roy", "Paul"]
FATHER_FIRST = ["Abdul", "Mohammad", "Kamal", "Jahangir", "Anwar", "Shafiqul", "Harun", "Nurul", "Moniruzzaman",
                "Delwar", "Sirajul", "Babul", "Mizanur", "Habibur", "Golam"]
MOTHER_FIRST = ["Rokeya", "Shirin", "Nasrin", "Halima", "Rahima", "Salma", "Parveen", "Morjina", "Shahana",
                "Rubina", "Ferdousi", "Jesmin", "Laila", "Monira", "Nazma"]
AREAS = ["Motijheel", "Malibagh", "Rampura", "Khilgaon", "Basabo", "Mugda", "Shantinagar", "Segunbagicha",
         "Arambagh", "Dhanmondi", "Mirpur", "Uttara", "Jatrabari", "Shyamoli", "Mohammadpur"]
TEACHER_DATA = [
    ("Md. Abdur Razzak", "M", "Senior Teacher", "Mathematics", "M.Sc. in Mathematics"),
    ("Shahnaz Parveen", "F", "Assistant Headmistress", "English", "M.A. in English"),
    ("Kamrul Hasan", "M", "Senior Teacher", "Science", "M.Sc. in Physics"),
    ("Nasima Akter", "F", "Assistant Teacher", "Bangla", "M.A. in Bangla"),
    ("Mahbubur Rahman", "M", "Assistant Teacher", "ICT", "B.Sc. in CSE"),
    ("Farhana Yasmin", "F", "Assistant Teacher", "Social Science", "M.S.S. in Political Science"),
    ("Sanjay Kumar Das", "M", "Assistant Teacher", "Religion", "M.A. in Philosophy"),
    ("Rezaul Karim", "M", "Senior Teacher", "Bangla", "M.A. in Bangla"),
    ("Salma Khatun", "F", "Assistant Teacher", "Mathematics", "M.Sc. in Mathematics"),
    ("Tarek Aziz", "M", "Assistant Teacher", "English", "M.A. in English"),
    ("Rumana Haque", "F", "Assistant Teacher", "Science", "M.Sc. in Chemistry"),
    ("Anisur Rahman", "M", "Assistant Teacher", "Social Science", "M.A. in History"),
    ("Dilruba Sultana", "F", "Assistant Teacher", "ICT", "B.Sc. in CSE"),
    ("Habibur Rahman", "M", "Assistant Teacher", "Religion", "Kamil, Islamic Studies"),
]
SUBJECTS = [
    ("Bangla", "BAN"), ("English", "ENG"), ("Mathematics", "MAT"), ("Science", "SCI"),
    ("Bangladesh & Global Studies", "BGS"), ("ICT", "ICT"), ("Religion & Moral Education", "REL"),
]

D = datetime.date
# Sample notices and chatbot answers. Replace them with the school's real ones.
NOTICES = [
    ("Annual Examination results", "exam", D(2026, 12, 20), True,
     "Results of the Annual Examination 2026 will be published on 30 December 2026 at 11:00 am. "
     "Students can see their result in the student portal."),
    ("Winter vacation", "holiday", D(2026, 12, 21), True,
     "The school will stay closed for winter vacation from 24 December 2026 to 2 January 2027. "
     "Classes start again on Sunday, 3 January 2027."),
    ("New textbook distribution", "academic", D(2026, 12, 19), False,
     "New textbooks for 2027 will be given out on 3 January 2027 from 9:00 am in the school hall. Bring your student ID card."),
    ("Parent-teacher meeting", "event", D(2026, 12, 17), False,
     "Class teachers will meet guardians on 23 December 2026 from 10:00 am to 1:00 pm in each classroom."),
    ("Victory Day programme", "event", D(2026, 12, 10), False,
     "The Victory Day programme starts at 8:00 am on 16 December 2026 on the school field. Students should come in uniform."),
    ("Annual sports registration", "event", D(2026, 12, 8), False,
     "Give your name to your class teacher by 7 January 2027 to take part in the annual sports competition."),
]
FAQS = [
    ("What are the school hours?", "school hours, school time, class time, what time does school start, when does school start, start time, office hours, school koto tay, স্কুলের সময়, ক্লাস কখন, স্কুল কখন",
     "Classes run from 8:00 am to 1:30 pm, Sunday to Thursday. Friday and Saturday are the weekend.",
     "ক্লাস রবিবার থেকে বৃহস্পতিবার সকাল ৮:০০ থেকে দুপুর ১:৩০ পর্যন্ত। শুক্র ও শনিবার সাপ্তাহিক ছুটি।"),
    ("How do I apply for leave?", "apply for leave, leave application, sick leave, take leave, leave, chutir abedon, sick, ছুটির আবেদন, অসুস্থ",
     "Write a leave application signed by your guardian and give it to your class teacher. For more than three days of illness, add a medical certificate.",
     "অভিভাবকের স্বাক্ষরসহ ছুটির আবেদন শ্রেণি শিক্ষককে দাও। তিন দিনের বেশি অসুস্থ থাকলে চিকিৎসকের সনদ যুক্ত করো।"),
    ("What is the uniform rule?", "uniform, dress, dress code, school dress, shoes, ইউনিফর্ম, পোশাক, ড্রেস",
     "Wear the full school uniform with your ID card every day, including exam days.",
     "প্রতিদিন, পরীক্ষার দিনেও, পুরো ইউনিফর্ম ও আইডি কার্ড পরে আসতে হবে।"),
    ("How do I pay fees?", "fee, fees, tuition, tuition fee, pay fees, payment, beton, বেতন, ফি",
     "Fees are paid at the school accounts office. This system does not hold fee records, so please ask the office for the amount due.",
     "বেতন ও ফি স্কুলের হিসাব শাখায় জমা দিতে হয়। এই সিস্টেমে ফি-এর তথ্য নেই, বকেয়া জানতে অফিসে যোগাযোগ করো।"),
    ("I lost my ID or admit card", "lost id, lost my id, lost id card, id card, admit card, lost admit card, lost my admit card, আইডি কার্ড, প্রবেশপত্র, এডমিট কার্ড",
     "Go to the school office with a written application. The office will issue a new card.",
     "লিখিত আবেদন নিয়ে স্কুল অফিসে যাও। অফিস নতুন কার্ড দেবে।"),
    ("How do I get a transfer certificate?", "transfer certificate, tc, testimonial, leave the school, ছাড়পত্র, টিসি, প্রশংসাপত্র",
     "Your guardian should apply to the head of the school in writing. Clear any fees and return library books first.",
     "অভিভাবককে প্রতিষ্ঠান প্রধানের কাছে লিখিত আবেদন করতে হবে। আগে বকেয়া ফি ও লাইব্রেরির বই জমা দাও।"),
    ("How do I change my password?", "change password, change my password, forgot password, forgot my password, reset password, password, পাসওয়ার্ড",
     "Signed in: open Change password in the menu. If you forgot it, ask the school office to set a new one.",
     "সাইন ইন করা থাকলে মেনু থেকে Change password খোলো। ভুলে গেলে স্কুল অফিসকে নতুন পাসওয়ার্ড দিতে বলো।"),
    ("My marks look wrong", "marks are wrong, marks wrong, result is wrong, wrong marks, wrong result, recheck, re-check my marks, নম্বর ভুল, পুনঃনিরীক্ষণ",
     "Tell your class teacher or subject teacher and show them your script. Teachers can correct marks in the system.",
     "শ্রেণি শিক্ষক বা বিষয় শিক্ষককে জানাও এবং খাতা দেখাও। শিক্ষক সিস্টেমে নম্বর সংশোধন করতে পারবেন।"),
]


# specialization -> subject code; the first teacher of a subject gets the A sections, the second the B sections
TEACHES = {"Bangla": "BAN", "English": "ENG", "Mathematics": "MAT", "Science": "SCI", "Social Science": "BGS", "ICT": "ICT", "Religion": "REL"}


def assign_subjects():
    """Give every subject of every section a teacher with that specialization."""
    pairs = {code: list(Teacher.objects.filter(specialization=spec).order_by("id")) for spec, code in TEACHES.items()}
    for sec in Section.objects.select_related("class_level"):
        for sub in sec.class_level.subjects.all():
            staff = pairs.get(sub.code)
            if staff:
                TeachingAssignment.objects.get_or_create(
                    section=sec, subject=sub, defaults={"teacher": staff[(ord(sec.name[0]) - 65) % len(staff)]}
                )


def phone(rng):
    return f"01{rng.choice('3456789')}{rng.randint(10000000, 99999999)}"


def school_days(end, n):
    """Return the last n Sun-Thu dates up to and including `end` (Bangladesh school week)."""
    days, d = [], end
    while len(days) < n:
        if d.weekday() not in (4, 5) and (d.month, d.day) != (12, 16):  # Victory Day
            days.append(d)
        d -= datetime.timedelta(days=1)
    return sorted(days)


class Command(BaseCommand):
    help = "Create demo school data (fictional people) and demo logins."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete existing school data first")

    @transaction.atomic
    def handle(self, *args, **opts):
        rng = random.Random(2026)
        if opts["reset"]:
            User.objects.filter(signup_request__isnull=False).delete()
            for model in (ChangeLog, TeachingAssignment, ChatMessage, HelpQuestion, Notice, FAQ, Mark, Attendance, Exam, Student, Subject, Section, ClassLevel, Teacher, AcademicYear):
                model.objects.all().delete()
            User.objects.filter(is_superuser=False).delete()
        elif Student.objects.exists():
            self.stdout.write("Data already present; use --reset to rebuild.")
            return

        # ---- school identity
        SchoolProfile.objects.all().delete()
        SchoolProfile.objects.create(
            name="Ideal School and College",
            name_bn="আইডিয়াল স্কুল অ্যান্ড কলেজ",
            short_name="ISC",
            address="Motijheel, Dhaka-1000",
            established=1965,
            motto="My Lord, increase me in knowledge",
        )

        # ---- admin account
        admin, created = User.objects.get_or_create(
            username="admin", defaults={"is_staff": True, "is_superuser": True, "first_name": "School", "last_name": "Admin"}
        )
        admin.is_staff = admin.is_superuser = True
        admin.set_password("admin12345")
        admin.save()

        # ---- academic structure
        year = AcademicYear.objects.create(name="2026", is_current=True)
        AcademicYear.objects.create(name="2025")
        classes = [ClassLevel.objects.create(name=f"Class {n}", order=n) for n in range(6, 11)]
        for c in classes:
            for name, code in SUBJECTS:
                Subject.objects.create(class_level=c, name=name, code=code)

        # ---- teachers (each gets a login: t001, t002 ... / teacher12345)
        teachers = []
        for i, (name, g, desig, spec, qual) in enumerate(TEACHER_DATA, start=1):
            t = Teacher(
                name=name, gender=g, designation=desig, specialization=spec, qualification=qual,
                phone=phone(rng), joining_date=datetime.date(rng.randint(2008, 2022), rng.randint(1, 12), 1),
                address=f"{rng.choice(AREAS)}, Dhaka",
            )
            t.save()
            u = User.objects.create_user(username=t.employee_id.lower(), password="teacher12345", first_name=name.split()[0] if not name.startswith("Md.") else name.split()[1])
            t.user = u
            t.save(update_fields=["user"])
            teachers.append(t)

        # ---- sections and students
        sections = []
        for c in classes:
            for letter in ("A", "B"):
                sections.append(Section.objects.create(class_level=c, name=letter))
        for sec, teacher in zip(sections, teachers):
            sec.class_teacher = teacher
            sec.save(update_fields=["class_teacher"])

        assign_subjects()
        teacher_of = {(a.section_id, a.subject_id): a.teacher.user for a in TeachingAssignment.objects.select_related("teacher__user")}

        student_password = make_password("student12345")  # hashed once: the same demo password for all
        students = []
        for sec in sections:
            age = 11 + (sec.class_level.order - 6)  # Class 6 ~ 11 years
            for roll in range(1, 13):
                gender = "M" if roll % 2 else "F"
                first = rng.choice(MALE_FIRST if gender == "M" else FEMALE_FIRST)
                surname = rng.choice(SURNAMES)
                dob = datetime.date(2026 - age, rng.randint(1, 12), rng.randint(1, 28))
                s = Student(
                    name=f"{first} {surname}", gender=gender, date_of_birth=dob,
                    blood_group=rng.choice(["A+", "B+", "O+", "AB+", "O-", "A-", ""]),
                    religion="Hinduism" if surname in ("Das", "Roy", "Paul", "Mondal") else "Islam",
                    father_name=f"{rng.choice(FATHER_FIRST)} {surname}",
                    mother_name=f"{rng.choice(MOTHER_FIRST)} {surname}",
                    guardian_phone=phone(rng),
                    address=f"{rng.randint(1, 120)}/{rng.choice('ABCD')}, {rng.choice(AREAS)}, Dhaka",
                    academic_year=year, section=sec, roll=roll,
                    admission_date=datetime.date(2026 - (sec.class_level.order - 6) % 3, 1, rng.randint(2, 20)),
                )
                s.save()
                s.user = User.objects.create(username=s.student_id, password=student_password)
                s.save(update_fields=["user"])
                students.append(s)

        # ---- attendance for the last 20 school days (up to yesterday)
        today = datetime.date.today()
        base = min(today - datetime.timedelta(days=1), datetime.date(2026, 12, 21))
        dates = school_days(base, 20)
        records = []
        for st in students:
            absent_rate = rng.choice([0.02, 0.04, 0.06, 0.10, 0.20])
            teacher_user = st.section.class_teacher.user
            for d in dates:
                r = rng.random()
                status = "A" if r < absent_rate else ("L" if r < absent_rate + 0.04 else "P")
                records.append(Attendance(student=st, date=d, status=status, marked_by=teacher_user))
        Attendance.objects.bulk_create(records)

        # ---- exam with marks
        exam = Exam.objects.create(
            name="Half Yearly Examination", academic_year=year,
            start_date=datetime.date(2026, 6, 15), end_date=datetime.date(2026, 6, 26),
        )
        Exam.objects.create(name="Annual Examination", academic_year=year, start_date=datetime.date(2026, 12, 1), end_date=datetime.date(2026, 12, 13))
        subjects_by_class = {c.id: list(c.subjects.all()) for c in classes}
        marks = []
        for st in students:
            ability = rng.gauss(68, 14)
            for sub in subjects_by_class[st.section.class_level_id]:
                m = max(8, min(99, rng.gauss(ability, 9)))
                if rng.random() < 0.015:
                    m = rng.uniform(15, 32)  # an occasional fail
                marks.append(
                    Mark(exam=exam, student=st, subject=sub, marks=Decimal(str(round(m * 2) / 2)),
                         entered_by=teacher_of[st.section_id, sub.id])
                )
        Mark.objects.bulk_create(marks)

        ChangeLog.objects.all().delete()  # the history starts with the first real change

        for title, cat, day, pinned, body in NOTICES:
            Notice.objects.create(title=title, category=cat, published_on=day, is_pinned=pinned, body=body)
        for q, kw, a, bn in FAQS:
            FAQ.objects.create(question=q, keywords=kw, answer=a, answer_bn=bn)
        HelpQuestion.objects.create(student=students[4], text="Can I change my optional subject next year?")
        HelpQuestion.objects.create(student=students[30], text="When will the science fair registration start?")
        HelpQuestion.objects.create(
            student=students[4], text="I lost my exam admit card. What should I do?", replied_by=admin,
            reply="Come to the school office with your ID card. We will print a new one the same day.",
            replied_at=timezone.now(),
        )

        self.stdout.write(self.style.SUCCESS(
            f"Seeded {len(students)} students, {len(teachers)} teachers, {len(sections)} sections, "
            f"{len(dates)} days of attendance and {len(marks)} marks."
        ))
        self.stdout.write("Logins -> admin / admin12345   |   t001 / teacher12345   |   20260005 / student12345")
