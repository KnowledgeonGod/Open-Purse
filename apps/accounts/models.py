from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    display_name = models.CharField(max_length=100, blank=True)

    @property
    def public_name(self) -> str:
        name = self.first_name or "Member"
        return f"{name} {self.last_name[0]}" if self.last_name else name
