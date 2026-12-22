import datetime
import logging
import tempfile
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.core.cache import cache
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.static import serve

from . import backup, history
from .access import (
    admin_required, attendance_sections, marks_pairs, role_of, staff_required, student_required,
)
from .forms import (
    ActivateForm, ApproveForm, ExamForm, NoticeForm, SignupForm, StudentForm, TeacherCreateForm, TeacherUpdateForm,
    similar_students,
)
from .models import (
    AcademicYear, Attendance, ChangeLog, ChatMessage, ClassLevel, Exam, HelpQuestion, Mark, Notice, Section,
    SignupRequest, Student, Subject, Teacher, TeachingAssignment,
)
from .chatbot import Assistant
from .utils import GRADE_SCALE, compile_results

logger = logging.getLogger(__name__)


STUDENT_SECTIONS = {
    "name": "Personal information",
    "father_name": "Guardian information",
    "academic_year": "Academic placement",
    "password": "Student portal",
}
TEACHER_SECTIONS = {
    "name": "Personal information",
    "designation": "Professional information",
    "phone": "Contact",
    "password": "Login",
}


def _date(value, default):
    try:
        return datetime.date.fromisoformat(value)
    except (TypeError, ValueError):
        return default


def _paginate(request, qs, per_page=15):
    page = Paginator(qs, per_page).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return page, params.urlencode()


# --------------------------------------------------------------------- dashboard
def _latest_marked_exam():
    """The newest exam that has marks, so result screens never open empty."""
    return Exam.objects.filter(marks__isnull=False).distinct().order_by("-start_date").first()


def _is_school_day(d):
    return d.weekday() not in (4, 5)  # Friday and Saturday are the weekend


def _register(sections, days, today):
    """Rows of the attendance register: one per section, one cell per school day."""
    data = {
        (r["student__section"], r["date"]): r
        for r in Attendance.objects.filter(date__in=days)
        .values("student__section", "date")
        .annotate(total=Count("id"), absent=Count("id", filter=Q(status="A")))
        .order_by()
    }
    rows = []
    for sec in sections:
        cells = []
        for d in days:
            r = data.get((sec.id, d))
            if not r:
                cells.append({"date": d, "rate": None, "today": d == today})
                continue
            missing = r["absent"] * 100 / r["total"]
            shade = sum(missing >= limit for limit in (5, 12, 20, 30))
            cells.append({"date": d, "rate": round(100 - missing), "absent": r["absent"], "total": r["total"], "shade": shade})
        rows.append({"section": sec, "cells": cells})
    return rows


def _line_chart(points, width=640, height=292):
    """Geometry for the attendance line. The axis starts just below the lowest value."""
    if len(points) < 2:
        return None
    low = max(0, int(min(p["rate"] for p in points) // 5) * 5 - 5)
    left, right, top, bottom = 40, 12, 14, 28
    w, h = width - left - right, height - top - bottom
    y = lambda v: round(top + h * (100 - v) / (100 - low), 1)
    for i, p in enumerate(points):
        p["x"] = round(left + w * i / (len(points) - 1), 1)
        p["y"] = y(p["rate"])
        p["label"] = i % 4 == 0 or i == len(points) - 1
    if len(points) > 4 and (len(points) - 1) % 4 in (1, 2):  # keep the last two date labels apart
        points[(len(points) - 1) // 4 * 4]["label"] = False
    step = 5 if 100 - low <= 25 else 10 if 100 - low <= 50 else 25
    return {
        "width": width, "height": height, "points": points, "left": left, "end": width - right, "base": height - bottom,
        "path": " ".join(f"{p['x']},{p['y']}" for p in points),
        "ticks": [{"v": v, "y": y(v)} for v in range(100, low - 1, -step)],
        "band": round(w / (len(points) - 1), 1), "last": points[-1],
    }


def _exam_overview(exam, sections):
    """Grades, subject averages, merit list and per-class GPA for one exam."""
    grades = {g: 0 for g in ("A+", "A", "A-", "B", "C", "D", "F")}
    subjects, merit, by_class = {}, [], {}
    for sec in sections:
        for r in compile_results(exam, sec)[1]:
            for c in r["cells"]:
                if c["marks"] is not None:
                    subjects.setdefault(c["subject"].name, []).append(float(c["marks"]) * 100 / c["subject"].full_marks)
            if not r["complete"]:
                continue
            grades[r["letter"]] += 1
            merit.append(r)
            by_class.setdefault(sec.class_level_id, []).append(r)
    done = sum(grades.values())
    top = max(grades.values()) or 1
    merit.sort(key=lambda r: (-r["gpa"], -r["total"]))
    return {
        "exam": exam, "done": done,
        "pass_rate": round((done - grades["F"]) * 100 / done) if done else None,
        "grades": [{"letter": g, "n": n, "pct": round(n * 100 / top), "share": round(n * 100 / done) if done else 0} for g, n in grades.items()],
        "subjects": sorted(({"name": k, "avg": round(sum(v) / len(v), 1)} for k, v in subjects.items()), key=lambda x: -x["avg"]),
        "merit": merit[:7],
        "by_class": {k: round(sum(1 for r in v if r["passed"]) * 100 / len(v)) for k, v in by_class.items()},
    }


@login_required
def dashboard(request):
    role = role_of(request.user)
    if role == "student":
        return redirect("portal")
    if not role:
        raise PermissionDenied("This account is not linked to a teacher or student record.")

    if role == "admin" and settings.AUTO_DAILY_BACKUP:
        try:
            backup.make_daily()
        except Exception:  # a full disk must not lock the office out of the dashboard
            logger.exception("Automatic backup failed")
            messages.error(request, "Today's automatic backup failed. Open Backup and restore to try again.")

    year, today = AcademicYear.current(), timezone.localdate()
    students = Student.objects.filter(status="active", academic_year=year)
    sections = list(Section.objects.select_related("class_level", "class_teacher"))

    recorded = list(
        Attendance.objects.filter(date__lte=today, student__in=students).values("date")
        .annotate(total=Count("id"), absent=Count("id", filter=Q(status="A")), late=Count("id", filter=Q(status="L")))
        .order_by("-date")[:20]
    )
    for r in recorded:
        r["rate"] = round((r["total"] - r["absent"]) * 100 / r["total"], 1)
    latest = recorded[0] if recorded else None

    days = sorted(r["date"] for r in recorded[:9])
    if _is_school_day(today) and today not in days:
        days = days[-8:] + [today]

    exam = _latest_marked_exam()
    overview = _exam_overview(exam, sections) if exam else None

    recent_exam = Exam.objects.filter(academic_year=year, start_date__lte=today).order_by("-start_date").first()
    marks_progress = None
    if recent_exam:
        n_subjects = dict(ClassLevel.objects.annotate(n=Count("subjects")).values_list("id", "n"))
        expected = sum(n_subjects[c] for c in students.values_list("section__class_level_id", flat=True))
        entered = Mark.objects.filter(exam=recent_exam, student__in=students).count()
        marks_progress = {"exam": recent_exam, "entered": entered, "expected": expected,
                          "pct": round(entered * 100 / expected) if expected else 0}

    absentees = list(
        students.select_related("section__class_level")
        .annotate(days=Count("attendance"), absent=Count("attendance", filter=Q(attendance__status="A")))
        .filter(absent__gt=0).order_by("-absent", "section__class_level__order")[:6]
    )
    for s in absentees:
        s.rate = round((s.days - s.absent) * 100 / s.days)

    rates = {
        r["student__section__class_level"]: round((r["total"] - r["absent"]) * 100 / r["total"])
        for r in Attendance.objects.filter(student__in=students).values("student__section__class_level")
        .annotate(total=Count("id"), absent=Count("id", filter=Q(status="A"))).order_by()
    }
    classes = list(ClassLevel.objects.annotate(
        boys=Count("sections__students", filter=Q(sections__students__in=students, sections__students__gender="M")),
        girls=Count("sections__students", filter=Q(sections__students__in=students, sections__students__gender="F")),
    ))
    for c in classes:
        c.n = c.boys + c.girls
        c.boys_pct = round(c.boys * 100 / c.n) if c.n else 0
        c.rate = rates.get(c.id)
        c.pass_rate = overview["by_class"].get(c.id) if overview else None

    n, boys = students.count(), students.filter(gender="M").count()
    hour = timezone.localtime().hour
    return render(request, "sms/dashboard.html", {
        "greeting": "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening",
        "open_sections": set(attendance_sections(request.user).values_list("id", flat=True)),
        "today": today, "n_students": n, "n_male": boys, "n_female": n - boys,
        "boys_pct": round(boys * 100 / n) if n else 0,
        "n_teachers": Teacher.objects.filter(is_active=True).count(), "n_sections": len(sections),
        "latest": latest, "days": days, "register": _register(sections, days, today),
        "chart": _line_chart([{"date": r["date"], "rate": r["rate"], "absent": r["absent"]} for r in reversed(recorded)]),
        "overview": overview, "marks_progress": marks_progress, "absentees": absentees, "classes": classes,
        "recent_students": Student.objects.select_related("section__class_level").order_by("-id")[:5],
        "notices": Notice.visible()[:4],
        "open_questions": HelpQuestion.objects.filter(replied_at=None).select_related("student__section__class_level")[:4],
    })


# ---------------------------------------------------------------------- students
@staff_required
def student_list(request):
    qs = Student.objects.select_related("section__class_level", "academic_year")
    q = request.GET.get("q", "").strip()
    section = request.GET.get("section", "")
    status = request.GET.get("status", "")
    if q:
        qs = qs.filter(
            Q(name__icontains=q) | Q(student_id__icontains=q) | Q(guardian_phone__icontains=q)
            | Q(father_name__icontains=q)
        )
    if section.isdigit():
        qs = qs.filter(section_id=section)
    if status:
        qs = qs.filter(status=status)
    page, qs_params = _paginate(request, qs)
    return render(
        request,
        "sms/student_list.html",
        {
            "page": page,
            "qs_params": qs_params,
            "q": q,
            "section_sel": section,
            "status_sel": status,
            "sections": Section.objects.select_related("class_level"),
            "total": qs.count(),
        },
    )


@admin_required
def student_create(request):
    form = StudentForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        student = form.save()
        messages.success(request, f"{student.name} registered with ID {student.student_id}.")
        return redirect(student)
    return render(request, "sms/student_form.html", {"form": form, "title": "Register new student", "section_breaks": STUDENT_SECTIONS})


@admin_required
def student_update(request, pk):
    student = get_object_or_404(Student, pk=pk)
    form = StudentForm(request.POST or None, request.FILES or None, instance=student)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Student information updated.")
        return redirect(student)
    return render(
        request,
        "sms/student_form.html",
        {"form": form, "title": f"Edit {student.name}", "student": student, "section_breaks": STUDENT_SECTIONS},
    )


@admin_required
def student_delete(request, pk):
    student = get_object_or_404(Student, pk=pk)
    if request.method == "POST":
        name = student.name
        if student.user:
            student.user.delete()
        student.delete()
        messages.success(request, f"{name} and all linked attendance and marks were deleted.")
        return redirect("student_list")
    return render(
        request,
        "sms/confirm_delete.html",
        {"object": student, "kind": "student", "cancel_url": student.get_absolute_url()},
    )


def _student_record(student):
    """Attendance and results shown on the staff profile page and in the student's own portal."""
    att = student.attendance.all()
    counts = {k: att.filter(status=k).count() for k in "PAL"}
    days = sum(counts.values())
    results = []
    for exam in Exam.objects.filter(academic_year=student.academic_year):
        row = next((r for r in compile_results(exam, student.section)[1] if r["student"].id == student.id), None)
        if row and any(c["marks"] is not None for c in row["cells"]):
            for c in row["cells"]:
                c["pct"] = round(c["marks"] * 100 / c["subject"].full_marks) if c["marks"] is not None else 0
            results.append({"exam": exam, "row": row})
    return {
        "s": student, "counts": counts, "days": days,
        "rate": round((counts["P"] + counts["L"]) * 100 / days) if days else None,
        "recent_att": list(att[:20])[::-1], "results": results,
    }


@staff_required
def student_detail(request, pk):
    student = get_object_or_404(
        Student.objects.select_related("section__class_level", "section__class_teacher", "academic_year"), pk=pk
    )
    return render(request, "sms/student_detail.html", _student_record(student))


# ---------------------------------------------------------------------- teachers
@staff_required
def teacher_list(request):
    qs = Teacher.objects.prefetch_related("sections__class_level")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(name__icontains=q) | Q(employee_id__icontains=q) | Q(specialization__icontains=q)
        )
    page, qs_params = _paginate(request, qs, 12)
    return render(request, "sms/teacher_list.html", {"page": page, "qs_params": qs_params, "q": q})


@admin_required
def teacher_create(request):
    form = TeacherCreateForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        teacher = form.save()
        messages.success(
            request,
            f"{teacher.name} can now sign in. Username: {teacher.user.username}. Password: the one you just set.",
        )
        return redirect(teacher)
    return render(request, "sms/teacher_form.html", {"form": form, "title": "Register new teacher", "section_breaks": TEACHER_SECTIONS})


@admin_required
def teacher_update(request, pk):
    teacher = get_object_or_404(Teacher, pk=pk)
    form = TeacherUpdateForm(request.POST or None, request.FILES or None, instance=teacher)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Teacher information updated.")
        return redirect(teacher)
    return render(
        request,
        "sms/teacher_form.html",
        {"form": form, "title": f"Edit {teacher.name}", "teacher": teacher, "section_breaks": TEACHER_SECTIONS},
    )


@admin_required
def teacher_delete(request, pk):
    teacher = get_object_or_404(Teacher, pk=pk)
    if request.method == "POST":
        name = teacher.name
        if teacher.user:
            teacher.user.delete()
        teacher.delete()
        messages.success(request, f"{name} was removed.")
        return redirect("teacher_list")
    return render(
        request,
        "sms/confirm_delete.html",
        {"object": teacher, "kind": "teacher", "cancel_url": teacher.get_absolute_url()},
    )


@staff_required
def teacher_detail(request, pk):
    teacher = get_object_or_404(Teacher, pk=pk)
    return render(
        request,
        "sms/teacher_detail.html",
        {"t": teacher, "class_sections": [
            {"section": sec, "students": sec.students.filter(status="active", academic_year=AcademicYear.current())}
            for sec in teacher.sections.select_related("class_level")
        ], "assignments": teacher.assignments.select_related("section__class_level", "subject")},
    )


# -------------------------------------------------------------------- attendance
@staff_required
def attendance_take(request):
    today = timezone.localdate()
    date = _date(request.GET.get("date"), today)
    section = None
    sid = request.GET.get("section", "")
    allowed = attendance_sections(request.user)
    if sid.isdigit():
        section = allowed.filter(pk=sid).first()
        if section is None and Section.objects.filter(pk=sid).exists():
            raise PermissionDenied("Only the class teacher or an administrator can take attendance for this section.")

    students, existing = [], {}
    if section:
        students = list(
            Student.objects.filter(section=section, status="active", academic_year=AcademicYear.current())
        )
        existing = {a.student_id: a.status for a in Attendance.objects.filter(date=date, student__in=students)}

        if request.method == "POST":
            if date > today:
                messages.error(request, "Attendance cannot be marked for a future date.")
            else:
                for st in students:
                    status = request.POST.get(f"s_{st.id}")
                    if status in ("P", "A", "L") and status != existing.get(st.id):
                        Attendance.objects.update_or_create(
                            student=st, date=date, defaults={"status": status, "marked_by": request.user}
                        )
                messages.success(request, f"Attendance saved for {section} on {date:%d %b %Y}.")
                return redirect(f"{request.path}?section={section.id}&date={date.isoformat()}")

    overview = []
    if not section:
        done = {
            r["student__section"]: r
            for r in Attendance.objects.filter(date=date).values("student__section")
            .annotate(total=Count("id"), absent=Count("id", filter=Q(status="A"))).order_by()
        }
        active = Q(students__status="active", students__academic_year=AcademicYear.current())
        for sec in allowed.annotate(n=Count("students", filter=active)):
            r = done.get(sec.id)
            overview.append({"section": sec, "done": r, "rate": round((r["total"] - r["absent"]) * 100 / r["total"]) if r else None})

    rows = [{"student": s, "status": existing.get(s.id, "")} for s in students]
    return render(
        request,
        "sms/attendance_take.html",
        {
            "sections": allowed,
            "section": section,
            "date": date,
            "rows": rows,
            "already": bool(existing),
            "is_weekend": not _is_school_day(date),
            "overview": overview,
            "n_done": sum(1 for o in overview if o["done"]),
            "today": today,
        },
    )


@staff_required
def attendance_report(request):
    today = timezone.localdate()
    start = _date(request.GET.get("from"), today.replace(day=1))
    end = _date(request.GET.get("to"), today)
    sid = request.GET.get("section", "")
    section = Section.objects.select_related("class_level").filter(pk=sid).first() if sid.isdigit() else Section.objects.select_related("class_level").first()

    rows, days = [], 0
    if section:
        students = Student.objects.filter(section=section, status="active")
        att = Attendance.objects.filter(student__in=students, date__range=(start, end))
        days = att.values("date").distinct().count()
        by_student = {}
        for sid_, status, n in att.values_list("student_id", "status").annotate(n=Count("id")):
            by_student.setdefault(sid_, {})[status] = n
        for st in students:
            c = by_student.get(st.id, {})
            p, a, l = c.get("P", 0), c.get("A", 0), c.get("L", 0)
            total = p + a + l
            rows.append(
                {
                    "student": st, "p": p, "a": a, "l": l,
                    "rate": round((p + l) * 100 / total) if total else None,
                }
            )
    return render(
        request,
        "sms/attendance_report.html",
        {
            "sections": Section.objects.select_related("class_level"),
            "section": section, "start": start, "end": end, "rows": rows, "days": days,
        },
    )


# ------------------------------------------------------------------------- exams
@staff_required
def exam_list(request):
    exams = list(Exam.objects.select_related("academic_year").annotate(n_marks=Count("marks")))
    n_subjects = dict(ClassLevel.objects.annotate(n=Count("subjects")).values_list("id", "n"))
    for e in exams:
        active = Student.objects.filter(status="active", academic_year=e.academic_year)
        e.expected = sum(n_subjects[c] for c in active.values_list("section__class_level_id", flat=True))
        e.pct = min(100, round(e.n_marks * 100 / e.expected)) if e.expected else 0
    return render(request, "sms/exam_list.html", {"exams": exams, "scale": GRADE_SCALE})


@admin_required
def exam_create(request):
    form = ExamForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        exam = form.save()
        messages.success(request, f"{exam} created. You can now enter marks.")
        return redirect("exam_list")
    return render(request, "sms/exam_form.html", {"form": form})


@staff_required
def marks_entry(request):
    exam = Exam.objects.filter(pk=request.GET.get("exam")).first() if request.GET.get("exam", "").isdigit() else None
    section = Section.objects.select_related("class_level").filter(pk=request.GET.get("section")).first() if request.GET.get("section", "").isdigit() else None
    subject = None
    pairs = marks_pairs(request.user)  # None: every section and subject

    def may_enter(sec, sub):
        return pairs is None or (sec.pk, sub.pk) in pairs

    if section and request.GET.get("subject", "").isdigit():
        subject = Subject.objects.filter(pk=request.GET["subject"], class_level=section.class_level).first()
        if subject and not may_enter(section, subject):
            raise PermissionDenied("You can enter marks only for the subjects and sections you teach.")

    if not exam:
        exam = Exam.objects.filter(start_date__lte=timezone.localdate()).order_by("-start_date").first() or Exam.objects.first()
    matrix, codes = [], []
    if exam and not (section and subject):
        entered = {
            (r["student__section"], r["subject"]): r["n"]
            for r in Mark.objects.filter(exam=exam, student__status="active").values("student__section", "subject")
            .annotate(n=Count("id")).order_by()
        }
        codes = list(dict.fromkeys(Subject.objects.order_by("code").values_list("code", "name")))
        by_class = {}
        for sub in Subject.objects.all():
            by_class.setdefault(sub.class_level_id, {})[sub.code] = sub
        active = Q(students__status="active", students__academic_year=exam.academic_year)
        shown = Section.objects.select_related("class_level").annotate(n=Count("students", filter=active))
        if pairs is not None:
            shown = shown.filter(pk__in={s for s, _ in pairs})
        for sec in shown.filter(pk=section.pk) if section else shown:
            cells = []
            for code, _ in codes:
                sub = by_class.get(sec.class_level_id, {}).get(code)
                cells.append({"subject": sub, "n": entered.get((sec.id, sub.id), 0) if sub else 0, "open": bool(sub) and may_enter(sec, sub)})
            matrix.append({"section": sec, "cells": cells})

    rows, errors = [], {}
    if exam and section and subject:
        students = list(
            Student.objects.filter(section=section, status="active", academic_year=exam.academic_year)
        )
        existing = {m.student_id: m.marks for m in Mark.objects.filter(exam=exam, subject=subject, student__in=students)}
        posted = {}
        if request.method == "POST":
            to_save = {}
            for st in students:
                raw = request.POST.get(f"m_{st.id}", "").strip()
                posted[st.id] = raw
                if raw == "":
                    continue
                try:
                    val = Decimal(raw)
                except InvalidOperation:
                    errors[st.id] = "Not a number"
                    continue
                if not val.is_finite() or val < 0 or val > subject.full_marks:
                    errors[st.id] = f"Must be 0 - {subject.full_marks}"
                    continue
                to_save[st] = val.quantize(Decimal("0.1"))
            if errors:
                messages.error(request, "Some marks are invalid. Nothing was saved - please correct the highlighted rows.")
            else:
                for st, val in to_save.items():
                    if existing.get(st.id) == val:
                        continue  # unchanged marks keep their original author and time
                    Mark.objects.update_or_create(
                        exam=exam, student=st, subject=subject,
                        defaults={"marks": val, "entered_by": request.user},
                    )
                messages.success(request, f"Saved {len(to_save)} marks for {subject.name}, {section}.")
                return redirect(request.get_full_path())
        for st in students:
            if st.id in posted:
                value = posted[st.id]
            else:
                value = existing.get(st.id, "")
                value = "" if value == "" else f"{value:.1f}".rstrip("0").rstrip(".")
            rows.append({"student": st, "value": value, "error": errors.get(st.id)})

    return render(
        request,
        "sms/marks_entry.html",
        {
            "exams": Exam.objects.all(),
            "sections": Section.objects.select_related("class_level") if pairs is None
            else Section.objects.select_related("class_level").filter(pk__in={s for s, _ in pairs}),
            "subjects": [s for s in Subject.objects.filter(class_level=section.class_level) if may_enter(section, s)] if section else [],
            "no_subjects": pairs is not None and not pairs,
            "exam": exam, "section": section, "subject": subject, "rows": rows, "matrix": matrix, "codes": codes,
        },
    )


@staff_required
def results_view(request):
    exam = Exam.objects.filter(pk=request.GET.get("exam")).first() if request.GET.get("exam", "").isdigit() else None
    section = Section.objects.select_related("class_level").filter(pk=request.GET.get("section")).first() if request.GET.get("section", "").isdigit() else None
    exam = exam or _latest_marked_exam()
    section = section or Section.objects.select_related("class_level").first()
    subjects, rows, summary = [], [], None
    if exam and section:
        subjects, rows = compile_results(exam, section)
        done = [r for r in rows if r["complete"]]
        summary = {
            "total": len(rows),
            "complete": len(done),
            "passed": sum(1 for r in done if r["passed"]),
            "failed": sum(1 for r in done if not r["passed"]),
            "pass_rate": round(sum(1 for r in done if r["passed"]) * 100 / len(done)) if done else None,
        }
    return render(
        request,
        "sms/results.html",
        {
            "exams": Exam.objects.all(),
            "sections": Section.objects.select_related("class_level"),
            "exam": exam, "section": section, "subjects": subjects, "rows": rows, "summary": summary,
        },
    )


@login_required
def result_card(request, exam_id, student_id):
    role = role_of(request.user)
    if not role or (role == "student" and request.user.student.pk != student_id):
        raise PermissionDenied("You can only open your own result card.")
    exam = get_object_or_404(Exam, pk=exam_id)
    student = get_object_or_404(Student.objects.select_related("section__class_level"), pk=student_id)
    subjects, rows = compile_results(exam, student.section)
    row = next((r for r in rows if r["student"].id == student.id), None)
    if row is None:
        raise PermissionDenied("No result available for this student in this exam.")
    return render(
        request,
        "sms/result_card.html",
        {"exam": exam, "s": student, "row": row, "class_size": len(rows)},
    )


# ----------------------------------------------------------------------- notices
@login_required
def notice_list(request):
    qs = Notice.objects.all() if role_of(request.user) == "admin" else Notice.visible()
    category = request.GET.get("category", "")
    if category:
        qs = qs.filter(category=category)
    return render(request, "sms/notice_list.html", {"notices": qs, "categories": Notice.CATEGORY, "category": category})


@admin_required
def notice_edit(request, pk=None):
    notice = get_object_or_404(Notice, pk=pk) if pk else None
    form = NoticeForm(request.POST or None, instance=notice)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Notice saved.")
        return redirect("notice_list")
    return render(request, "sms/notice_form.html", {"form": form, "notice": notice})


@admin_required
def notice_delete(request, pk):
    notice = get_object_or_404(Notice, pk=pk)
    if request.method == "POST":
        notice.delete()
        messages.success(request, "Notice deleted.")
        return redirect("notice_list")
    return render(request, "sms/confirm_delete.html", {"object": notice, "kind": "notice", "cancel_url": "/notices/"})


# ---------------------------------------------------------------- student portal
@student_required
def portal(request):
    student = Student.objects.select_related(
        "section__class_level", "section__class_teacher", "academic_year"
    ).get(user=request.user)
    return render(request, "sms/portal.html", {
        **_student_record(student), "notices": Notice.visible()[:5], "questions": student.help_questions.all()[:5],
        "exams": Exam.objects.filter(academic_year=student.academic_year).order_by("start_date"),
    })


@staff_required
def question_inbox(request):
    if request.method == "POST":
        question = get_object_or_404(HelpQuestion, pk=request.POST.get("id"))
        reply = request.POST.get("reply", "").strip()
        if reply:
            question.reply, question.replied_by, question.replied_at = reply, request.user, timezone.now()
            question.save()
            messages.success(request, f"Reply sent to {question.student.name}.")
        else:
            messages.error(request, "Write a reply before sending.")
        return redirect("question_inbox")
    qs = HelpQuestion.objects.select_related("student__section__class_level", "replied_by")
    return render(request, "sms/question_inbox.html", {
        "open": qs.filter(replied_at=None), "answered": qs.exclude(replied_at=None)[:20],
        "missed": ChatMessage.objects.filter(answered=False)[:8],
    })


@login_required
def password_done(request):
    messages.success(request, "Password changed.")
    return redirect("dashboard")


# ----------------------------------------------------------------------- chatbot
def _too_many(request, limit=20, seconds=60):
    """Simple per-session limit so one browser cannot flood the assistant."""
    now = timezone.now().timestamp()
    recent = [t for t in request.session.get("chat_times", []) if now - t < seconds]
    request.session["chat_times"] = (recent + [now])[-limit - 1:]
    return len(recent) >= limit


@require_POST
def chat(request):
    question = request.POST.get("q", "").strip()[:500]
    if not question:
        return JsonResponse({"error": "Type a question first."}, status=400)
    if _too_many(request):
        return JsonResponse({"error": "That was a lot of questions. Wait a minute, then try again."}, status=429)
    answer = Assistant(request.user).ask(question)
    if not answer.pop("private"):  # personal safety messages are never stored
        ChatMessage.objects.create(
            user=request.user if request.user.is_authenticated else None,
            question=question, reply=answer["text"], answered=answer["answered"],
        )
    if not request.user.is_authenticated:  # these pages need a login
        answer["links"] = []
    return JsonResponse(answer)


@student_required
def chat_history(request):
    recent = ChatMessage.objects.filter(user=request.user)[:15]
    return JsonResponse({"messages": [{"q": m.question, "a": m.reply} for m in reversed(recent)]})


@require_POST
@student_required
def chat_forward(request):
    text = request.POST.get("q", "").strip()[:500]
    if not text:
        return JsonResponse({"error": "Type a question first."}, status=400)
    if _too_many(request):
        return JsonResponse({"error": "Please wait a minute, then try again."}, status=429)
    HelpQuestion.objects.get_or_create(student=request.user.student, text=text, replied_at=None)
    return JsonResponse({"text": "Sent to the school office. The reply will appear under \"My questions\" on your home page."})


# -------------------------------------------------------------------- photos
@login_required
def media_file(request, path):
    """Photos: staff see all of them, a student only their own."""
    role = role_of(request.user)
    own = role == "student" and request.user.student.photo.name == path
    if not (role in ("admin", "teacher") or own):
        raise PermissionDenied("You do not have permission to see this photo.")
    return serve(request, path, document_root=settings.MEDIA_ROOT)


# ------------------------------------------------------- teaching assignments
@admin_required
def assignments(request):
    """Class teacher and subject teachers of every section."""
    sections = list(Section.objects.select_related("class_level", "class_teacher").prefetch_related("assignments__teacher"))
    raw = request.POST.get("section") or request.GET.get("section", "")
    section = next((s for s in sections if str(s.pk) == raw), None)

    if request.method == "POST" and section:
        teachers = {str(t.pk): t for t in Teacher.objects.all()}
        chosen = request.POST.get("class_teacher", "")
        section.class_teacher = teachers.get(chosen)
        section.save()
        for sub in section.class_level.subjects.all():
            current = TeachingAssignment.objects.filter(section=section, subject=sub).first()
            teacher = teachers.get(request.POST.get(f"subject_{sub.pk}", ""))
            if teacher is None:
                if current:
                    current.delete()
            elif current is None:
                TeachingAssignment.objects.create(section=section, subject=sub, teacher=teacher)
            elif current.teacher_id != teacher.pk:
                current.teacher = teacher
                current.save()
        messages.success(request, f"Teachers of {section} saved.")
        return redirect("assignments")

    codes = list(dict.fromkeys(Subject.objects.order_by("code").values_list("code", "name")))
    rows = []
    for s in sections:
        by_code = {a.subject.code: a.teacher for a in s.assignments.select_related("subject", "teacher")}
        rows.append({"section": s, "cells": [by_code.get(code) for code, _ in codes]})
    fields = []
    if section:
        now = {a.subject_id: a.teacher_id for a in section.assignments.all()}
        in_use = set(now.values()) | {section.class_teacher_id}
        options = Teacher.objects.filter(Q(is_active=True) | Q(pk__in=[i for i in in_use if i]))
        fields = [{"name": "class_teacher", "label": "Class teacher", "help": "Takes the daily attendance", "value": section.class_teacher_id, "options": options}]
        fields += [{"name": f"subject_{s.pk}", "label": s.name, "help": "", "value": now.get(s.pk), "options": options}
                   for s in section.class_level.subjects.all()]
    return render(request, "sms/assignments.html", {"rows": rows, "codes": codes, "section": section, "fields": fields})


# ------------------------------------------------------------- change history
@admin_required
def change_history(request):
    qs = ChangeLog.objects.all()
    q, area, action = (request.GET.get(k, "").strip() for k in ("q", "area", "action"))
    if q:
        qs = qs.filter(Q(record__icontains=q) | Q(user_name__icontains=q))
    if area:
        qs = qs.filter(area=area)
    if action:
        qs = qs.filter(action=action)
    page, qs_params = _paginate(request, qs, 25)
    return render(request, "sms/history.html", {
        "page": page, "qs_params": qs_params, "q": q, "area_sel": area, "action_sel": action,
        "areas": ChangeLog.objects.order_by("area").values_list("area", flat=True).distinct(), "actions": ChangeLog.ACTION,
    })


# --------------------------------------------------------- backup and restore
@admin_required
def backup_page(request):
    if request.method == "POST":
        try:
            made = backup.create()
            messages.success(request, f"Backup {made.name} is ready. Download it and keep a copy on another device.")
        except (backup.BackupError, OSError) as e:
            messages.error(request, f"The backup could not be made. {e}")
        return redirect("backup")
    return render(request, "sms/backup.html", {"backups": backup.list_backups(), "keep": settings.BACKUP_KEEP})


@admin_required
def backup_download(request, name):
    try:
        path = backup.find(name)
    except backup.BackupError as e:
        raise Http404(str(e)) from None
    return FileResponse(open(path, "rb"), as_attachment=True, filename=path.name)


@admin_required
@require_POST
def backup_restore(request):
    """Restore from a listed backup or an uploaded file, after the administrator types their password again."""
    if not request.user.check_password(request.POST.get("password", "")):
        messages.error(request, "Wrong password. Nothing was restored.")
        return redirect("backup")
    upload, name = request.FILES.get("file"), request.POST.get("name", "")
    if not upload and not name:
        messages.error(request, "Choose a backup first.")
        return redirect("backup")
    person = request.user._wrapped if hasattr(request.user, "_wrapped") else request.user
    try:
        if upload:
            with tempfile.TemporaryFile() as f:
                for chunk in upload.chunks():
                    f.write(chunk)
                f.seek(0)
                safety, label = backup.restore(f), upload.name
        else:
            safety, label = backup.restore(backup.find(name)), name
    except (backup.BackupError, OSError) as e:
        messages.error(request, f"Nothing was restored. {e}")
        return redirect("backup")
    logout(request)  # the restored data may hold different accounts and passwords
    history.write("restored", "Backup", label, new=f"Data from before is in {safety.name}", user=person)
    messages.success(request, "The backup was restored. Sign in with the username and password from that backup.")
    return redirect("login")


# -------------------------------------------------------------- student sign-up
def _over_limit(key, limit, seconds):
    """Count one try. True when there were too many in the period."""
    cache.add(key, 0, seconds)
    try:
        return cache.incr(key) > limit
    except ValueError:  # it expired in between
        return False


def signup(request):
    """New students send a request to the office; students with an ID set their password at once."""
    if request.user.is_authenticated:
        return redirect("dashboard")
    existing = request.GET.get("have") == "id"
    form = (ActivateForm if existing else SignupForm)(request.POST or None)
    if request.method == "POST":
        ip = request.META.get("REMOTE_ADDR", "")
        sid = "".join(c for c in request.POST.get("student_id", "") if c.isdigit())[:12]
        # guessing a birthday and a phone number must stay impractical
        if _over_limit(f"signup-ip-{ip}", 100, 3600) or (existing and _over_limit(f"signup-id-{sid}", 10, 3600)):
            messages.error(request, "Too many tries. Wait an hour, or ask the school office.")
            return redirect(request.get_full_path())
        if form.is_valid():
            person = form.save()
            if existing:
                messages.success(request, f"Your account is ready. Sign in with your student ID, {person.student_id}.")
            else:
                history.write("created", "Sign-up request", person)
                messages.success(request, f"Thank you, {person.name}. The school office will check your sign-up. "
                                          f"After approval, sign in with the username {person.user.username}.")
            return redirect("login")
    return render(request, "registration/signup.html", {"form": form, "existing": existing})


@admin_required
def signup_list(request):
    return render(request, "sms/signup_list.html", {"signups": SignupRequest.objects.select_related("class_level", "user")})


@admin_required
def signup_review(request, pk):
    signup = get_object_or_404(SignupRequest.objects.select_related("class_level", "user"), pk=pk)
    action = request.POST.get("action", "")
    if action == "reject":
        history.write("deleted", "Sign-up request", signup)
        signup.user.delete()  # also removes the request, so the student can sign up again
        messages.success(request, f"The sign-up of {signup.name} was rejected and removed.")
        return redirect("signup_list")

    matches = similar_students(signup.name, signup.date_of_birth, signup.guardian_phone)
    if action == "link":  # already registered by the office: give that record this login
        student = next((s for s in matches if str(s.pk) == request.POST.get("student") and not s.user_id), None)
        if student:
            student.user = signup.user
            student.save(update_fields=["user"])
            _activate(signup.user, student)
            signup.delete()
            history.write("updated", "Student", student, "Login", "", student.user.username)
            messages.success(request, f"{student.name} can now sign in with the username {student.user.username}.")
            return redirect(student)
        messages.error(request, "That student already has a login.")

    form = ApproveForm(request.POST if action == "approve" else None, request.FILES or None, signup=signup)
    if action == "approve" and form.is_valid():
        username = signup.user.username
        student = form.save()
        messages.success(request, f"{student.name} approved with ID {student.student_id}. The student signs in with the username {username} or this ID.")
        return redirect(student)
    sections = {k: v for k, v in STUDENT_SECTIONS.items() if k != "password"}
    return render(request, "sms/signup_review.html", {
        "form": form, "signup": signup, "section_breaks": sections, "linkable": [s for s in matches if not s.user_id]})


def _activate(user, student):
    user.is_active = student.status == "active"
    user.save()
