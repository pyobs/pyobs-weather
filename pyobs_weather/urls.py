"""pyobs_weather URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/2.2/topics/http/urls/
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
from django.conf import settings
from django.contrib import admin
from django.urls import path, include
from django.views.generic.base import RedirectView
from pyobs_auth.views import admin_login

# get root url
root_url = settings.ROOT_URL
if root_url.startswith('/'):
    root_url = root_url[1:]

# define URLs
urlpatterns = [
    # Browsers request this at the site root regardless of STATIC_URL, and the frontend's SPA
    # catch-all (frontend/urls.py) would otherwise swallow it and serve index.html instead.
    path(
        root_url + 'favicon.ico',
        RedirectView.as_view(url=settings.STATIC_URL + 'frontend/dist/favicon.ico', permanent=True),
    ),
    path(root_url + 'accounts/keycloak/', include('pyobs_auth.urls')),
    path(root_url, include('pyobs_weather.frontend.urls')),
    path(root_url + 'admin/login/', admin_login),
    path(root_url + 'admin/', admin.site.urls),
    path(root_url + 'api/', include('pyobs_weather.api.urls')),
]
