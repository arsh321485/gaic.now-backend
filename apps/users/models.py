from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    class LoginProvider(models.TextChoices):
        PASSWORD = "password", "Password"
        MICROSOFT = "microsoft", "Microsoft"

    email = models.EmailField(unique=True)
    login_provider = models.CharField(
        max_length=20, choices=LoginProvider.choices, default=LoginProvider.PASSWORD
    )
    # Microsoft Entra ID identity: object id + tenant id are the stable key for
    # a Microsoft account (email/UPN can change), so users are matched on these.
    ms_oid = models.CharField(max_length=64, blank=True, default="", db_index=True)
    ms_tenant_id = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        db_table = "users"
