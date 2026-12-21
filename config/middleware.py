from django.utils import timezone


def admin_timezone(get_response):
    """Interpret staff form inputs and render staff pages in India Standard Time."""
    def middleware(request):
        if request.path_info.startswith(("/admin/", "/api/admin/")):
            with timezone.override("Asia/Kolkata"):
                return get_response(request)
        return get_response(request)

    return middleware
