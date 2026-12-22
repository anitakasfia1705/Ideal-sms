from django.contrib import admin
from django.shortcuts import redirect

from .models import (
    AcademicYear, Attendance, ChangeLog, ChatMessage, ClassLevel, Exam, FAQ, HelpQuestion, Mark, Notice, SchoolProfile,
    Section, Student, Subject, Teacher, TeachingAssignment,
)


@admin.register(SchoolProfile)
class SchoolProfileAdmin(admin.ModelAdmin):
    list_display = ("name", "address", "phone")


@admin.register(AcademicYear)
class AcademicYearAdmin(admin.ModelAdmin):
    list_display = ("name", "is_current")


@admin.register(ClassLevel)
class ClassLevelAdmin(admin.ModelAdmin):
    list_display = ("name", "order")


@admin.register(Section)
class SectionAdmin(admin.ModelAdmin):
    list_display = ("__str__", "class_teacher")
    list_filter = ("class_level",)


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "class_level", "full_marks", "pass_marks")
    list_filter = ("class_level",)


@admin.register(Teacher)
class TeacherAdmin(admin.ModelAdmin):
    list_display = ("employee_id", "name", "designation", "phone", "is_active")
    search_fields = ("name", "employee_id")

    def add_view(self, request, *args, **kwargs):
        return redirect("teacher_create")  # that page also makes the login


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ("student_id", "name", "section", "roll", "status")
    list_filter = ("section__class_level", "status")
    search_fields = ("name", "student_id")

    def add_view(self, request, *args, **kwargs):
        return redirect("student_create")  # that page also checks for duplicates


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = ("student", "date", "status")
    list_filter = ("date", "status")


@admin.register(Exam)
class ExamAdmin(admin.ModelAdmin):
    list_display = ("name", "academic_year", "start_date", "end_date")


@admin.register(Mark)
class MarkAdmin(admin.ModelAdmin):
    list_display = ("exam", "student", "subject", "marks")
    list_filter = ("exam", "subject")


@admin.register(Notice)
class NoticeAdmin(admin.ModelAdmin):
    list_display = ("title", "category", "published_on", "is_pinned", "is_published")
    list_filter = ("category", "is_published")


@admin.register(FAQ)
class FAQAdmin(admin.ModelAdmin):
    list_display = ("question", "keywords", "is_active")
    search_fields = ("question", "keywords", "answer")


@admin.register(ChatMessage)
class ChatMessageAdmin(admin.ModelAdmin):
    """Read-only log. Filter by "answered: no" to see which answers to add."""

    list_display = ("question", "answered", "created_at")
    list_filter = ("answered",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(HelpQuestion)
class HelpQuestionAdmin(admin.ModelAdmin):
    list_display = ("text", "student", "created_at", "replied_at")


@admin.register(TeachingAssignment)
class TeachingAssignmentAdmin(admin.ModelAdmin):
    list_display = ("section", "subject", "teacher")
    list_filter = ("section__class_level", "teacher")


@admin.register(ChangeLog)
class ChangeLogAdmin(admin.ModelAdmin):
    """Read-only: history that can be edited is not history."""

    list_display = ("created_at", "user_name", "action", "area", "record", "field", "old_value", "new_value")
    list_filter = ("action", "area")
    search_fields = ("record", "user_name")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
