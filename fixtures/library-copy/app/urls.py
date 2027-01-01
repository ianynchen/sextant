from django.urls import include, path
from rest_framework import routers, viewsets
from rest_framework.views import APIView


def v(request):
    return None


class D(APIView):
    def get(self, request):
        return None


class VS(viewsets.ModelViewSet):
    pass


router = routers.DefaultRouter()
router.register("drf-viewset", VS)
urlpatterns = [
    path("django-path/", v),
    path("drf-view/", D.as_view()),
    path("r/", include(router.urls)),
]
