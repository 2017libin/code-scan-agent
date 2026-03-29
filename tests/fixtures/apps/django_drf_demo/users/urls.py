from django.urls import include, path
from rest_framework import routers

from users import api

router = routers.DefaultRouter()
router.register(r"users", api.UserAPI, basename="user")

urlpatterns = [
    path("api/current-user/token", api.CurrentUserTokenAPI.as_view(), name="current-user-token"),
    path("api/", include(router.urls)),
]

