from django.utils import timezone

from .access import attendance_sections, role_of
from .models import AcademicYear, Attendance, HelpQuestion, Notice, SchoolProfile, SignupRequest


def school(request):
    user = getattr(request, "user", None)
    role = role_of(user) if user else ""
    ctx = {
        "school": SchoolProfile.get(), "current_year": AcademicYear.current(),
        "role": role, "is_admin_user": role == "admin", "is_staff_user": role in ("admin", "teacher"),
    }
    if not role:
        ctx["public_notices"] = Notice.visible()[:3]
    if role:
        person = getattr(user, role, None) if role != "admin" else None
        ctx["display_name"] = person.name if person else user.get_full_name() or user.username
    if ctx["is_admin_user"]:
        ctx["nav_signups"] = SignupRequest.objects.count()
    if ctx["is_staff_user"]:
        today = timezone.localdate()
        mine = attendance_sections(user)  # a teacher counts only their own registers
        total = mine.count()
        done = Attendance.objects.filter(date=today, student__section__in=mine).values("student__section").distinct().count()
        ctx.update(
            nav_questions=HelpQuestion.objects.filter(replied_at=None).count(),
            nav_open=today.weekday() not in (4, 5), nav_done=done, nav_total=total,
            nav_pct=round(done * 100 / total) if total else 0,
        )
    return ctx
