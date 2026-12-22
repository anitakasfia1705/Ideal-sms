"""Grade calculation and result compilation (Bangladesh GPA-5 grading scale)."""
from decimal import Decimal

from .models import Mark, Student, Subject

# (minimum percentage, letter grade, grade point)
GRADE_SCALE = [
    (80, "A+", Decimal("5.00")),
    (70, "A", Decimal("4.00")),
    (60, "A-", Decimal("3.50")),
    (50, "B", Decimal("3.00")),
    (40, "C", Decimal("2.00")),
    (33, "D", Decimal("1.00")),
    (0, "F", Decimal("0.00")),
]


def grade_for(marks, full_marks=100, pass_marks=33):
    """Return (letter, point) for one subject. Below pass marks is always F."""
    marks = Decimal(marks)
    if marks < pass_marks:
        return "F", Decimal("0.00")
    pct = (marks / Decimal(full_marks)) * 100
    for minimum, letter, point in GRADE_SCALE:
        if pct >= minimum:
            return letter, point
    return "F", Decimal("0.00")


def letter_for_gpa(gpa):
    if gpa >= Decimal("5.00"):
        return "A+"
    if gpa >= Decimal("4.00"):
        return "A"
    if gpa >= Decimal("3.50"):
        return "A-"
    if gpa >= Decimal("3.00"):
        return "B"
    if gpa >= Decimal("2.00"):
        return "C"
    if gpa >= Decimal("1.00"):
        return "D"
    return "F"


def compile_results(exam, section):
    """Compile the result sheet for every active student of a section.

    Returns (subjects, rows). Each row is a dict with the student, per-subject
    cells, total, GPA, letter, pass/fail, and merit position (passed students only).
    A student who fails any subject gets GPA 0.00.
    """
    subjects = list(Subject.objects.filter(class_level=section.class_level))
    students = list(
        Student.objects.filter(section=section, academic_year=exam.academic_year, status="active")
    )
    marks = {
        (m.student_id, m.subject_id): m.marks
        for m in Mark.objects.filter(exam=exam, student__in=students)
    }

    rows = []
    for st in students:
        cells, total, points, failed, missing = [], Decimal("0"), Decimal("0"), False, False
        for sub in subjects:
            m = marks.get((st.id, sub.id))
            if m is None:
                cells.append({"subject": sub, "marks": None, "letter": "-", "point": None})
                missing = True
                continue
            letter, point = grade_for(m, sub.full_marks, sub.pass_marks)
            cells.append({"subject": sub, "marks": m, "letter": letter, "point": point})
            total += m
            points += point
            if letter == "F":
                failed = True
        complete = not missing and bool(subjects)
        gpa = Decimal("0.00")
        if complete and not failed:
            gpa = (points / len(subjects)).quantize(Decimal("0.01"))
        rows.append(
            {
                "student": st,
                "cells": cells,
                "total": total,
                "gpa": gpa,
                "letter": letter_for_gpa(gpa) if complete and not failed else ("F" if complete else "-"),
                "complete": complete,
                "passed": complete and not failed,
                "position": None,
            }
        )

    ranked = sorted(
        [r for r in rows if r["passed"]], key=lambda r: (-r["gpa"], -r["total"], r["student"].roll)
    )
    for i, r in enumerate(ranked, start=1):
        r["position"] = i
    return subjects, rows
