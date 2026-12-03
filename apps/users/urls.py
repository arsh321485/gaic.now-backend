from django.urls import path
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from . import microsoft, views

urlpatterns = [
    path("register/", views.RegisterView.as_view(), name="register"),
    path("login/", TokenObtainPairView.as_view(), name="login"),
    path("refresh/", TokenRefreshView.as_view(), name="token-refresh"),
    path("me/", views.MeView.as_view(), name="me"),
    path("microsoft/login/", microsoft.microsoft_login, name="microsoft-login"),
    path("microsoft/callback/", microsoft.microsoft_callback, name="microsoft-callback"),
    path("microsoft/teams-setup/", microsoft.microsoft_teams_setup, name="microsoft-teams-setup"),
]
