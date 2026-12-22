import os
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase


class EnsureAdminTests(TestCase):
    def run_with(self, **env):
        with mock.patch.dict(os.environ, env):
            call_command("ensure_admin", stdout=open(os.devnull, "w"))

    def test_creates_once_and_keeps_changed_password(self):
        self.run_with(DJANGO_SUPERUSER_USERNAME="yonetici", DJANGO_SUPERUSER_PASSWORD="Uzun-parola-2026")
        user = get_user_model().objects.get(username="yonetici")
        self.assertTrue(user.is_superuser and user.check_password("Uzun-parola-2026"))
        user.set_password("Yeni-parola-2027")
        user.save()
        self.run_with(DJANGO_SUPERUSER_USERNAME="yonetici", DJANGO_SUPERUSER_PASSWORD="Uzun-parola-2026")
        user.refresh_from_db()
        self.assertTrue(user.check_password("Yeni-parola-2027"))

    def test_weak_password_and_empty_username(self):
        with self.assertRaises(CommandError):
            self.run_with(DJANGO_SUPERUSER_USERNAME="yonetici", DJANGO_SUPERUSER_PASSWORD="123")
        self.run_with(DJANGO_SUPERUSER_USERNAME="", DJANGO_SUPERUSER_PASSWORD="")
        self.assertFalse(get_user_model().objects.exists())
