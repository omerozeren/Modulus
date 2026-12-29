"""Yönetici ekranları: personel hesapları ve stüdyo açma (Flask /hesaplar, /yeni, /yeni/kopya, /koordinatorler).

Django yönetim paneli kullanıcıya gösterilmez; bu işler buradan yapılır.
"""
import json
from collections import Counter

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Permission
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from modulus import balance, sheet as sheetmod, xlsx
from modulus.service import new_password, slug
from .accounts import credentials
from .miak_views import general_id
from .models import Course, Review, StaffFirstLogin, StudioGroup

def superuser_required(view):
    @login_required
    def wrapped(request, *args, **kwargs):
        if not request.user.is_superuser:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapped


def staff_users():
    return get_user_model().objects.filter(student__isnull=True, is_superuser=False)


PERMS = {"karne": ("manage_karne", "Karne yetkisi", "Öğrencileri stüdyo ve gruplara dağıtır, dönem planını kesinleştirir."),
         "miak": ("manage_miak", "MİAK yetkisi", "Eşlemeleri onaylar; MiAK raporunu ve ziyaret dosyasını görür."),
         "etkinlik": ("manage_events", "Etkinlik yetkisi", "Etkinlikleri toplar, kontrol eder ve rapora alır."),
         "sergi": ("manage_showcase", "Sergi ve bülten yetkisi", "Hocaların gönderdiği projeleri inceler, sergiyi yayımlar, bülteni hazırlar. Notları görmez."),
         "anket": ("manage_surveys", "Anket yetkisi", "Öğrenci anketlerini hazırlar, açar ve kapatır. Cevapları görmez; cevapları yalnızca yönetici görür.")}


def perm(key):
    return Permission.objects.get(codename=PERMS[key][0], content_type__app_label="studios")


def chosen_perms(data):
    return [perm(key) for key in PERMS if data.get(key)]


def issue(user):
    """Geçici parola: ilk girişte değiştirilir (Flask reset + must_change)."""
    password = new_password()
    user.password = make_password(password, hasher="pbkdf2_temp")
    user.save(update_fields=["password"])
    StaffFirstLogin.objects.get_or_create(user=user)
    return (user.get_full_name() or "–", user.username, password)


def find_staff(email, staff_no):
    users = get_user_model().objects
    return ((email and users.filter(email__iexact=email).first())
            or (staff_no and users.filter(username__iexact=slug(staff_no)).first()) or None)


def bulk_create(rows, perms, dry):
    """Flask create_accounts_bulk: rows [{name, email, staff_no}]; kayıtlı kişiye yeni hesap açılmaz.
    shortcut: Django kullanıcısında personel no alanı yok; yalnız personel no verilirse kullanıcı adı odur."""
    rows = [{"name": sheetmod.clean(r.get("name", "")), "email": sheetmod.clean(r.get("email", "")).lower(),
             "staff_no": sheetmod.clean(r.get("staff_no", ""))} for r in rows]
    out, creds, taken = [], [], set()
    for r, chk in zip(rows, sheetmod.validate(rows, "accounts")):
        errs = dict(chk["errors"])
        if not r["email"] and not r["staff_no"] and not errs:
            errs["email"] = "E-posta ya da personel no gerekli"
        if errs:
            out.append({"status": "hata", "msg": "; ".join(errs.values()), "errors": errs})
            continue
        row = find_staff(r["email"], r["staff_no"])
        if row:
            out.append({"status": "kayitli", "msg": f"Hesabı zaten var: {row.username}. Yeni hesap açılmaz.",
                        "errors": {}})
            continue
        base = slug(r["email"].split("@")[0] if r["email"] else r["staff_no"])
        username, n = base, 1
        while username in taken or get_user_model().objects.filter(username__iexact=username).exists():
            n += 1
            username = f"{base}{n}"
        taken.add(username)
        out.append({"status": "yeni", "msg": f"{'Açılacak' if dry else 'Açıldı'}: {username}", "errors": {}})
        if not dry:
            first, _, last = r["name"].rpartition(" ")
            user = get_user_model().objects.create(username=username, email=r["email"],
                                                   first_name=(first or last)[:150], last_name=last[:150] if first else "")
            user.user_permissions.add(*perms)
            creds.append(issue(user))
    return out, creds


@login_required
@require_http_methods(["POST"])
def sheet_parse(request):
    """Flask /tablo/cozumle: yapıştırılan metni ya da .xlsx/.csv dosyasını tabloya çevirir; hiçbir şey kaydetmez."""
    if hasattr(request.user, "student"):
        raise PermissionDenied
    data = request.POST
    kind = data.get("kind", "")
    if kind not in sheetmod.KINDS:
        return JsonResponse({"error": "Tablo türü geçersiz."}, status=400)
    try:
        if "file" in request.FILES:
            up = request.FILES["file"]
            if up.size > 10 * 1024 * 1024:
                raise ValueError("Dosya 10 MB'tan büyük.")
            grid = xlsx.read_file(up.name or "", up.read())
        elif data.get("grid"):
            grid = json.loads(data["grid"])
            if not isinstance(grid, list):
                raise ValueError("Tablo okunamadı.")
        else:
            grid = sheetmod.parse_text(data.get("text", ""))
        roles = json.loads(data["roles"]) if data.get("roles") else None
        header = {"1": True, "0": False}.get(data.get("header", ""))
        res = sheetmod.from_grid(grid, kind, roles, header)
        groups = json.loads(data.get("groups") or "null")
    except (ValueError, TypeError) as exc:
        return JsonResponse({"error": str(exc) or "Tablo okunamadı."}, status=400)
    res["checks"] = sheetmod.validate(res["rows"], kind, set(groups) if isinstance(groups, list) else None)
    return JsonResponse(res)


def sheet_rows(request):
    try:
        rows = json.loads(request.POST.get("rows") or "[]")
    except ValueError:
        rows = None
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows) or len(rows) > sheetmod.MAX_ROWS:
        raise ValidationError("Tablo okunamadı.")
    return [{k: str(v if v is not None else "")[:300] for k, v in r.items()} for r in rows]


STAFF_INTRO = "Parolalar <b>yalnızca bir kez</b> gösterilir. Kişi kullanıcı adı ve bu parolayla girer, ilk girişte kendi parolasını belirler."


def left_behind(user, freed):
    """Hesabı kapatılan kişiden boşta kalan ve yeniden atanması gereken işler."""
    out = [f"{name} için {n} bağımsız jüri görevi (Jüri ekranından yeniden dağıtın)" for name, n in sorted(freed.items())]
    out += [f"{g.course} {g.code} grubunun başka yürütücüsü yok" for g in StudioGroup.objects.filter(
        teachers=user, course__closed=False).exclude(pk__in=StudioGroup.objects.filter(teachers__is_active=True))
        .select_related("course").order_by("course__studio", "code")]
    out += [f"{c} koordinatörlüğü" for c in Course.objects.filter(coordinator=user, closed=False)]
    out += [f"{d.name} koordinatörlüğü" for d in user.departments.all()]
    if general_id() == user.pk:
        out.append("genel stüdyo koordinatörlüğü")
    return out


@superuser_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def accounts(request):
    if request.method == "POST":
        act, data = request.POST.get("act"), request.POST
        if act == "create" and "rows" in data:
            try:
                rows = sheet_rows(request)
            except ValidationError as exc:
                return JsonResponse({"error": exc.messages[0]}, status=400)
            dry = data.get("dry") == "1"
            results, creds = bulk_create(rows, chosen_perms(data), dry)
            if dry:
                transaction.set_rollback(True)
                return JsonResponse({"results": results})
            failed = [{**r, "_res": x} for r, x in zip(rows, results) if x["status"] == "hata"]
            n = sum(x["status"] == "yeni" for x in results)
            messages.success(request, f"{n} hesap açıldı." + (f" {len(failed)} satır kaydedilemedi; tabloda işaretli."
                                                              if failed else ""))
            if creds:
                return credentials(request, creds, reverse("staff_accounts"), "Hesaplar açıldı", STAFF_INTRO)
            return render_accounts(request, failed, 422 if failed else 200)
        if act == "create":
            name = " ".join(data.get("name", "").split())
            username = " ".join(data.get("username", "").split())
            if not username or (" " in username and username.casefold() == name.casefold()):
                username = slug(name)
            else:
                username = username.replace("İ", "i").lower()
            email = data.get("email", "").strip()
            try:
                if " " in username:
                    raise ValidationError("Kullanıcı adını boşluksuz yazın veya otomatik oluşturmak için boş bırakın.")
                UnicodeUsernameValidator()(username)
                if email:
                    validate_email(email)
                if not name or len(name) > 150 or not 2 <= len(username) <= 150:
                    raise ValidationError("Ad soyad ve en az 2 karakterlik kullanıcı adı yazın.")
                if get_user_model().objects.filter(username__iexact=username).exists():
                    raise ValidationError(f"“{username}” kullanıcı adı kullanılıyor. Hesap listesini kontrol edin.")
                if email and find_staff(email, ""):
                    raise ValidationError(f"Bu e-postayla zaten bir hesap var: {find_staff(email, '').username}. "
                                          "Yeni hesap açılmadı.")
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
                return redirect("staff_accounts")
            first, _, last = name.rpartition(" ")
            user = get_user_model().objects.create(username=username, first_name=(first or last)[:150],
                                                   last_name=last[:150] if first else "", email=email)
            user.user_permissions.add(*chosen_perms(data))
            return credentials(request, [issue(user)], reverse("staff_accounts"), "Hesap açıldı", STAFF_INTRO)
        user = get_object_or_404(staff_users().select_for_update(of=("self",)), pk=data.get("uid") or 0)
        if act == "reset":
            return credentials(request, [issue(user)], reverse("staff_accounts"), "Geçici parola", STAFF_INTRO)
        if act == "toggle":
            user.is_active = not user.is_active
            user.save(update_fields=["is_active"])
            if not user.is_active:
                # Flask gibi: kapanan hesabın kilitsiz bağımsız ve hakem görevleri yeniden dağıtılabilir olur.
                from .jury import INDEPENDENT, assign_referees, release_invalid
                freed = Counter(str(r.jury.entry.course) for r in Review.objects.filter(
                    reviewer=user, locked__isnull=True, role__in=INDEPENDENT, jury__entry__course__closed=False,
                    jury__entry__absent=False).select_related("jury__entry__course"))
                busy = Review.objects.filter(reviewer=user, locked__isnull=True).values("jury__entry__course")
                for course in Course.objects.select_for_update().filter(pk__in=busy).order_by("pk"):
                    release_invalid(course)
                    assign_referees(course)
                left = left_behind(user, freed)
                if left:
                    messages.warning(request, f"{user.username} hesabından boşta kalanlar: {'; '.join(left)}.")
            messages.success(request, f"{user.username} hesabı " + ("açıldı." if user.is_active else "kapatıldı."))
        return redirect("staff_accounts")
    return render_accounts(request, [])


def render_accounts(request, drafts, status=200):
    users = staff_users().order_by("-is_active", "first_name", "last_name", "username").prefetch_related("course_set", "departments")
    users, roles = list(users), {}
    for key, (_, name, _) in PERMS.items():
        for pk in perm(key).user_set.values_list("pk", flat=True):
            roles.setdefault(pk, []).append(name)
    for u in users:
        u.roles = roles.get(u.pk, [])
    pending = set(StaffFirstLogin.objects.values_list("user_id", flat=True))
    return render(request, "studios/staff_accounts.html", {
        "users": users, "perms": [(key, name, text) for key, (_, name, text) in PERMS.items()], "pending": pending, "drafts": json.dumps(drafts, ensure_ascii=False),
        "columns": json.dumps(sheetmod.KINDS["accounts"], ensure_ascii=False)}, status=status)


@superuser_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def studios(request):
    staff = get_user_model().objects.filter(is_active=True, student__isnull=True).order_by("first_name", "username")
    if request.method == "POST":
        data = request.POST
        coordinator = staff.filter(pk=data.get("coordinator") or 0).first()
        if data.get("coordinator") and coordinator is None:
            messages.error(request, "Koordinatör için etkin bir personel hesabı seçin.")
            return redirect("studios_admin")
        if data.get("act") == "open_term":
            from .rollover import open_term
            try:
                term, opened, n, missing = open_term(data.get("source", ""), data.get("term", ""))
            except ValueError as exc:
                messages.error(request, str(exc))
            else:
                if opened or n:
                    messages.success(request, f"{term} açıldı: {len(opened)} stüdyo ve {n} ders hocalarıyla geldi. Değişen yürütücüleri Karne yetkilisi, ders hocalarını anabilim dalı koordinatörü düzeltir.")
                else:
                    messages.success(request, f"{term} zaten hazır; eklenecek stüdyo ya da ders yok.")
                if missing:
                    messages.warning(request, f"Atanması gerekenler: {', '.join(missing)}.")
            return redirect("studios_admin")
        if data.get("act") == "create":
            term = " ".join(data.get("term", "").split())[:60]
            from .rollover import copy_groups, copy_people, copy_settings
            source = Course.objects.filter(pk=data.get("source") or 0).first()
            if not term or data.get("studio") not in Course.STUDIO_CODES:
                messages.error(request, "Dönem ve stüdyo seçin.")
                return redirect("studios_admin")
            try:
                with transaction.atomic():
                    course = Course(term=term, studio=data["studio"], coordinator=coordinator)
                    if source:
                        copy_settings(source, course)
                    course.save()
            except IntegrityError:
                messages.error(request, f"{balance.title(data['studio'])} · {term} zaten var.")
                return redirect("studios_admin")
            if source:
                # Flask kopyası gibi: kurallar, ölçütler, gruplar ve yürütücüler; öğrenci ve döneme ait kayıt gelmez.
                copy_people(source, course)
                copy_groups(source, course)
            messages.success(request, f"{course} açıldı." + (f" Gruplar {source} kaynağından kopyalandı."
                                                            if source else " Grupları Karne ekranından ekleyin."))
            return redirect("studios_admin")
        if data.get("act") in ("delete", "delete_selected"):
            from .studio_cleanup import delete_selected
            from django.db.models.deletion import ProtectedError
            try:
                label = delete_selected(request.user, data)
            except ValueError as exc:
                messages.error(request, str(exc))
            except ProtectedError:
                messages.error(request, "Bağlı kayıtlar bulunduğu için stüdyo silinmedi.")
            else:
                messages.success(request, f"{label} silindi. Öğrenci havuzu ve hesaplar korundu.")
            return redirect("studios_admin")
        # Açık kalan form Karne sürümünü ya da kesinleştirmeyi geri alamaz: yalnızca bu iki alan yazılır.
        course = get_object_or_404(Course.objects.select_for_update(), pk=data.get("cid") or 0)
        course.coordinator = coordinator
        course.closed = data.get("closed") == "1"
        course.save(update_fields=["coordinator", "closed"])
        messages.success(request, f"{course} kaydedildi.")
        return redirect("studios_admin")
    from .rollover import proposal
    from .studio_cleanup import overview
    sources, source, next_term = proposal()
    courses = overview(Course.objects.select_related("coordinator").order_by("closed", "-term", "studio"))
    return render(request, "studios/studios_admin.html", {
        "sources": sources, "source": source, "next_term": next_term, "courses": courses, "staff": staff, "codes": Course._meta.get_field("studio").choices})
