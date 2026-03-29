from django.urls import include, path
from rest_framework import routers

from tasks import api

app_name = "tasks"

router = routers.DefaultRouter()
router.register(r"predictions", api.PredictionAPI, basename="prediction")

_api_urlpatterns = [
    path("", api.TaskListAPI.as_view(), name="task-list"),
    path("<int:pk>/", api.TaskDetailAPI.as_view(), name="task-detail"),
]

_api_predictions_urlpatterns = router.urls

urlpatterns = [
    path("api/tasks/", include((_api_urlpatterns, app_name), namespace="api")),
    path("api/", include((_api_predictions_urlpatterns, app_name), namespace="api-predictions")),
]

