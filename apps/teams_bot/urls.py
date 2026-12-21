from django.urls import path

from . import documents, views

urlpatterns = [
    path("bot/messages/", views.bot_messages, name="teams-bot-messages"),
    path("app/", views.teams_app, name="teams-app"),
    path("docs/<str:token>/", documents.document, name="teams-document"),
    path("art/<slug:name>.png", views.card_art, name="teams-card-art"),
    path("cron/daily/", views.cron_daily, name="teams-cron-daily"),
]
