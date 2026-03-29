from rest_framework.views import APIView
from rest_framework import viewsets


class TaskListAPI(APIView):
    def get(self, request):
        return []

    def post(self, request):
        return {"created": True}


class TaskDetailAPI(APIView):
    def get(self, request, pk):
        return {"id": pk}


class PredictionAPI(viewsets.ModelViewSet):
    http_method_names = ["get", "post", "patch", "delete"]

    def list(self, request):
        return []

    def create(self, request):
        return {"created": True}

    def retrieve(self, request, pk):
        return {"id": pk}

    def partial_update(self, request, pk):
        return {"id": pk, "patched": True}

    def destroy(self, request, pk):
        return {"deleted": pk}

