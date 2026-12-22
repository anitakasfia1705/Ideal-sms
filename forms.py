import difflib
import re

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import AcademicYear, Exam, Notice, Section, SignupRequest, Student, Teacher

User = get_user_model()


def _style(form):
    """Give every widget a consistent CSS class."""
    for field in form.fields.values():
        w = field.widget
        if isinstance(w, (forms.CheckboxInput,)):
            w.attrs["class"] = "check"
        elif isinstance(w, forms.FileInput):
            w.attrs["class"] = "input"
        else:
            w.attrs["class"] = (w.attrs.get("class", "") + " input").strip()


def similar_students(name, date_of_birth, guardian_phone, exclude=None):
    """Existing students who are probably the same person. Twins (same phone, other name) do not match."""
    def clean(text):
        return " ".join(text.lower().replace(".", " ").split())

    def digits(number):
        return number[-11:]

    name, found = clean(name), []
    near = Student.objects.filter(Q(date_of_birth=date_of_birth) | Q(guardian_phone__endswith=digits(guardian_phone)))
    for s in near.exclude(pk=exclude).select_related("section__class_level"):
        likeness = difflib.SequenceMatcher(None, name, clean(s.name)).ratio()
        same_both = s.date_of_birth == date_of_birth and digits(s.guardian_phone) == digits(guardian_phone)
        if likeness == 1 or (same_both and likeness >= 0.8):
            found.append(s)
    return found


class StudentForm(forms.ModelForm):
    duplicates = ()  # filled by clean() and listed on the page
    password = forms.CharField(
        label="Portal password", required=False, strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    class Meta:
        model = Student
        exclude = ["user", "student_id", "created_at"]
        widgets = {
            "date_of_birth": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "admission_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "address": forms.TextInput(attrs={"placeholder": "House, road, area, Dhaka"}),
            "guardian_phone": forms.TextInput(attrs={"placeholder": "01XXXXXXXXX"}),
        }
        labels = {
            "name": "Full name",
            "father_name": "Father's name",
            "mother_name": "Mother's name",
            "guardian_phone": "Guardian mobile",
            "guardian_email": "Guardian email (optional)",
            "roll": "Class roll",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.fields["academic_year"].initial = AcademicYear.current()
        self.fields["section"].queryset = Section.objects.select_related("class_level")
        self.fields["password"].help_text = (
            "Leave empty to keep the current password." if self.instance.user_id
            else "Set one (8+ characters) to let the student sign in with their student ID."
        )
        _style(self)

    def clean(self):
        data = super().clean()
        parts = [data.get(k) for k in ("name", "date_of_birth", "guardian_phone")]
        identity_changed = not self.instance.pk or {"name", "date_of_birth", "guardian_phone"} & set(self.changed_data)
        if all(parts) and identity_changed and not self.data.get("confirm_different"):
            self.duplicates = similar_students(*parts, exclude=self.instance.pk)
            if self.duplicates:
                self.add_error(None, "Nothing was saved. This student may already be registered.")
        return data

    def clean_password(self):
        pw = self.cleaned_data["password"]
        if pw:
            validate_password(pw)
        return pw

    def save(self, commit=True):
        student = super().save(commit=False)
        student.save()
        pw = self.cleaned_data["password"]
        if pw and not student.user:
            student.user = User.objects.create_user(username=student.student_id, password=pw)
            student.save(update_fields=["user"])
        elif pw:
            student.user.set_password(pw)
        if student.user:
            student.user.is_active = student.status == "active"
            student.user.save()
        return student

    def clean_date_of_birth(self):
        dob = self.cleaned_data["date_of_birth"]
        if dob >= timezone.localdate():
            raise forms.ValidationError("Date of birth must be in the past.")
        return dob


class TeacherForm(forms.ModelForm):
    class Meta:
        model = Teacher
        exclude = ["user", "employee_id", "created_at"]
        widgets = {
            "joining_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "phone": forms.TextInput(attrs={"placeholder": "01XXXXXXXXX"}),
        }
        labels = {"name": "Full name"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["gender"].choices = [("", "Not given"), *Teacher.GENDER]
        _style(self)


class TeacherUpdateForm(TeacherForm):
    """The office can also set a new password, e.g. when a teacher has forgotten the old one."""

    password = forms.CharField(
        label="New password", required=False, strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="Leave empty to keep the current password.",
    )

    def clean_password(self):
        pw = self.cleaned_data["password"]
        if pw:
            validate_password(pw)
        return pw

    def save(self, commit=True):
        teacher = super().save()
        pw = self.cleaned_data["password"]
        if pw and not teacher.user:
            teacher.user = User.objects.create_user(username=teacher.employee_id.lower(), password=pw, email=teacher.email)
            teacher.save(update_fields=["user"])
        elif pw:
            teacher.user.set_password(pw)
        if teacher.user:
            teacher.user.is_active = teacher.is_active
            teacher.user.save()
        return teacher


class TeacherCreateForm(TeacherForm):
    password = forms.CharField(
        strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="At least 8 characters. Give it to the teacher together with the username shown after saving.",
    )

    def clean_password(self):
        pw = self.cleaned_data["password"]
        validate_password(pw)
        return pw

    def save(self, commit=True):
        teacher = super().save(commit=False)
        teacher.save()  # generates employee_id
        user = User.objects.create_user(
            username=teacher.employee_id.lower(),
            password=self.cleaned_data["password"],
            first_name=teacher.name.split()[0] if teacher.name else "",
            email=teacher.email,
        )
        teacher.user = user
        teacher.save(update_fields=["user"])
        return teacher


class ExamForm(forms.ModelForm):
    class Meta:
        model = Exam
        fields = ["name", "academic_year", "start_date", "end_date"]
        widgets = {
            "start_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "end_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.fields["academic_year"].initial = AcademicYear.current()
        _style(self)


class NoticeForm(forms.ModelForm):
    class Meta:
        model = Notice
        fields = ["title", "category", "published_on", "body", "is_pinned", "is_published"]
        widgets = {
            "published_on": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "body": forms.Textarea(attrs={"rows": 6}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)


# ------------------------------------------------------------------ sign in and sign up
class LoginForm(AuthenticationForm):
    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "Incorrect username or password. Check both and try again.",
        "waiting": "Your sign-up is waiting for the school office. You can sign in after it is approved.",
    }

    def get_invalid_login_error(self):
        """Say that an account is waiting, but only to someone who knows its password."""
        waiting = User.objects.filter(
            username=self.cleaned_data.get("username"), is_active=False, signup_request__isnull=False).first()
        code = "waiting" if waiting and waiting.check_password(self.cleaned_data.get("password")) else "invalid_login"
        return forms.ValidationError(self.error_messages[code], code=code)


class _NewPassword(forms.Form):
    """Password typed twice, checked by the site's password rules."""

    password = forms.CharField(
        strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}), help_text="At least 8 characters, not only numbers.")
    password2 = forms.CharField(
        label="Password again", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def clean_password(self):
        pw = self.cleaned_data["password"]
        validate_password(pw)
        return pw

    def clean_password2(self):
        pw = self.cleaned_data["password2"]
        if self.cleaned_data.get("password") and pw != self.cleaned_data["password"]:
            raise forms.ValidationError("The two passwords are different.")
        return pw


class SignupForm(_NewPassword, forms.ModelForm):
    """A new student, not yet in the school's records."""

    username = forms.CharField(
        min_length=4, max_length=30, help_text="4 to 30 letters or numbers, starting with a letter. You sign in with it.",
        widget=forms.TextInput(attrs={"autocomplete": "username", "autocapitalize": "none"}))
    field_order = [
        "name", "gender", "date_of_birth", "class_level", "father_name", "mother_name", "guardian_phone", "address",
        "username", "password", "password2",
    ]

    class Meta:
        model = SignupRequest
        exclude = ["user", "created_at"]
        widgets = {
            "date_of_birth": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "guardian_phone": forms.TextInput(attrs={"placeholder": "01XXXXXXXXX"}),
            "address": forms.TextInput(attrs={"placeholder": "House, road, area, Dhaka"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)

    def clean_username(self):
        name = self.cleaned_data["username"].lower()
        if not re.fullmatch(r"[a-z][a-z0-9._]*", name):
            raise forms.ValidationError("Use English letters, numbers, dot or underscore, and start with a letter.")
        if re.fullmatch(r"t\d+", name) or name in ("admin", "administrator", "root", "teacher", "office"):
            raise forms.ValidationError("This username is kept for the school. Choose another one.")
        if User.objects.filter(username__iexact=name).exists():
            raise forms.ValidationError("This username is already taken. Choose another one.")
        return name

    def clean_date_of_birth(self):
        dob = self.cleaned_data["date_of_birth"]
        if dob >= timezone.localdate():
            raise forms.ValidationError("Date of birth must be in the past.")
        return dob

    @transaction.atomic
    def save(self, commit=True):
        signup = super().save(commit=False)
        signup.user = User.objects.create_user(
            username=self.cleaned_data["username"], password=self.cleaned_data["password"], is_active=False)
        signup.save()
        return signup


class ActivateForm(_NewPassword):
    """A student who is already in the records and only needs a password."""

    student_id = forms.CharField(label="Student ID", max_length=12)
    date_of_birth = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    guardian_phone = forms.CharField(
        label="Guardian mobile", max_length=14, help_text="The number given to the school at admission",
        widget=forms.TextInput(attrs={"placeholder": "01XXXXXXXXX"}))
    field_order = ["student_id", "date_of_birth", "guardian_phone", "password", "password2"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        student = Student.objects.filter(
            student_id=data["student_id"].strip(), date_of_birth=data["date_of_birth"], status="active").first()
        if student is None or student.guardian_phone[-11:] != data["guardian_phone"].strip()[-11:]:
            raise forms.ValidationError("These details do not match a student record. Check them, or ask the school office.")
        if student.user_id:
            raise forms.ValidationError("This student already has an account. Sign in, or ask the school office for a new password.")
        self.student = student
        return data

    @transaction.atomic
    def save(self):
        self.student.user = User.objects.create_user(username=self.student.student_id, password=self.cleaned_data["password"])
        self.student.save(update_fields=["user"])
        return self.student


class ApproveForm(StudentForm):
    """The normal registration form, filled from a sign-up. The student has already chosen a password."""

    def __init__(self, *args, signup, **kwargs):
        self.signup = signup
        fields = ("name", "gender", "date_of_birth", "father_name", "mother_name", "guardian_phone", "address")
        year = AcademicYear.current()
        free = []
        for sec in Section.objects.filter(class_level=signup.class_level).select_related("class_level"):
            last = Student.objects.filter(section=sec, academic_year=year).order_by("-roll").first()
            free.append((last.roll + 1 if last else 1, sec))
        initial = {f: getattr(signup, f) for f in fields}
        if free:
            roll, sec = min(free, key=lambda x: x[0])
            initial.update(roll=roll, section=sec)
        super().__init__(*args, initial=initial, **kwargs)
        del self.fields["password"]
        self.fields["section"].help_text = f"The student asked for {signup.class_level}."
        self.fields["roll"].help_text = "Next free: " + ", ".join(f"{sec} {n}" for n, sec in free) if free else ""

    @transaction.atomic
    def save(self, commit=True):
        self.cleaned_data["password"] = ""
        self.instance.user = self.signup.user
        student = super().save()
        self.signup.delete()
        return student
