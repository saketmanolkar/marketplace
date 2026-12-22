"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
# Read the development flag and upload location when building local media routes.
from django.conf import settings
from django.conf.urls.static import static
# Mount all registered admin screens under one path, including the marketplace apps.
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    # Keep the account endpoints together, separate from Django Admin.
    path('api/auth/', include('users.urls')),
    path('api/ai/', include('ai.urls')),
    path('api/', include('catalogue.urls')),
    path('api/auctions/', include('auctions.urls')),
    path('api/', include('orders.urls')),
]

# During development, serve files from MEDIA_ROOT at URLs starting with MEDIA_URL.
if settings.DEBUG:
    # Local Gunicorn lacks runserver's static handler. Serve the collected admin
    # assets only in debug mode when a collection directory is configured.
    if settings.STATIC_ROOT:
        urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT,
    )
