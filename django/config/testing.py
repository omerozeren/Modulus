"""Test koşucusu: aydınlatma metni adımı kapalı başlar; onu sınayan testler override_settings ile açar."""
from django.conf import settings
from django.test.runner import DiscoverRunner


class Runner(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        settings.PRIVACY_NOTICE_REQUIRED = False
