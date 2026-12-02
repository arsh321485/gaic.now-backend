from django.urls import path

from . import views

urlpatterns = [
    path("bot/messages/", views.bot_messages, name="teams-bot-messages"),
    path("app/", views.teams_app, name="teams-app"),
]
