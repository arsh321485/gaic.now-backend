from django.core.management.base import BaseCommand

from apps.teams_bot import onboarding


class Command(BaseCommand):
    help = "Post today's deadline reminders and weekly digests in Microsoft Teams."

    def handle(self, *args, **options):
        posted = onboarding.run_daily()
        self.stdout.write(
            f"Posted {posted['reminders']} reminder(s) and {posted['digests']} digest(s)."
        )
