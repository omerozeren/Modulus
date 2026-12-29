"""Aydınlatma metni: ilk girişte, şifre değiştirmeden önce okunur ve okunduğu kaydedilir.

Metin bilinçli olarak "onay" ya da "açık rıza" istemez. Bilgilendirme ile rıza ayrı işlemlerdir; sistemin kullanımı
rızaya bağlanırsa rıza özgür iradeyle verilmiş sayılmaz. Kullanıcı yalnızca bilgilendirildiğini bildirir.
Metin ya da kurum bilgileri değişince sürüm de değişir ve herkes yeni metni bir kez daha görür.
"""
import hashlib

from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from .models import PrivacyNotice, Setting, log

FIELDS = {"controller": ("kvkk_sorumlu", "Veri sorumlusu", "Üniversitenin resmî adı", 200),
          "contact": ("kvkk_iletisim", "Başvuru adresi", "Posta adresi, KEP ya da başvuru sayfası", 300),
          "retention": ("kvkk_saklama", "Saklama süresi", "Örneğin: mezuniyetten sonra … yıl (saklama ve imha politikası)", 300)}


def info():
    saved = dict(Setting.objects.filter(key__in=[f[0] for f in FIELDS.values()]).values_list("key", "value"))
    return {name: saved.get(f[0], "") for name, f in FIELDS.items()}


def text(values):
    return render_to_string("studios/privacy_text.html", values)


def version(values=None):
    return hashlib.sha256(text(values or info()).encode()).hexdigest()[:16]


def middleware(get_response):
    def wrapped(request):
        user = request.user
        if (settings.PRIVACY_NOTICE_REQUIRED and user.is_authenticated
                and request.path not in (reverse("privacy"), reverse("logout"))
                and not request.path.startswith(settings.STATIC_URL)):
            now = version()
            if request.session.get("kvkk") != now:
                if not PrivacyNotice.objects.filter(user=user, version=now).exists():
                    return redirect("privacy")
                request.session["kvkk"] = now
        return get_response(request)
    return wrapped


@require_http_methods(["GET", "POST"])
def page(request):
    """Giriş yapmadan da okunabilir. Kurum bilgilerini sistem yöneticisi girer."""
    user, values, error = request.user, info(), ""
    seen = user.is_authenticated and PrivacyNotice.objects.filter(user=user, version=version(values)).exists()
    if request.method == "POST" and user.is_authenticated:
        if request.POST.get("act") == "info" and user.is_superuser:
            for name, (key, _, _, size) in FIELDS.items():
                value = " ".join(request.POST.get(name, "").split())[:size]
                Setting.objects.update_or_create(key=key, defaults={"value": value})
            messages.success(request, "Kurum bilgileri kaydedildi. Metin değiştiyse bütün kullanıcılar bir kez daha görecek.")
            return redirect("privacy")
        if request.POST.get("version") != version(values):
            error = "Metin güncellendi. Lütfen güncel metni okuyun."
        elif request.POST.get("read") != "1":
            error = "Devam etmek için metni okuduğunuzu işaretleyin."
        else:
            _, created = PrivacyNotice.objects.get_or_create(user=user, version=version(values))
            if created:
                log(user, "Aydınlatma metni okundu", version(values))
            return redirect("home")
    fields = [dict(name=name, label=f[1], hint=f[2], size=f[3], value=values[name]) for name, f in FIELDS.items()]
    return render(request, "studios/privacy.html", {
        "text": text(values), "version": version(values), "seen": seen, "error": error, "fields": fields,
        "missing": [f["label"] for f in fields if not f["value"]]}, status=422 if error else 200)
