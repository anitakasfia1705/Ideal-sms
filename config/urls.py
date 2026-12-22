from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "School Management System - Setup"
admin.site.site_title = "SMS Setup"
admin.site.index_title = "Academic setup and data administration"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("sms.urls")),
]
