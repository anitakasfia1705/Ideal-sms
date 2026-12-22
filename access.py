"""Who may open what. Every page uses exactly one of these decorators."""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from .models import Section, TeachingAssignment


def role_of(user):
    """'admin', 'teacher', 'student' or '' (signed out, or an account linked to nobody)."""
    if not user.is_authenticated:
        return ""
    if user.is_staff or user.is_superuser:
        return "admin"
    if getattr(user, "teacher", None):
        return "teacher"
    if getattr(user, "student", None):
        return "student"
    return ""


def _require(roles, message):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(request, *args, **kwargs):
            if role_of(request.user) not in roles:
                raise PermissionDenied(message)
            return view(request, *args, **kwargs)
        return wrapper
    return decorator


admin_required = _require({"admin"}, "Only school administrators can open this page.")
staff_required = _require({"admin", "teacher"}, "Only teachers and administrators can open this page.")
student_required = _require({"student"}, "This page is for students.")


# Teachers work only with their own classes. Administrators may do everything, e.g. when a teacher is absent.
def attendance_sections(user):
    """Sections whose attendance this person may take: a teacher only as class teacher."""
    qs = Section.objects.select_related("class_level", "class_teacher")
    return qs if role_of(user) == "admin" else qs.filter(class_teacher__user=user)


def marks_pairs(user):
    """{(section id, subject id)} this teacher may enter marks for, or None for an administrator (all)."""
    if role_of(user) == "admin":
        return None
    return set(TeachingAssignment.objects.filter(teacher__user=user).values_list("section_id", "subject_id"))
