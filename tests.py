"""Run with: python manage.py test"""
import io
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from . import backup
from .chatbot import Assistant
from .models import (
    Attendance, ChangeLog, ChatMessage, Exam, HelpQuestion, Mark, Notice, Section, SignupRequest, Student, Subject,
    Teacher,
    TeachingAssignment,
)


@override_settings(AUTO_DAILY_BACKUP=False)
class SchoolTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)
        cls.student = Student.objects.get(student_id="20260005")
        cls.other = Student.objects.get(student_id="20260001")
        cls.exam = Exam.objects.get(name__startswith="Half")

    def as_user(self, name, password):
        self.assertTrue(self.client.login(username=name, password=password))

    def as_student(self):
        self.as_user("20260005", "student12345")

    def staff_pages(self):
        s, t, sec = self.student.pk, Teacher.objects.first().pk, Section.objects.first().pk
        sub = Subject.objects.get(class_level=self.student.section.class_level, code="MAT").pk  # taught by t001
        return ["/students/", f"/students/{s}/", "/teachers/", f"/teachers/{t}/", "/attendance/", f"/attendance/?section={sec}",
                "/attendance/report/", "/exams/", "/marks/", f"/marks/?exam={self.exam.pk}&section={sec}&subject={sub}",
                "/results/", "/questions/"]

    def admin_pages(self):
        s, t, n = self.student.pk, Teacher.objects.first().pk, Notice.objects.first().pk
        return ["/students/new/", f"/students/{s}/edit/", f"/students/{s}/delete/", "/teachers/new/", f"/teachers/{t}/edit/",
                f"/teachers/{t}/delete/", "/exams/new/", "/notices/new/", f"/notices/{n}/edit/", f"/notices/{n}/delete/", "/assignments/", f"/assignments/?section={self.student.section_id}",
                "/history/", "/backup/", "/signups/"]

    # access -----------------------------------------------------------------
    def test_admin_opens_every_page(self):
        self.as_user("admin", "admin12345")
        for url in ["/", "/notices/", "/password/", "/admin/"] + self.staff_pages() + self.admin_pages():
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_teacher_access(self):
        self.as_user("t001", "teacher12345")
        for url in ["/"] + self.staff_pages():
            self.assertEqual(self.client.get(url).status_code, 200, url)
        for url in self.admin_pages() + ["/portal/"]:
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_student_is_kept_out_of_staff_pages(self):
        self.as_student()
        for url in self.staff_pages() + self.admin_pages():
            self.assertEqual(self.client.get(url).status_code, 403, url)
            self.assertEqual(self.client.post(url).status_code, 403, url)
        self.assertRedirects(self.client.get("/"), "/portal/")
        self.assertEqual(self.client.get("/notices/").status_code, 200)

    def test_student_opens_only_own_result_card(self):
        self.as_student()
        self.assertEqual(self.client.get(reverse("result_card", args=[self.exam.pk, self.student.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("result_card", args=[self.exam.pk, self.other.pk])).status_code, 403)

    def test_signed_out_visitors_are_sent_to_login(self):
        for url in ["/", "/portal/", "/notices/"] + self.staff_pages() + self.admin_pages():
            self.assertEqual(self.client.get(url).status_code, 302, url)

    # chatbot ----------------------------------------------------------------
    def ask(self, q, user="me"):
        return Assistant(self.student.user if user == "me" else None).ask(q)["text"]

    def test_chatbot_answers(self):
        for q, expected in [
            ("what is my result", "GPA 4.00"), ("amar result koto", "GPA 4.00"), ("আমার রেজাল্ট কত", "GPA 4.00"),
            ("my math marks", "65/100"), ("show my attendence", "95%"), ("when is winter vacation", "24 December 2026"),
            ("ছুটি কবে", "24 December 2026"), ("school kobe khulbe", "3 January 2027"), ("is there any holiday", "Friday"),
            ("what time does school start", "8:00 am"), ("who is my class teacher", "Abdur Razzak"), ("exam dates", "Annual"),
            ("when will annual exam result be published", "30 December 2026"), ("how do i apply for leave", "guardian"),
            ("ছুটির আবেদন কিভাবে করব", "অভিভাবকের"), ("grading scale", "A+"),
        ]:
            self.assertIn(expected, self.ask(q), q)

    def test_chatbot_protects_personal_data(self):
        for q in ["my result", "my attendance", "who is my class teacher"]:
            self.assertIn("Sign in", self.ask(q, None))
        self.assertNotIn("GPA", self.ask("result of 20260001"))

    def test_safety_reply_comes_first_and_is_not_stored(self):
        self.as_student()
        for q in ["I failed my exam and want to die", "a teacher touched me", "মরে যেতে ইচ্ছা করে"]:
            r = self.client.post("/chat/", {"q": q}).json()
            self.assertTrue("1098" in r["text"] or "১০৯৮" in r["text"], q)
        self.assertEqual(ChatMessage.objects.count(), 0)

    def test_forward_and_reply(self):
        self.as_student()
        r = self.client.post("/chat/", {"q": "explain photosynthesis"}).json()
        self.assertTrue(r["forward"])
        self.client.post("/chat/forward/", {"q": "explain photosynthesis"})
        q = HelpQuestion.objects.get(text="explain photosynthesis")
        self.client.logout()
        self.as_user("t001", "teacher12345")
        self.client.post("/questions/", {"id": q.pk, "reply": "See chapter 4."})
        self.client.logout()
        self.as_student()
        self.assertContains(self.client.get("/portal/"), "See chapter 4.")

    def test_chat_limits(self):
        self.assertEqual(self.client.get("/chat/").status_code, 405)
        self.assertEqual(self.client.post("/chat/", {"q": " "}).status_code, 400)
        codes = [self.client.post("/chat/", {"q": "hi"}).status_code for _ in range(21)]
        self.assertEqual((codes[0], codes[-1]), (200, 429))

    # records ----------------------------------------------------------------
    def test_register_student_with_portal_login(self):
        self.as_user("admin", "admin12345")
        sec = Section.objects.first()
        data = {"name": "Test Student", "gender": "M", "date_of_birth": "2014-03-04", "religion": "Islam", "father_name": "A", "mother_name": "B",
                "guardian_phone": "01712345678", "address": "Dhaka", "academic_year": self.student.academic_year_id, "section": sec.pk,
                "roll": 50, "admission_date": "2026-12-22", "status": "active", "password": "Khata-7788"}
        self.client.post("/students/new/", data)
        s = Student.objects.get(name="Test Student")
        self.assertTrue(self.client.login(username=s.student_id, password="Khata-7788"))
        self.client.logout()
        self.as_user("admin", "admin12345")
        self.client.post(f"/students/{s.pk}/edit/", {**data, "status": "transferred", "password": ""})
        self.client.logout()
        self.assertFalse(self.client.login(username=s.student_id, password="Khata-7788"))

    def test_marks_are_validated(self):
        self.as_user("t001", "teacher12345")
        sub = Subject.objects.get(class_level=self.student.section.class_level, code="MAT")
        url = f"/marks/?exam={self.exam.pk}&section={self.student.section_id}&subject={sub.pk}"
        before = Mark.objects.get(exam=self.exam, student=self.student, subject=sub).marks
        for bad in ["150", "abc", "-1", "NaN", "Infinity"]:
            self.assertContains(self.client.post(url, {f"m_{self.student.pk}": bad}), "Nothing was saved")
        self.assertEqual(Mark.objects.get(exam=self.exam, student=self.student, subject=sub).marks, before)
        self.client.post(url, {f"m_{self.student.pk}": "91.5"})
        self.assertEqual(float(Mark.objects.get(exam=self.exam, student=self.student, subject=sub).marks), 91.5)

    # duplicate students -------------------------------------------------------
    def copy_of(self, student, **changes):
        fields = ("name", "gender", "religion", "father_name", "mother_name", "guardian_phone", "address")
        data = {f: getattr(student, f) for f in fields}
        data.update(date_of_birth=student.date_of_birth.isoformat(), academic_year=student.academic_year_id,
                    section=student.section_id, roll=77, admission_date="2026-12-22", status="active", password="")
        return {**data, **changes}

    def test_same_student_is_not_registered_twice(self):
        self.as_user("admin", "admin12345")
        n = Student.objects.count()
        for changes in [{}, {"name": self.student.name.upper()}, {"date_of_birth": "2014-01-01"}, {"guardian_phone": "01799999999"},
                        {"guardian_phone": "+88" + self.student.guardian_phone}, {"name": self.student.name[:-1]}]:
            r = self.client.post("/students/new/", self.copy_of(self.student, **changes))
            self.assertContains(r, "This is a different student", msg_prefix=str(changes))
            self.assertContains(r, self.student.student_id)
        self.assertEqual(Student.objects.count(), n)

    def test_different_students_can_be_registered(self):
        self.as_user("admin", "admin12345")
        n = Student.objects.count()
        self.client.post("/students/new/", self.copy_of(self.student, name="Rubaiya Nahar"))  # a twin: same birthday and phone
        self.assertEqual(Student.objects.count(), n + 1)
        self.client.post("/students/new/", self.copy_of(self.student, roll=78, confirm_different="1"))  # the office is sure
        self.assertEqual(Student.objects.count(), n + 2)
        r = self.client.post(f"/students/{self.other.pk}/edit/", self.copy_of(self.other, roll=self.other.roll, address="New address"))
        self.assertEqual(r.status_code, 302)  # editing something else never triggers the check

    # who may enter what -------------------------------------------------------
    def test_teacher_takes_attendance_only_as_class_teacher(self):
        self.as_user("t001", "teacher12345")
        own, other = Section.objects.get(class_teacher__employee_id="T001"), Section.objects.get(class_teacher__employee_id="T002")
        self.assertEqual(self.client.get(f"/attendance/?section={own.pk}").status_code, 200)
        st = other.students.first()
        before = Attendance.objects.filter(student=st).count()
        url = f"/attendance/?section={other.pk}&date=2026-11-02"
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {f"s_{st.pk}": "A"}).status_code, 403)
        self.assertEqual(Attendance.objects.filter(student=st).count(), before)
        self.assertNotContains(self.client.get("/attendance/"), f"?section={other.pk}&")
        self.assertNotContains(self.client.get("/"), f"?section={other.pk}&")

    def test_teacher_enters_marks_only_for_assigned_subjects(self):
        self.as_user("t001", "teacher12345")
        sec = self.student.section
        bangla = Subject.objects.get(class_level=sec.class_level, code="BAN")
        url = f"/marks/?exam={self.exam.pk}&section={sec.pk}&subject={bangla.pk}"
        self.assertEqual(self.client.post(url, {f"m_{self.student.pk}": "99"}).status_code, 403)
        self.assertNotContains(self.client.get(f"/marks/?exam={self.exam.pk}"), f"subject={bangla.pk}\"")
        self.client.logout()
        self.as_user("admin", "admin12345")
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post("/assignments/", {"section": sec.pk, "class_teacher": Teacher.objects.get(employee_id="T002").pk,
                                           f"subject_{bangla.pk}": Teacher.objects.get(employee_id="T001").pk})
        self.assertEqual(TeachingAssignment.objects.filter(section=sec).count(), 1)  # the others were set to "Not assigned"
        self.client.logout()
        self.as_user("t001", "teacher12345")
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(f"/attendance/?section={sec.pk}").status_code, 403)
        for page in ("/", "/attendance/", "/marks/"):
            self.assertEqual(self.client.get(page).status_code, 200, page)

    # history --------------------------------------------------------------------
    def test_history_keeps_old_and_new_values(self):
        self.as_user("t001", "teacher12345")
        sec, sub = self.student.section, Subject.objects.get(class_level=self.student.section.class_level, code="MAT")
        url = f"/marks/?exam={self.exam.pk}&section={sec.pk}&subject={sub.pk}"
        for value in ("70", "70", "71.5"):  # the second save changes nothing
            self.client.post(url, {f"m_{self.student.pk}": value})
        log = list(ChangeLog.objects.filter(area="Mark").order_by("id").values_list("user__username", "action", "old_value", "new_value"))
        self.assertEqual(log, [("t001", "updated", "65.0", "70.0"), ("t001", "updated", "70.0", "71.5")])

        url = f"/attendance/?section={sec.pk}&date=2026-12-21"
        self.client.post(url, {f"s_{self.student.pk}": "A"})
        entry = ChangeLog.objects.filter(area="Attendance").get()
        self.assertEqual((entry.action, entry.old_value, entry.new_value), ("updated", "Present", "Absent"))

        self.client.logout()
        self.as_user("admin", "admin12345")
        self.client.post(f"/students/{self.student.pk}/edit/", self.copy_of(self.student, roll=self.student.roll, address="Banani", password="Khata-7788"))
        self.assertTrue(ChangeLog.objects.filter(field="Address", new_value="Banani").exists())
        entry = ChangeLog.objects.get(field="Password")
        self.assertEqual((entry.old_value, entry.new_value), ("(hidden)", "(hidden)"))
        self.assertContains(self.client.get(f"/history/?q={self.student.student_id}"), "Banani")
        self.client.post(f"/students/{self.student.pk}/delete/")
        self.assertEqual(ChangeLog.objects.filter(action="deleted", area="Student").count(), 1)
        self.assertFalse(ChangeLog.objects.filter(action="deleted", area__in=["Mark", "Attendance"]).exists())
        self.assertEqual(self.client.post(f"/admin/sms/changelog/{entry.pk}/delete/", {"post": "yes"}).status_code, 403)

    # safe settings ----------------------------------------------------------------
    def test_login_page_shows_no_passwords(self):
        page = self.client.get("/login/").content.decode()
        for word in ("admin12345", "teacher12345", "student12345", "t001"):
            self.assertNotIn(word, page)

    def test_photos_need_permission(self):
        with tempfile.TemporaryDirectory() as tmp, override_settings(MEDIA_ROOT=tmp):
            for name in ("mine", "other"):
                Path(tmp, "students").mkdir(exist_ok=True)
                Path(tmp, "students", f"{name}.png").write_bytes(b"x")
            Student.objects.filter(pk=self.student.pk).update(photo="students/mine.png")
            self.assertEqual(self.client.get("/media/students/mine.png").status_code, 302)
            self.as_student()
            r = self.client.get("/media/students/mine.png")
            self.assertEqual(r.status_code, 200)
            r.close()
            self.assertEqual(self.client.get("/media/students/other.png").status_code, 403)
            self.client.logout()
            self.as_user("t001", "teacher12345")
            r = self.client.get("/media/students/other.png")
            self.assertEqual(r.status_code, 200)
            r.close()
            self.assertIn(self.client.get("/media/../db.sqlite3").status_code, (400, 404))


@override_settings(AUTO_DAILY_BACKUP=False)
class AccountTests(TestCase):
    """Student sign-up, approval by the office, and teacher accounts made by an administrator."""

    PASSWORD = "Khata-7788"

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0, stdout=io.StringIO())
        cls.section = Section.objects.get(class_level__order=7, name="A")

    def setUp(self):
        cache.clear()

    def login(self, name, password):
        return self.client.post("/login/", {"username": name, "password": password}, follow=True)

    def sign_up(self, **changes):
        data = {"name": "Rubaiya Nahar", "gender": "F", "date_of_birth": "2014-03-04", "father_name": "Kabir Nahar", "mother_name": "Lina Nahar",
                "guardian_phone": "01712345678", "address": "Dhaka", "class_level": self.section.class_level_id,
                "username": "rubaiya", "password": self.PASSWORD, "password2": self.PASSWORD}
        return self.client.post("/signup/", {**data, **changes}, follow=True)

    def approval(self, signup, **changes):
        data = {"action": "approve", "religion": "Islam", "academic_year": self.section.students.first().academic_year_id, "section": self.section.pk,
                "roll": 40, "admission_date": "2026-12-22", "status": "active"}
        for f in ("name", "gender", "father_name", "mother_name", "guardian_phone", "address"):
            data[f] = getattr(signup, f)
        return {**data, "date_of_birth": signup.date_of_birth.isoformat(), **changes}

    def test_new_student_waits_for_approval(self):
        self.assertContains(self.client.get("/login/"), "/signup/")
        self.assertContains(self.sign_up(), "will check your sign-up")
        signup = SignupRequest.objects.get()
        self.assertContains(self.login("rubaiya", self.PASSWORD), "waiting for the school office")
        self.assertNotContains(self.login("rubaiya", "wrong-pass-1"), "waiting for the school office")
        self.assertRedirects(self.client.get("/portal/"), "/login/?next=/portal/")

        self.login("admin", "admin12345")
        self.assertContains(self.client.get("/signups/"), "Rubaiya Nahar")
        self.assertEqual(self.client.get(f"/signups/{signup.pk}/").context["form"].initial["roll"], 13)
        taken = self.client.post(f"/signups/{signup.pk}/", self.approval(signup, roll=1))
        self.assertContains(taken, "already exists")
        self.assertContains(self.client.post(f"/signups/{signup.pk}/", self.approval(signup), follow=True), "approved with ID")
        self.assertFalse(SignupRequest.objects.exists())
        student = Student.objects.get(name="Rubaiya Nahar")
        self.client.logout()
        for name in ("rubaiya", student.student_id):  # the chosen username and the student ID both work
            self.assertContains(self.login(name, self.PASSWORD), "Welcome, Rubaiya Nahar")
            self.client.logout()
        self.assertEqual(self.login(student.student_id, "wrong-pass-1").request["PATH_INFO"], "/login/")

    def test_reject_frees_the_username(self):
        self.sign_up()
        self.login("admin", "admin12345")
        self.client.post(f"/signups/{SignupRequest.objects.get().pk}/", {"action": "reject"})
        self.assertFalse(get_user_model().objects.filter(username="rubaiya").exists())
        self.client.logout()
        self.assertContains(self.sign_up(), "will check your sign-up")

    def test_bad_sign_ups_are_refused(self):
        for changes, text in [({"username": "admin"}, "kept for the school"), ({"username": "t015"}, "kept for the school"), ({"username": "20260999"}, "start with a letter"),
                              ({"password2": "Other-1234"}, "different"), ({"password": "12345678", "password2": "12345678"}, "numeric"),
                              ({"guardian_phone": "123"}, "valid Bangladeshi"), ({"date_of_birth": "2030-01-01"}, "in the past"), ({"name": ""}, "required")]:
            self.assertContains(self.sign_up(**changes), text, msg_prefix=str(changes))
        self.assertFalse(SignupRequest.objects.exists())
        self.sign_up(is_staff="1", is_active="1", is_superuser="1")  # extra fields give no extra rights
        user = SignupRequest.objects.get().user
        self.assertEqual((user.is_staff, user.is_superuser, user.is_active), (False, False, False))
        self.assertContains(self.sign_up(username="RUBAIYA"), "already taken")

    def test_registered_student_sets_own_password(self):
        s = Student.objects.get(student_id="20260001")
        data = {"student_id": s.student_id, "date_of_birth": s.date_of_birth.isoformat(), "guardian_phone": s.guardian_phone,
                "password": self.PASSWORD, "password2": self.PASSWORD}
        self.assertContains(self.client.post("/signup/?have=id", data), "already has an account")
        s.user.delete()
        self.assertContains(self.client.post("/signup/?have=id", {**data, "guardian_phone": "01799999999"}), "do not match")
        self.assertContains(self.client.post("/signup/?have=id", data, follow=True), "Your account is ready")
        self.assertContains(self.login(s.student_id, self.PASSWORD), "Welcome")

    def test_guessing_is_limited(self):
        data = {"student_id": "20260001", "date_of_birth": "2014-01-01", "guardian_phone": "01799999999", "password": self.PASSWORD, "password2": self.PASSWORD}
        for _ in range(10):
            self.assertContains(self.client.post("/signup/?have=id", data), "do not match")
        self.assertContains(self.client.post("/signup/?have=id", data, follow=True), "Too many tries")

    def test_link_to_a_student_the_office_already_registered(self):
        s = Student.objects.get(student_id="20260001")
        s.user.delete()
        self.sign_up(name=s.name, date_of_birth=s.date_of_birth.isoformat(), guardian_phone=s.guardian_phone)
        signup, n = SignupRequest.objects.get(), Student.objects.count()
        self.login("admin", "admin12345")
        self.assertContains(self.client.get(f"/signups/{signup.pk}/"), "Already registered without a login")
        self.client.post(f"/signups/{signup.pk}/", {"action": "link", "student": s.pk})
        self.client.logout()
        self.assertEqual(Student.objects.count(), n)
        self.assertContains(self.login("rubaiya", self.PASSWORD), f"Welcome, {s.name}")

    def test_admin_makes_teacher_with_name_and_password_only(self):
        self.login("admin", "admin12345")
        self.assertRedirects(self.client.get("/admin/sms/teacher/add/"), "/teachers/new/")
        page = self.client.post("/teachers/new/", {"name": "Karim Uddin", "designation": "Assistant Teacher", "joining_date": "2026-12-22",
                                                   "is_active": "on", "password": self.PASSWORD}, follow=True)
        self.assertContains(page, "Username: t015")
        t = Teacher.objects.get(name="Karim Uddin")
        self.client.logout()
        self.assertContains(self.login("t015", self.PASSWORD), "Karim Uddin")
        self.assertEqual(self.client.get("/signups/").status_code, 403)
        self.client.logout()
        self.login("admin", "admin12345")
        self.client.post(f"/teachers/{t.pk}/edit/", {"name": t.name, "designation": t.designation, "joining_date": "2026-12-22", "is_active": "on", "password": "New-Pass-55"})
        self.client.logout()
        self.assertContains(self.login("t015", "New-Pass-55"), "Karim Uddin")


class BackupTests(TransactionTestCase):
    """Real backups and restores, in a temporary folder."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        override = override_settings(BACKUP_DIR=Path(self.tmp, "backups"), MEDIA_ROOT=Path(self.tmp, "media"), AUTO_DAILY_BACKUP=False)
        override.enable()
        self.addCleanup(override.disable)
        call_command("seed_demo", verbosity=0, stdout=io.StringIO())
        Path(self.tmp, "media", "students").mkdir(parents=True)
        self.photo = Path(self.tmp, "media", "students", "a.png")
        self.photo.write_bytes(b"photo")
        self.client.login(username="admin", password="admin12345")

    def restore(self, **data):
        return self.client.post("/backup/restore/", {"password": "admin12345", **data}, follow=True)

    def test_backup_and_restore(self):
        self.client.post("/backup/")
        name = backup.list_backups()[0]["name"]
        student = Student.objects.first()
        Student.objects.filter(pk=student.pk).update(name="Changed later")
        Mark.objects.all().delete()
        self.photo.unlink()

        self.assertContains(self.restore(name=name, password="wrong"), "Wrong password")
        self.assertEqual(Mark.objects.count(), 0)

        self.assertContains(self.restore(name=name), "The backup was restored")
        self.assertEqual(Student.objects.get(pk=student.pk).name, student.name)
        self.assertEqual(Mark.objects.count(), 840)
        self.assertEqual(self.photo.read_bytes(), b"photo")
        self.assertRedirects(self.client.get("/backup/"), "/login/?next=/backup/")  # signed out
        self.assertEqual(ChangeLog.objects.get(action="restored").user.username, "admin")

        # the data from just before the restore was kept, and can itself be restored from a file
        safety = next(b for b in backup.list_backups() if b["kind"] == "before-restore")
        self.assertTrue(self.client.login(username="admin", password="admin12345"))
        r = self.client.get(f"/backup/{safety['name']}/")
        content = b"".join(r.streaming_content)
        r.close()
        self.assertContains(self.restore(file=SimpleUploadedFile("copy.zip", content)), "The backup was restored")
        self.assertEqual(Student.objects.get(pk=student.pk).name, "Changed later")

    def test_bad_files_change_nothing(self):
        good = backup.create().read_bytes()

        def packed(db):
            f = io.BytesIO()
            with zipfile.ZipFile(f, "w") as z:
                z.writestr("backup.json", "{}")
                z.writestr("database.sqlite3", db)
            return f.getvalue()

        other = Path(self.tmp, "other.sqlite3")
        with closing(sqlite3.connect(other)) as con:
            con.execute("CREATE TABLE x (a)")
            con.commit()
        for content in (b"hello", packed(b"not a database" * 100), packed(other.read_bytes()), good[: len(good) // 2]):
            self.assertContains(self.restore(file=SimpleUploadedFile("x.zip", content)), "Nothing was restored")
        self.assertContains(self.restore(name="../db.sqlite3"), "Nothing was restored")
        self.assertEqual(self.client.get("/backup/..%2Fdb.sqlite3/").status_code, 404)
        self.assertEqual(Student.objects.count(), 120)
        self.assertEqual(len(backup.list_backups()), 1)

    def test_daily_backup(self):
        with override_settings(AUTO_DAILY_BACKUP=True, BACKUP_KEEP=2):
            for day in ("20260101", "20260102", "20260103"):
                shutil.copy(backup.create(), Path(self.tmp, "backups", f"school-backup-{day}-080000-daily.zip"))
            self.client.get("/")
            self.client.get("/")
            kinds = [b["kind"] for b in backup.list_backups()]
            self.assertEqual((kinds.count("daily"), kinds.count("manual")), (2, 3))  # today's and the newest old one

    def test_only_admins_reach_backups(self):
        name = backup.create().name
        self.client.logout()
        self.client.login(username="t001", password="teacher12345")
        for url in ("/backup/", f"/backup/{name}/"):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post("/backup/restore/", {"password": "teacher12345", "name": name}).status_code, 403)
