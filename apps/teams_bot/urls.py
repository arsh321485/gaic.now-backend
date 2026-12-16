from django.urls import path

from . import documents, views

urlpatterns = [
    path("bot/messages/", views.bot_messages, name="teams-bot-messages"),
    path("app/", views.teams_app, name="teams-app"),
    path("docs/<str:token>/", documents.document, name="teams-document"),
]
