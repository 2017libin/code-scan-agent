from django.urls import include, path, re_path

from core import views

urlpatterns = [
    re_path(r"^api/version/$", views.version, name="api-version"),
    path("health/", views.health, name="health"),
    path("", include("users.urls")),
    path("", include("tasks.urls")),
]

