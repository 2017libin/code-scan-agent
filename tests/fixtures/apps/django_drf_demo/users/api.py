from rest_framework.decorators import action
from rest_framework.views import APIView
from rest_framework import viewsets


class CurrentUserTokenAPI(APIView):
    def get(self, request):
        return {"token": "demo-token"}


class UserAPI(viewsets.ModelViewSet):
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

    @action(detail=True, methods=["post"], url_path="rotate-token")
    def rotate_token(self, request, pk):
        return {"id": pk, "rotated": True}

