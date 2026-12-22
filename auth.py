"""Students may sign in with their student ID as well as with the username they chose at sign-up."""
from django.contrib.auth.backends import ModelBackend

from .models import Student


class StudentIdBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        if not (username or "").isdigit() or password is None:
            return None
        student = Student.objects.select_related("user").filter(student_id=username, user__isnull=False).first()
        if student and student.user.check_password(password) and self.user_can_authenticate(student.user):
            return student.user
        return None
