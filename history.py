"""Change history: who changed what, from which value to which value.

Django signals record every save and delete, so changes made on the school's pages and in Academic
setup are both kept. Bulk demo data is not recorded.
"""
from contextvars import ContextVar

from django.contrib.auth import get_user_model
from django.db.models.signals import post_delete, post_save, pre_save

from .models import (
    AcademicYear, Attendance, ChangeLog, ClassLevel, Exam, FAQ, HelpQuestion, Mark, Notice, SchoolProfile, Section,
    Student, Subject, Teacher, TeachingAssignment,
)

User = get_user_model()
_user = ContextVar("history_user", default=None)

TRACKED = (
    Student, Teacher, Attendance, Mark, Exam, Notice, TeachingAssignment, AcademicYear, ClassLevel, Section, Subject,
    SchoolProfile, FAQ, HelpQuestion, User,
)
SKIP = {"id", "user", "created_at", "updated_at", "marked_by", "entered_by", "replied_by", "replied_at", "last_login", "date_joined"}


class CurrentUserMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _user.set(request.user)
        try:
            return self.get_response(request)
        finally:
            _user.reset(token)


def _name(user):
    person = getattr(user, "teacher", None) or getattr(user, "student", None)
    return person.name if person else user.get_full_name() or user.username


def write(action, area, record, field="", old="", new="", user=None):
    user = user or _user.get()
    known = user is not None and user.is_authenticated
    ChangeLog.objects.create(
        user_id=user.pk if known and User.objects.filter(pk=user.pk).exists() else None,
        user_name=_name(user) if known else "System",
        action=action, area=str(area)[:40], record=str(record)[:250], field=field[:60], old_value=old, new_value=new,
    )


def _describe(obj):
    if isinstance(obj, Attendance):
        return f"{obj.student}, {obj.date:%d %b %Y}" if hasattr(obj.date, "strftime") else f"{obj.student}, {obj.date}"
    if isinstance(obj, Mark):
        return f"{obj.student}, {obj.subject.name}, {obj.exam}"
    return str(obj)


def _show(obj, field):
    """The value as a person would read it."""
    if field.name == "password":
        return "(hidden)"
    value = getattr(obj, field.name)
    if value is None or value == "":
        return ""
    if value is True or value is False:
        return "Yes" if value else "No"
    if field.choices:
        return str(getattr(obj, f"get_{field.name}_display")())
    return str(value)


def _raw(obj, field):
    return field.get_prep_value(getattr(obj, field.attname))


def remember_old(sender, instance, raw=False, **kwargs):
    instance._before = None if raw or not instance.pk else sender._base_manager.filter(pk=instance.pk).first()


def after_save(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    area = sender._meta.verbose_name.capitalize()
    if created:
        value = {Attendance: "status", Mark: "marks"}.get(sender)
        shown = _show(instance, sender._meta.get_field(value)) if value else ""
        write("created", area, _describe(instance), value.capitalize() if value else "", new=shown)
        return
    old = instance._before
    if old is None:
        return
    for field in sender._meta.concrete_fields:
        if field.name in SKIP or _same(old, instance, field):
            continue
        write("updated", area, _describe(instance), str(field.verbose_name).capitalize(), _show(old, field), _show(instance, field))


def _same(old, new, field):
    if field.name in ("photo", "password"):
        return str(getattr(old, field.name)) == str(getattr(new, field.name))
    return field.to_python(_raw(old, field)) == field.to_python(_raw(new, field))


def after_delete(sender, instance, origin=None, **kwargs):
    # Deleting a student also removes marks and attendance: one line for the student is enough.
    if isinstance(origin, sender) or getattr(origin, "model", None) is sender:
        write("deleted", sender._meta.verbose_name.capitalize(), _describe(instance))


def connect():
    for model in TRACKED:
        key = model._meta.label
        pre_save.connect(remember_old, sender=model, dispatch_uid=f"history-before-{key}")
        post_save.connect(after_save, sender=model, dispatch_uid=f"history-save-{key}")
        post_delete.connect(after_delete, sender=model, dispatch_uid=f"history-delete-{key}")
