from django.contrib.auth import views as auth_views
from django.urls import path

from . import views
from .forms import LoginForm

urlpatterns = [
    path("login/", auth_views.LoginView.as_view(template_name="registration/login.html", authentication_form=LoginForm, redirect_authenticated_user=True), name="login"),
    path("signup/", views.signup, name="signup"),
    path("signups/", views.signup_list, name="signup_list"),
    path("signups/<int:pk>/", views.signup_review, name="signup_review"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("password/", auth_views.PasswordChangeView.as_view(template_name="registration/password.html", success_url="/password/done/"), name="password_change"),
    path("password/done/", views.password_done, name="password_done"),
    path("", views.dashboard, name="dashboard"),

    path("students/", views.student_list, name="student_list"),
    path("students/new/", views.student_create, name="student_create"),
    path("students/<int:pk>/", views.student_detail, name="student_detail"),
    path("students/<int:pk>/edit/", views.student_update, name="student_update"),
    path("students/<int:pk>/delete/", views.student_delete, name="student_delete"),

    path("teachers/", views.teacher_list, name="teacher_list"),
    path("teachers/new/", views.teacher_create, name="teacher_create"),
    path("teachers/<int:pk>/", views.teacher_detail, name="teacher_detail"),
    path("teachers/<int:pk>/edit/", views.teacher_update, name="teacher_update"),
    path("teachers/<int:pk>/delete/", views.teacher_delete, name="teacher_delete"),

    path("attendance/", views.attendance_take, name="attendance_take"),
    path("attendance/report/", views.attendance_report, name="attendance_report"),

    path("exams/", views.exam_list, name="exam_list"),
    path("exams/new/", views.exam_create, name="exam_create"),
    path("marks/", views.marks_entry, name="marks_entry"),
    path("results/", views.results_view, name="results"),
    path("results/card/<int:exam_id>/<int:student_id>/", views.result_card, name="result_card"),

    path("assignments/", views.assignments, name="assignments"),
    path("history/", views.change_history, name="change_history"),
    path("backup/", views.backup_page, name="backup"),
    path("backup/restore/", views.backup_restore, name="backup_restore"),
    path("backup/<str:name>/", views.backup_download, name="backup_download"),
    path("media/<path:path>", views.media_file, name="media_file"),

    path("notices/", views.notice_list, name="notice_list"),
    path("notices/new/", views.notice_edit, name="notice_create"),
    path("notices/<int:pk>/edit/", views.notice_edit, name="notice_update"),
    path("notices/<int:pk>/delete/", views.notice_delete, name="notice_delete"),

    path("portal/", views.portal, name="portal"),
    path("questions/", views.question_inbox, name="question_inbox"),
    path("chat/", views.chat, name="chat"),
    path("chat/history/", views.chat_history, name="chat_history"),
    path("chat/forward/", views.chat_forward, name="chat_forward"),
]
