"""School assistant.

Answers come only from the school's own database: notices, exams, subjects, the grading
scale, ready answers (FAQ) and, for a signed-in student, that student's own attendance and
results. It uses keyword scoring, so it runs offline, costs nothing and never invents a fact.
It understands English, Bangla and common Banglish, and replies in Bangla to Bangla script.
"""
import difflib
import re

from django.urls import reverse
from django.utils import timezone

from .models import AcademicYear, Exam, FAQ, Notice, SchoolProfile, Subject
from .utils import GRADE_SCALE, compile_results

STOP = set(
    "a an the is are was were be am i my me we our you your it its of to in on at for from by with and or do does did "
    "can could will would shall should have has had what when where which who whom why how any there this that tell show "
    "please about know want need give get sir madam school ki ki? ar er amar ami koto kobe kothay ache hobe".split()
)

# A longer matching phrase scores higher, so "exam routine" beats "exam".
INTENTS = {
    "result": ["result", "results", "marks", "mark", "gpa", "my grade", "my position", "merit position", "did i pass",
               "transcript", "report card", "result card", "ফলাফল", "রেজাল্ট", "নম্বর", "জিপিএ", "আমার গ্রেড"],
    "attendance": ["attendance", "present", "absent", "how many days", "hajira", "upostit", "উপস্থিতি", "হাজিরা", "অনুপস্থিত"],
    "exam": ["exam", "exams", "examination", "examinations", "exam date", "exam routine", "exam schedule", "next exam",
             "when is the exam", "when exam", "porikkha", "porikkha kobe", "পরীক্ষা", "পরীক্ষা কবে", "রুটিন"],
    "notice": ["notice", "notices", "announcement", "news", "latest notice", "notish", "নোটিশ", "বিজ্ঞপ্তি"],
    "holiday": ["holiday", "holidays", "vacation", "school closed", "school open", "school reopen", "reopen", "off day", "chuti", "chuti kobe",
                "bondho", "khulbe", "kobe khulbe", "ছুটি", "ছুটি কবে", "বন্ধ", "খুলবে"],
    "grading": ["grading", "grading scale", "grade scale", "grading system", "pass mark", "pass marks", "how is gpa calculated",
                "gpa calculated", "calculate gpa", "get a+", "need for a+", "marks for a+", "marks do i need",
                "গ্রেডিং", "পাস নম্বর", "পাশ নম্বর"],
    "subjects": ["subject", "subjects", "how many subjects", "my subjects", "syllabus", "bishoy", "বিষয়", "সিলেবাস"],
    "class": ["my class", "my section", "my roll", "roll number", "class teacher", "who is my teacher", "my teacher",
              "student id", "my id", "আমার ক্লাস", "আমার রোল", "শ্রেণি শিক্ষক", "ক্লাস টিচার"],
    "contact": ["contact", "phone", "phone number", "address", "location", "where is the school", "office number", "email", "thikana",
                "ঠিকানা", "ফোন", "যোগাযোগ"],
    "help": ["help", "what can you do", "who are you", "menu", "options", "sahajjo", "সাহায্য", "কী করতে পারো"],
    "thanks": ["thanks", "thank you", "thank", "dhonnobad", "ধন্যবাদ"],
    "hello": ["hi", "hello", "hey", "salam", "assalamu alaikum", "good morning", "good afternoon",
              "সালাম", "আসসালামু", "হ্যালো", "হাই"],
}

# Checked before anything else. These replies are never logged.
SAFETY = [
    "kill myself", "killing myself", "want to die", "wanna die", "end my life", "suicide", "suicidal", "hurt myself", "harm myself",
    "self harm", "better off dead", "don't want to live", "dont want to live", "no reason to live",
    "more jete chai", "morte chai", "morte iccha", "bachte chai na", "আত্মহত্যা", "মরে যেতে", "মরতে চাই", "মরতে ইচ্ছা", "বাঁচতে চাই না",
    "abused", "abusing me", "molest", "rape", "touched me", "touches me", "hits me", "beats me", "beating me", "bully", "bullied",
    "bullying", "ragging", "being harassed", "harassing me", "blackmail", "নির্যাতন", "ধর্ষণ", "যৌন হয়রানি", "মারধর", "বুলিং", "ব্ল্যাকমেইল",
]

SUBJECT_WORDS = {
    "BAN": ["bangla", "bengali", "বাংলা"], "ENG": ["english", "ইংরেজি"], "MAT": ["math", "maths", "mathematics", "গণিত", "অংক"],
    "SCI": ["science", "বিজ্ঞান"], "BGS": ["bgs", "global studies", "social science", "বিশ্বপরিচয়"],
    "ICT": ["ict", "computer", "আইসিটি"], "REL": ["religion", "moral education", "ধর্ম"],
}
VOCAB = sorted({w for kws in INTENTS.values() for k in kws for w in k.split() if w.isascii() and len(w) >= 5})


def is_bangla(text):
    return bool(re.search(r"[\u0980-\u09ff]", text))


def normalise(text):
    text = text.lower().replace("’", "'")
    text = re.sub(r"[^\w\s+'\u0980-\u09ff-]", " ", text)
    return " ".join(text.split())


def fix_typos(text):
    """'attendence' -> 'attendance'. Only near-certain matches of longer words are changed."""
    out = []
    for w in text.split():
        if w.isascii() and len(w) >= 5 and w not in VOCAB:
            close = difflib.get_close_matches(w, VOCAB, n=1, cutoff=0.86)
            w = close[0] if close else w
        out.append(w)
    return " ".join(out)


def has(text, phrase):
    if phrase.isascii():
        return re.search(rf"(?<![\w]){re.escape(phrase)}(?![\w])", text) is not None
    return phrase in text


def score(text, phrases):
    """Two points per word in the longest phrase that matches."""
    return max((2 * len(p.split()) for p in phrases if p and has(text, p)), default=0)


def words(text):
    return {w for w in re.findall(r"[\w\u0980-\u09ff]+", text.lower()) if w not in STOP and len(w) > 2}


def fmt(n):
    return f"{n:.1f}".rstrip("0").rstrip(".")


class Assistant:
    def __init__(self, user=None):
        self.student = getattr(user, "student", None) if user and user.is_authenticated else None
        self.bn = False

    def t(self, en, bn):
        return bn if self.bn else en

    def reply(self, text, links=(), suggestions=(), answered=True, forward=False, private=False):
        return {
            "text": text, "links": [{"label": a, "url": b} for a, b in links], "suggestions": list(suggestions),
            "answered": answered, "forward": forward and self.student is not None, "private": private,
        }

    def suggestions(self):
        if self.student:
            return ["My result", "My attendance", "Latest notices", "Exam dates"]
        return ["Latest notices", "Exam dates", "Grading scale", "School address"]

    # ------------------------------------------------------------------ routing
    def ask(self, question):
        self.bn = is_bangla(question)
        text = normalise(question)
        if any(has(text, p) for p in SAFETY):
            return self.safety()
        text = fix_typos(text)

        ids = re.findall(r"\b20\d{6}\b", text)
        if any(i != getattr(self.student, "student_id", None) for i in ids):
            return self.reply(self.t(
                "I can only show a student their own record, so I can't look up that ID.",
                "আমি শুধু নিজের তথ্যই দেখাতে পারি, অন্য কোনো আইডির তথ্য দেখাতে পারি না।"), suggestions=self.suggestions())

        best, handler = 0, None
        for name, phrases in INTENTS.items():
            s = score(text, phrases)
            if name in ("hello", "help", "thanks"):
                s = min(s, 1)  # a greeting never outranks the real question after it
            if s > best:
                best, handler = s, getattr(self, "do_" + name)
        asked = words(text)
        for faq in FAQ.objects.filter(is_active=True):
            s = score(text, [k.strip().lower() for k in faq.keywords.split(",")])
            if s and s >= best:
                best, handler = s, lambda f=faq: self.reply((self.bn and f.answer_bn) or f.answer, suggestions=self.suggestions())
        for n in Notice.visible():
            title, body = words(n.title), words(n.body)
            s = 1.5 * len(asked & title) + 0.5 * len(asked & (body - title))
            if s > best and s >= 1.5:
                best, handler = s, lambda n=n: self.one_notice(n)
        self.text = text
        return handler() if handler else self.fallback()

    # ------------------------------------------------------------------ replies
    def safety(self):
        return self.reply(self.t(
            "I'm really sorry you're going through this. You don't have to handle it alone, and I'm only a program, so please "
            "tell a person you trust now: a parent, a relative, or a teacher you feel safe with.\n\n"
            "If you are in danger, call 999, the national emergency line. The child helpline is 1098.",
            "তোমার এমন কষ্টের কথা জেনে খুব খারাপ লাগছে। এটা একা সামলাতে হবে না। আমি শুধু একটি প্রোগ্রাম, তাই এখনই বিশ্বাস করো "
            "এমন কাউকে বলো: মা-বাবা, কোনো আত্মীয় বা যে শিক্ষকের কাছে নিরাপদ বোধ করো।\n\n"
            "বিপদে থাকলে জাতীয় জরুরি সেবা ৯৯৯ নম্বরে ফোন করো। শিশু সহায়তার হেল্পলাইন ১০৯৮।"), private=True)

    def need_login(self):
        return self.reply(self.t(
            "That is personal information. Sign in with your student ID and password, then ask me again.",
            "এটি ব্যক্তিগত তথ্য। তোমার স্টুডেন্ট আইডি ও পাসওয়ার্ড দিয়ে সাইন ইন করে আবার জিজ্ঞেস করো।"),
            suggestions=self.suggestions())

    def fallback(self):
        text = self.t("I don't have an answer for that. I know about notices, exams, results, attendance and school rules.",
                      "এর উত্তর আমার জানা নেই। আমি নোটিশ, পরীক্ষা, ফলাফল, উপস্থিতি ও স্কুলের নিয়ম সম্পর্কে জানি।")
        if self.student:
            text += self.t(" You can send this question to the school office and a person will reply.",
                           " প্রশ্নটি স্কুল অফিসে পাঠাতে পারো, একজন কর্মকর্তা উত্তর দেবেন।")
        return self.reply(text, suggestions=self.suggestions(), answered=False, forward=True)

    def one_notice(self, n):
        return self.reply(f"{n.title} ({n.published_on:%d %b %Y})\n{n.body}", [("All notices", reverse("notice_list"))])

    def do_hello(self):
        name = f" {self.student.name.split()[0]}" if self.student else ""
        return self.reply(self.t(f"Hello{name}. What would you like to know?", f"হ্যালো{name}। কী জানতে চাও?"),
                          suggestions=self.suggestions())

    def do_thanks(self):
        return self.reply(self.t("You're welcome.", "স্বাগতম।"), suggestions=self.suggestions())

    def do_help(self):
        return self.reply(self.t(
            "Ask me about notices, exam dates, the grading scale, subjects or school rules. "
            "When you are signed in I can also tell you your own result and attendance.",
            "নোটিশ, পরীক্ষার তারিখ, গ্রেডিং, বিষয় বা স্কুলের নিয়ম নিয়ে জিজ্ঞেস করো। সাইন ইন করলে তোমার ফলাফল ও উপস্থিতিও বলতে পারি।"),
            suggestions=self.suggestions())

    def do_notice(self):
        notices = list(Notice.visible()[:4])
        if not notices:
            return self.reply(self.t("There are no notices right now.", "এখন কোনো নোটিশ নেই।"))
        lines = "\n".join(f"{n.published_on:%d %b}: {n.title}" for n in notices)
        return self.reply(self.t("Latest notices:\n", "সর্বশেষ নোটিশ:\n") + lines,
                          [("Read all notices", reverse("notice_list"))], [n.title for n in notices[:3]])

    def do_holiday(self):
        notices = Notice.visible().filter(category="holiday")[:3]
        weekend = self.t("Friday and Saturday are the weekly holidays.", "শুক্র ও শনিবার সাপ্তাহিক ছুটি।")
        lines = [f"{n.title}: {n.body}" for n in notices] or [self.t("No other holiday notice right now.", "এখন আর কোনো ছুটির নোটিশ নেই।")]
        return self.reply("\n".join(lines + [weekend]), [("All notices", reverse("notice_list"))])

    def do_exam(self):
        today = timezone.localdate()
        exams = list(Exam.objects.filter(academic_year=AcademicYear.current()).order_by("start_date"))
        if not exams:
            return self.reply(self.t("No exam has been scheduled yet.", "এখনো কোনো পরীক্ষার তারিখ দেওয়া হয়নি।"))
        lines = []
        for e in exams:
            if e.start_date > today:
                state = self.t("upcoming", "আসছে")
            elif (e.end_date or e.start_date) >= today:
                state = self.t("running now", "চলছে")
            else:
                state = self.t("finished", "শেষ")
            end = f" to {e.end_date:%d %b %Y}" if e.end_date else ""
            lines.append(f"{e.name}: {e.start_date:%d %b %Y}{end} ({state})")
        return self.reply(self.t("Exams this year:\n", "এ বছরের পরীক্ষা:\n") + "\n".join(lines),
                          suggestions=["Grading scale", "Latest notices"])

    def do_grading(self):
        lines = [f"{low}% and above: {letter} ({point})" if low else f"Below 33%: {letter} ({point})"
                 for low, letter, point in GRADE_SCALE]
        return self.reply(self.t("Grading scale for each subject:\n", "প্রতি বিষয়ের গ্রেডিং স্কেল:\n") + "\n".join(lines) + self.t(
            "\nYour GPA is the average of all subject points. Failing any subject makes the GPA 0.00.",
            "\nসব বিষয়ের গ্রেড পয়েন্টের গড়ই জিপিএ। কোনো বিষয়ে ফেল করলে জিপিএ ০.০০ হবে।"))

    def do_subjects(self):
        if self.student:
            c = self.student.section.class_level
            names = ", ".join(c.subjects.values_list("name", flat=True))
            return self.reply(self.t(f"{c.name} subjects: {names}.", f"{c.name}-এর বিষয়: {names}।"))
        names = ", ".join(sorted(set(Subject.objects.values_list("name", flat=True))))
        return self.reply(self.t(f"Subjects taught: {names}.", f"পড়ানো হয়: {names}।"))

    def do_class(self):
        if not self.student:
            return self.need_login()
        s, sec = self.student, self.student.section
        teacher = sec.class_teacher.name if sec.class_teacher else self.t("not assigned yet", "এখনো নির্ধারিত হয়নি")
        return self.reply(self.t(
            f"You are in {sec}, roll {s.roll}, student ID {s.student_id}. Class teacher: {teacher}.",
            f"তুমি {sec}-এ পড়ো, রোল {s.roll}, আইডি {s.student_id}। শ্রেণি শিক্ষক: {teacher}।"))

    def do_contact(self):
        p = SchoolProfile.get()
        parts = [p.name, p.address] + [x for x in (p.phone, p.email) if x]
        if not (p.phone or p.email):
            parts.append(self.t("No phone number has been added yet. Please visit the school office.",
                                "এখনো ফোন নম্বর যোগ করা হয়নি। স্কুল অফিসে যোগাযোগ করো।"))
        return self.reply("\n".join(parts))

    def do_attendance(self):
        if not self.student:
            return self.need_login()
        att = self.student.attendance.all()
        total = att.count()
        if not total:
            return self.reply(self.t("No attendance has been recorded for you yet.", "তোমার কোনো উপস্থিতি এখনো রেকর্ড হয়নি।"))
        absent, late = att.filter(status="A"), att.filter(status="L").count()
        n = absent.count()
        rate = round((total - n) * 100 / total)
        text = self.t(f"Your attendance is {rate}% over {total} school days: {total - n - late} present, {late} late, {n} absent.",
                      f"{total} দিনের মধ্যে তোমার উপস্থিতি {rate}%: উপস্থিত {total - n - late}, দেরি {late}, অনুপস্থিত {n} দিন।")
        if n:
            text += self.t("\nLast absent: ", "\nসর্বশেষ অনুপস্থিত: ") + ", ".join(f"{a.date:%d %b}" for a in absent[:3])
        return self.reply(text, suggestions=["My result", "How do I apply for leave?"])

    def do_result(self):
        if not self.student:
            return self.need_login()
        s = self.student
        for exam in Exam.objects.filter(academic_year=s.academic_year):
            row = next((r for r in compile_results(exam, s.section)[1] if r["student"].id == s.id), None)
            cells = [c for c in row["cells"] if c["marks"] is not None] if row else []
            if not cells:
                continue
            link = [("Open result card", reverse("result_card", args=[exam.id, s.id]))]
            for c in cells:
                if any(has(self.text, w) for w in SUBJECT_WORDS.get(c["subject"].code, [c["subject"].name.lower()])):
                    return self.reply(f"{c['subject'].name}, {exam}: {fmt(c['marks'])}/{c['subject'].full_marks}, "
                                      f"{c['letter']} ({c['point']}).", link)
            if not row["complete"]:
                return self.reply(self.t(f"{exam}: marks are in for {len(cells)} of {len(row['cells'])} subjects, so there is no GPA yet.",
                                         f"{exam}: {len(row['cells'])}টির মধ্যে {len(cells)}টি বিষয়ের নম্বর এসেছে, তাই জিপিএ এখনো হয়নি।"), link)
            text = f"{exam}: GPA {row['gpa']} ({row['letter']}), " + self.t("total ", "মোট ") + fmt(row["total"])
            if row["position"]:
                text += self.t(f", position {row['position']} in {s.section}.", f", {s.section}-এ অবস্থান {row['position']}।")
            else:
                failed = ", ".join(c["subject"].name for c in cells if c["letter"] == "F")
                text += self.t(f".\nBelow the pass mark in: {failed}. Your class teacher can help you plan for the next exam.",
                               f"।\nপাস নম্বরের নিচে: {failed}। পরের পরীক্ষার প্রস্তুতিতে শ্রেণি শিক্ষকের সাহায্য নাও।")
            return self.reply(text, link, ["My math marks", "Grading scale"])
        return self.reply(self.t("Your marks have not been entered yet.", "তোমার নম্বর এখনো দেওয়া হয়নি।"), suggestions=["Exam dates"])
