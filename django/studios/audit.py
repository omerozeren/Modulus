"""İşlem kaydı (Flask audit ve /kayitlar). Başarılı her yazma isteği kim, hangi ekran, hangi işlem ve ekranda
gösterilen sonuç mesajıyla kaydedilir; form değerleri (şifre, not) yazılmaz."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render

from .models import AuditLog, log

SCREENS = {
    "attendance": "Devamsızlık", "jury_manage": "Jüri dağıtımı", "vize": "Vize durumları", "vize_form": "Vize notu", "penalty": "Not kesintisi",
    "results": "Not açıklama", "privacy": "Aydınlatma metni", "guests": "Konuk jüri", "guest_form": "Konuk jüri notu",
    "jury_vote": "Jüri görüşü", "delivery": "Öğrenci teslimi", "roster": "Teslim yönetimi", "password": "Parola değişti",
    "student_accounts": "Öğrenci hesapları", "staff_accounts": "Personel hesapları", "studios_admin": "Stüdyo yönetimi",
    "plan": "Karne planı", "pool": "Öğrenci havuzu", "suggest": "Dönem önerisi", "course_settings": "Stüdyo ayarları",
    "lessons": "Dersler", "lesson": "Ders bilgileri", "lesson_submit": "Ders teslimi", "duties": "Görevlendirmeler",
    "activities": "Etkinlikler", "surveys": "Anketler", "term_staff": "Dönemin hocaları", "survey": "Anket",
}
SKIP = {"login", "logout", "jury_autosave", "survey_fill"}  # anket cevabının saati kaydedilirse kişiye bağlanabilir


def middleware(get_response):
    def wrapped(request):
        response = get_response(request)
        match = request.resolver_match
        if (request.method == "POST" and response.status_code < 400 and match and match.url_name not in SKIP
                and request.user.is_authenticated):
            queued = getattr(getattr(request, "_messages", None), "_queued_messages", [])
            what = request.POST.get("act") or request.POST.get("action") or ""
            detail = " ".join(str(m) for m in queued) or what
            log(request.user, SCREENS.get(match.url_name, match.url_name or "?"),
                f"{request.path} · {detail}" if detail else request.path)
        return response
    return wrapped


@login_required
def page(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    return render(request, "studios/audit.html", {"rows": AuditLog.objects.select_related("user")[:500]})
