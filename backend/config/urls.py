from pathlib import Path

from django.conf import settings
from django.http import FileResponse, HttpResponse
from django.urls import include, path, re_path


def spa(request):
    """Serve the built React app (single-container deploy). Assets come from WhiteNoise."""
    index = Path(settings.FRONTEND_DIST) / "index.html"
    if index.exists():
        return FileResponse(index.open("rb"), content_type="text/html")
    return HttpResponse(
        "Frontend not built. Run `npm run build` in /frontend, or use the Vite dev server.",
        content_type="text/plain",
    )


urlpatterns = [
    path("api/", include("planner.urls")),
    re_path(r"^(?!api/).*$", spa),
]
