"""Konteyner açılışında .env'deki sistem yöneticisini yoksa oluşturur. Var olan hesaba dokunmaz."""
import os

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "DJANGO_SUPERUSER_USERNAME ve DJANGO_SUPERUSER_PASSWORD ile yönetici hesabı yoksa açar."

    def handle(self, *args, **options):
        username = os.getenv("DJANGO_SUPERUSER_USERNAME", "").strip()
        password = os.getenv("DJANGO_SUPERUSER_PASSWORD", "")
        if not username:
            return
        users = get_user_model().objects
        if users.filter(username=username).exists():
            self.stdout.write(f"Yönetici hesabı zaten var: {username}")
            return
        user = get_user_model()(username=username, is_staff=True, is_superuser=True)
        try:
            validate_password(password, user)
        except ValidationError as exc:
            raise CommandError("DJANGO_SUPERUSER_PASSWORD uygun değil: " + " ".join(exc.messages))
        users.create_superuser(username, password=password)
        self.stdout.write(f"Yönetici hesabı açıldı: {username}")
