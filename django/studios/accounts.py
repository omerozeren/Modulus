"""Öğrenci girişi, ilk giriş, şifre değiştirme ve geçici şifreler (Flask submissions ve web.student_login).

Ad eşleştirme ve geçici şifre üretimi Flask modülünden gelir.
"""
import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import PBKDF2PasswordHasher, make_password
from django.contrib.auth.views import LoginView
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from modulus.karne_pool import STATUSES
from modulus.submissions import MIN_PW, PW_MODES, ascii_key, name_key, name_matches, new_temp_password
from .models import Setting, StaffFirstLogin, Student

MODE_KEY = "ogrenci_ilk_giris"


class TempHasher(PBKDF2PasswordHasher):
    """Toplu geçici şifre için hafif özet (Flask TEMP_HASH). İlk başarılı girişte varsayılana yükseltilir."""
    algorithm = "pbkdf2_temp"
    iterations = 100_000


def pw_mode():
    value = Setting.objects.filter(key=MODE_KEY).values_list("value", flat=True).first()
    return value if value in PW_MODES else "ad"


def has_password(student):
    return bool(student.user_id and student.user.has_usable_password())


def first_login_hint(student):
    if has_password(student):
        return ""
    if pw_mode() == "ad" and student.name:
        return "İlk girişte şifreniz kayıttaki bütün adınız ve soyadınızdır (ör. Ayşe Nur Yılmaz); boşluk, büyük/küçük harf ve Türkçe karakter fark etmez."
    return "Geçici şifrenizi yürütücünüzden alın."


def ensure_user(student):
    if student.user_id:
        return student.user
    users = get_user_model().objects
    if users.filter(username__iexact=student.number).exists():
        raise ValueError(f"{student.number} kullanıcı adı başka bir hesapta. Önce hesabı düzeltin.")
    user = users.create(username=student.number, first_name=student.name[:150], is_active=student.active)
    user.set_unusable_password()
    user.save(update_fields=["password"])
    student.user = user
    student.save(update_fields=["user"])
    return user


def issue_temp(student):
    user = ensure_user(student)
    password = new_temp_password()
    user.password = make_password(password, hasher="pbkdf2_temp")
    user.save(update_fields=["password"])
    student.must_change = True
    student.save(update_fields=["must_change"])
    return (student.name or "–", student.number, password)


def auto_issue(students):
    """Güvenli kipte şifresi hiç belirlenmemiş etkin öğrencilere geçici şifre. Ad kipinde boş."""
    if pw_mode() != "gecici":
        return []
    return [issue_temp(s) for s in students if s.active and not has_password(s)]


def issue_missing(students):
    """Henüz kendi şifresini belirlememiş bütün etkin öğrenciler (Flask issue_missing, only_new=False)."""
    return [issue_temp(s) for s in students if s.active and s.must_change]


class StudentBackend(ModelBackend):
    """Ad kipinde şifresi henüz olmayan öğrenci ilk girişte adını ve soyadını yazar."""
    def authenticate(self, request, username=None, password=None, **kwargs):
        student = Student.objects.select_related("user").filter(number=(username or "").strip()).first()
        if not student or not student.active or has_password(student) or pw_mode() != "ad":
            return None
        if not name_matches(password or "", student.name):
            return None
        user = ensure_user(student)
        return user if self.user_can_authenticate(user) else None


def _recent(key, span):
    now = time.time()
    return [t for t in cache.get(key, []) if now - t < span]


class Login(LoginView):
    """Flask student_login sınırları: numara veya kullanıcı adı başına 15 dakikada 6, ağ adresi başına 5 dakikada
    200 hatalı deneme. Sınıfta yüzlerce öğrenci aynı adresten girebilir."""
    # shortcut: önbellek işlem başınadır (gunicorn işçisi kadar katlanır); ortak önbellek kurulunca paylaşılır.
    limits = ((900, 6), (300, 200))

    def keys(self):
        name = (self.request.POST.get("username") or "").strip().casefold()
        return ("login:" + name, "login-ip:" + self.request.META.get("REMOTE_ADDR", "?"))

    def post(self, request, *args, **kwargs):
        keys = self.keys()
        if any(len(_recent(k, span)) >= limit for k, (span, limit) in zip(keys, self.limits)):
            return self.render_to_response(self.get_context_data(
                form=self.get_form_class()(request), hint="Çok sayıda hatalı deneme. 15 dakika sonra tekrar deneyin."))
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        for key, (span, _) in zip(self.keys(), self.limits):
            cache.set(key, _recent(key, span) + [time.time()], span)
        student = Student.objects.select_related("user").filter(
            number=(self.request.POST.get("username") or "").strip()).first()
        hint = ""
        if student and not student.active:
            hint = "Bu öğrenci hesabı kapatılmış. Bölüm sekreterliğine ya da yürütücünüze başvurun."
        elif student:
            hint = first_login_hint(student)
        return self.render_to_response(self.get_context_data(form=form, hint=hint))


def must_change_middleware(get_response):
    open_paths = None

    def middleware(request):
        nonlocal open_paths
        open_paths = open_paths or (reverse("password"), reverse("logout"), reverse("privacy"))
        user = request.user
        if (user.is_authenticated and request.path not in open_paths
                and not request.path.startswith(settings.STATIC_URL)):
            student = Student.objects.filter(user=user).only("must_change").first()
            if (student.must_change if student else StaffFirstLogin.objects.filter(user=user).exists()):
                messages.info(request, "İlk girişte kendi şifrenizi belirleyin.")
                return redirect("password")
        return get_response(request)
    return middleware


@login_required
@require_http_methods(["GET", "POST"])
def password(request):
    user = request.user
    student = Student.objects.filter(user=user).first()
    error = ""
    if request.method == "POST":
        old, new, again = (request.POST.get(k, "") for k in ("old", "new", "again"))
        if student:
            known = user.check_password(old) if user.has_usable_password() else (
                pw_mode() == "ad" and name_matches(old, student.name))
            if not known:
                error = "Mevcut şifre hatalı."
            elif len(new) < MIN_PW or new != again:
                error = f"Yeni şifre en az {MIN_PW} karakter olmalı ve iki kez aynı yazılmalı."
            elif (name_key(new) in (name_key(student.name), name_key(student.number))
                  or ascii_key(new) == ascii_key(student.name)):
                error = "Yeni şifre adınız ya da öğrenci numaranız olamaz."
            elif user.has_usable_password() and user.check_password(new):
                error = "Yeni şifre eskisiyle aynı olamaz."
        elif not user.check_password(old):
            error = "Mevcut parola hatalı."
        elif len(new) < 10 or new != again:
            error = "Yeni parola en az 10 karakter olmalı ve iki kez aynı yazılmalı."
        elif user.check_password(new):
            error = "Yeni parola eskisiyle aynı olamaz."
        if not error:
            user.set_password(new)
            user.save(update_fields=["password"])
            update_session_auth_hash(request, user)
            if student:
                student.must_change = False
                student.save(update_fields=["must_change"])
            else:
                StaffFirstLogin.objects.filter(user=user).delete()
            messages.success(request, "Şifreniz kaydedildi." if student else "Parolanız değişti.")
            return redirect("home")
    return render(request, "studios/password.html", {
        "student": student, "error": error, "min_len": MIN_PW if student else 10,
        "hint": first_login_hint(student) if student and student.must_change else ""}, status=422 if error else 200)


def credentials(request, creds, back, title="Öğrenci geçici şifreleri", intro=""):
    return render(request, "studios/credentials.html", {"creds": creds, "back": back, "title": title, "intro": intro})


@login_required
@require_http_methods(["GET", "POST"])
def student_accounts(request):
    """Yönetici: ilk giriş yöntemi, öğrenci arama, hesabı kapatma ve geçici şifre (Flask student_accounts)."""
    if not request.user.is_superuser:
        raise PermissionDenied
    q = request.GET.get("q", "").strip()
    if request.method == "POST":
        act = request.POST.get("act")
        with transaction.atomic():
            if act == "settings":
                mode = request.POST.get("mode", "")
                if mode not in PW_MODES:
                    messages.error(request, "İlk giriş yöntemi geçersiz.")
                else:
                    Setting.objects.update_or_create(key=MODE_KEY, defaults={"value": mode})
                    messages.success(request, "Öğrenci giriş ayarı kaydedildi.")
            elif act == "add":
                from modulus import sheet
                from .pool import set_student
                number = sheet.clean(request.POST.get("number"))
                try:
                    set_student(None, number, sheet.clean(request.POST.get("name")),
                                request.POST.get("status"), bool(request.POST.get("active")))
                except ValueError as exc:
                    transaction.set_rollback(True)
                    messages.error(request, str(exc))
                    return redirect(reverse("student_accounts") + "#ekle")
                messages.success(request, f"{number} öğrenci havuzuna eklendi. Stüdyo planından stüdyoya ekleyebilirsiniz.")
                return redirect(reverse("student_accounts") + "?q=" + number)
            else:
                student = get_object_or_404(Student.objects.select_for_update(of=("self",)).select_related("user"),
                                            pk=request.POST.get("sid") or 0)
                back = reverse("student_accounts") + "?q=" + student.number
                if act == "temp":
                    try:
                        return credentials(request, [issue_temp(student)], back, "Öğrenci geçici şifresi")
                    except ValueError as exc:
                        messages.error(request, str(exc))
                elif act == "toggle":
                    from .pool import set_student
                    set_student(student.pk, student.number, student.name, student.status, not student.active)
                    messages.success(request, f"{student.number} hesabı " +
                                     ("yeniden açıldı." if not student.active else "kapatıldı (pasif)."))
                return redirect(back)
        return redirect(reverse("student_accounts") + (f"?q={q}" if q else ""))
    found = (Student.objects.filter(Q(number__icontains=q) | Q(name__icontains=q)).select_related("user")
             .annotate(entries=Count("enrollment", distinct=True))[:100] if q else [])
    counts = Student.objects.aggregate(total=Count("pk"), active=Count("pk", filter=Q(active=True)),
                                       ready=Count("pk", filter=Q(must_change=False)))
    return render(request, "studios/student_accounts.html", {
        "q": q, "found": found, "counts": counts, "modes": PW_MODES, "mode": pw_mode(), "statuses": STATUSES})
