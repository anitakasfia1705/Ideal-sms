from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone

phone_validator = RegexValidator(
    regex=r"^(\+?88)?01[3-9]\d{8}$",
    message="Enter a valid Bangladeshi mobile number, e.g. 01712345678.",
)


class SchoolProfile(models.Model):
    """Single-row table holding the school's identity (editable in Setup)."""

    name = models.CharField(max_length=150)
    name_bn = models.CharField("Name in Bangla", max_length=150, blank=True)
    short_name = models.CharField(max_length=40, blank=True)
    address = models.CharField(max_length=250)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    established = models.PositiveSmallIntegerField(null=True, blank=True)
    motto = models.CharField(max_length=150, blank=True)

    class Meta:
        verbose_name = "School profile"
        verbose_name_plural = "School profile"

    def __str__(self):
        return self.name

    @classmethod
    def get(cls):
        obj = cls.objects.first()
        if obj is None:
            obj = cls.objects.create(name="Your School Name", address="Dhaka, Bangladesh")
        return obj


class AcademicYear(models.Model):
    name = models.CharField(max_length=20, unique=True, help_text="e.g. 2026")
    is_current = models.BooleanField(default=False)

    class Meta:
        ordering = ["-name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_current:
            AcademicYear.objects.exclude(pk=self.pk).update(is_current=False)

    @classmethod
    def current(cls):
        return cls.objects.filter(is_current=True).first() or cls.objects.first()


class Teacher(models.Model):
    GENDER = [("M", "Male"), ("F", "Female")]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="teacher"
    )
    employee_id = models.CharField(max_length=12, unique=True, editable=False)
    name = models.CharField(max_length=120)
    gender = models.CharField(max_length=1, choices=GENDER, blank=True)
    designation = models.CharField(max_length=80, default="Assistant Teacher")
    specialization = models.CharField("Subject specialization", max_length=80, blank=True)
    qualification = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=14, validators=[phone_validator], blank=True)
    email = models.EmailField(blank=True)
    joining_date = models.DateField(default=timezone.localdate)
    address = models.CharField(max_length=250, blank=True)
    photo = models.ImageField(upload_to="teachers/", blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["employee_id"]

    def __str__(self):
        return f"{self.name} ({self.employee_id})"

    def save(self, *args, **kwargs):
        if not self.employee_id:
            last = Teacher.objects.order_by("-id").first()
            n = (last.id if last else 0) + 1
            while Teacher.objects.filter(employee_id=f"T{n:03d}").exists():
                n += 1
            self.employee_id = f"T{n:03d}"
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("teacher_detail", args=[self.pk])

    @property
    def initials(self):
        parts = [p for p in self.name.replace("Md.", "").split() if p]
        return "".join(p[0] for p in parts[:2]).upper()


class ClassLevel(models.Model):
    name = models.CharField(max_length=30, unique=True, help_text="e.g. Class 6")
    order = models.PositiveSmallIntegerField(unique=True, help_text="Used for sorting (6, 7, 8 ...)")

    class Meta:
        ordering = ["order"]

    def __str__(self):
        return self.name


class Section(models.Model):
    class_level = models.ForeignKey(ClassLevel, on_delete=models.CASCADE, related_name="sections")
    name = models.CharField(max_length=20, help_text="e.g. A")
    class_teacher = models.ForeignKey(
        Teacher, null=True, blank=True, on_delete=models.SET_NULL, related_name="sections"
    )

    class Meta:
        ordering = ["class_level__order", "name"]
        unique_together = ("class_level", "name")

    def __str__(self):
        return f"{self.class_level.name} - {self.name}"


class Subject(models.Model):
    class_level = models.ForeignKey(ClassLevel, on_delete=models.CASCADE, related_name="subjects")
    name = models.CharField(max_length=80)
    code = models.CharField(max_length=10)
    full_marks = models.PositiveSmallIntegerField(default=100)
    pass_marks = models.PositiveSmallIntegerField(default=33)

    class Meta:
        ordering = ["class_level__order", "code"]
        unique_together = ("class_level", "code")

    def __str__(self):
        return f"{self.name} ({self.class_level.name})"


class Student(models.Model):
    GENDER = [("M", "Male"), ("F", "Female")]
    STATUS = [("active", "Active"), ("transferred", "Transferred"), ("passed", "Passed out")]
    BLOOD = [(b, b) for b in ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]]
    RELIGION = [
        ("Islam", "Islam"),
        ("Hinduism", "Hinduism"),
        ("Buddhism", "Buddhism"),
        ("Christianity", "Christianity"),
        ("Other", "Other"),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="student"
    )
    student_id = models.CharField(max_length=12, unique=True, editable=False)
    name = models.CharField(max_length=120)
    gender = models.CharField(max_length=1, choices=GENDER)
    date_of_birth = models.DateField()
    blood_group = models.CharField(max_length=3, choices=BLOOD, blank=True)
    religion = models.CharField(max_length=20, choices=RELIGION, default="Islam")
    photo = models.ImageField(upload_to="students/", blank=True)

    father_name = models.CharField(max_length=120)
    mother_name = models.CharField(max_length=120)
    guardian_phone = models.CharField(max_length=14, validators=[phone_validator])
    guardian_email = models.EmailField(blank=True)
    address = models.CharField(max_length=250)

    academic_year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name="students")
    section = models.ForeignKey(Section, on_delete=models.PROTECT, related_name="students")
    roll = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    admission_date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=12, choices=STATUS, default="active")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["section__class_level__order", "section__name", "roll"]
        unique_together = ("academic_year", "section", "roll")

    def __str__(self):
        return f"{self.name} ({self.student_id})"

    def save(self, *args, **kwargs):
        if not self.student_id:
            prefix = str(self.admission_date.year)
            last = (
                Student.objects.filter(student_id__startswith=prefix).order_by("-student_id").first()
            )
            seq = int(last.student_id[len(prefix):]) + 1 if last else 1
            self.student_id = f"{prefix}{seq:04d}"
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("student_detail", args=[self.pk])

    @property
    def initials(self):
        parts = [p for p in self.name.split() if p]
        return "".join(p[0] for p in parts[:2]).upper()


class SignupRequest(models.Model):
    """A new student waiting for the office. The login exists but stays inactive until it is approved."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="signup_request")
    name = models.CharField("Full name", max_length=120)
    gender = models.CharField(max_length=1, choices=Student.GENDER)
    date_of_birth = models.DateField()
    father_name = models.CharField("Father's name", max_length=120)
    mother_name = models.CharField("Mother's name", max_length=120)
    guardian_phone = models.CharField("Guardian mobile", max_length=14, validators=[phone_validator])
    address = models.CharField(max_length=250)
    class_level = models.ForeignKey(ClassLevel, verbose_name="Class", on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.name} ({self.class_level})"


class TeachingAssignment(models.Model):
    """Which teacher teaches a subject in a section. Only that teacher may enter its marks."""

    teacher = models.ForeignKey(Teacher, on_delete=models.CASCADE, related_name="assignments")
    section = models.ForeignKey(Section, on_delete=models.CASCADE, related_name="assignments")
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="assignments")

    class Meta:
        ordering = ["section__class_level__order", "section__name", "subject__code"]
        unique_together = ("section", "subject")

    def __str__(self):
        return f"{self.section}, {self.subject.name}"

    def clean(self):
        if self.section_id and self.subject_id and self.section.class_level_id != self.subject.class_level_id:
            raise ValidationError("The subject belongs to a different class than the section.")


class Attendance(models.Model):
    PRESENT, ABSENT, LATE = "P", "A", "L"
    STATUS = [(PRESENT, "Present"), (ABSENT, "Absent"), (LATE, "Late")]

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="attendance")
    date = models.DateField()
    status = models.CharField(max_length=1, choices=STATUS, default=PRESENT)
    marked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("student", "date")
        ordering = ["-date", "student__roll"]
        indexes = [models.Index(fields=["date"])]

    def __str__(self):
        return f"{self.student.student_id} {self.date} {self.status}"


class Exam(models.Model):
    name = models.CharField(max_length=80, help_text="e.g. Half Yearly Examination")
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.CASCADE, related_name="exams")
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["-academic_year__name", "-start_date"]
        unique_together = ("name", "academic_year")

    def __str__(self):
        return f"{self.name} {self.academic_year}"


class Mark(models.Model):
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="marks")
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="marks")
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="marks")
    marks = models.DecimalField(max_digits=5, decimal_places=1, validators=[MinValueValidator(Decimal("0"))])
    entered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("exam", "student", "subject")

    def __str__(self):
        return f"{self.student.student_id} {self.subject.code} {self.marks}"


class Notice(models.Model):
    CATEGORY = [
        ("exam", "Examination"), ("holiday", "Holiday"), ("event", "Event"),
        ("academic", "Academic"), ("general", "General"),
    ]

    title = models.CharField(max_length=150)
    body = models.TextField()
    category = models.CharField(max_length=10, choices=CATEGORY, default="general")
    published_on = models.DateField(default=timezone.localdate)
    is_pinned = models.BooleanField("Pin to top", default=False)
    is_published = models.BooleanField("Visible to everyone", default=True)

    class Meta:
        ordering = ["-is_pinned", "-published_on", "-id"]

    def __str__(self):
        return self.title

    @classmethod
    def visible(cls):
        return cls.objects.filter(is_published=True, published_on__lte=timezone.localdate())


class FAQ(models.Model):
    """A ready answer for the chatbot. Edited in Academic setup, no code needed."""

    question = models.CharField(max_length=200)
    keywords = models.TextField(
        help_text="Words or phrases that should trigger this answer, separated by commas. "
        "Bangla, English and Banglish all work."
    )
    answer = models.TextField()
    answer_bn = models.TextField("Answer in Bangla", blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["question"]
        verbose_name = "Chatbot answer"
        verbose_name_plural = "Chatbot answers"

    def __str__(self):
        return self.question


class ChatMessage(models.Model):
    """One question to the chatbot and the reply it gave."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="chat_messages"
    )
    question = models.CharField(max_length=500)
    reply = models.TextField()
    answered = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return self.question[:60]


class HelpQuestion(models.Model):
    """A question a student sent to the school office for a person to answer."""

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="help_questions")
    text = models.CharField(max_length=500)
    reply = models.TextField(blank=True)
    replied_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    replied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return self.text[:60]


class ChangeLog(models.Model):
    """One changed value. Written by sms/history.py and never edited."""

    ACTION = [("created", "Created"), ("updated", "Changed"), ("deleted", "Deleted"), ("restored", "Restored")]

    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    user_name = models.CharField(max_length=150)  # kept even if the account is deleted
    action = models.CharField(max_length=10, choices=ACTION)
    area = models.CharField(max_length=40, db_index=True)
    record = models.CharField(max_length=250)
    field = models.CharField(max_length=60, blank=True)
    old_value = models.TextField(blank=True)
    new_value = models.TextField(blank=True)

    class Meta:
        ordering = ["-id"]
        verbose_name = "Change history entry"
        verbose_name_plural = "Change history"

    def __str__(self):
        return f"{self.get_action_display()} {self.area}: {self.record}"
