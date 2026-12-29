"""Görevlendirmeler: yöneticinin koordinatörleri ve ekipleri belirlediği tek ekran."""
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from .miak_views import GENERAL_KEY, general_id
from .models import Department, Setting
from .pool import label, teachers
from .staff import PERMS, perm, staff_users

COMMON = ("Bina Bilgisi", "Yapı Bilgisi", "Mimarlık Tarihi", "Restorasyon")


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def page(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    people = {pk: u for pk, u in teachers().items() if u.is_active}
    if request.method == "POST":
        change(request, people)
        return redirect("duties")
    teams = [dict(key=key, name=name, text=text, rows=[(u.pk, label(u), u.is_active) for u in perm(key).user_set.filter(
        is_superuser=False, student__isnull=True).order_by("first_name", "username")]) for key, (_, name, text) in PERMS.items()]
    for team in teams:
        active = sum(row[2] for row in team["rows"])
        team["short"] = team["key"] == "miak" and active < 2
    return render(request, "studios/duties.html", {
        "general": general_id(), "general_name": dict((pk, label(u)) for pk, u in people.items()).get(general_id(), ""),
        "closed": get_user_model().objects.filter(pk=general_id() or 0, is_active=False).first(),
        "departments": Department.objects.select_related("head").annotate(n=Count("lessons")),
        "teams": teams, "people": [(pk, label(u)) for pk, u in people.items()], "common": COMMON})


def change(request, people):
    data, act = request.POST, request.POST.get("act")

    def number(name):
        return int(data[name]) if data.get(name, "").isdecimal() else 0
    who = number("user")
    if act == "general":
        if who and who not in people:
            messages.error(request, "Etkin bir personel hesabı seçin.")
            return
        Setting.objects.update_or_create(key=GENERAL_KEY, defaults={"value": str(who) if who else ""})
        messages.success(request, "Genel stüdyo koordinatörü güncellendi.")
    elif act in ("grant", "revoke"):
        if data.get("team") not in PERMS:
            raise Http404
        user = get_object_or_404(staff_users(), pk=who)
        if act == "grant" and not user.is_active:
            messages.error(request, "Etkin bir personel hesabı seçin.")
            return
        (user.user_permissions.add if act == "grant" else user.user_permissions.remove)(perm(data["team"]))
        messages.success(request, f"{label(user)} · {PERMS[data['team']][1]} {'verildi' if act == 'grant' else 'alındı'}.")
    elif act == "common":
        have = {n.casefold() for n in Department.objects.values_list("name", flat=True)}
        Department.objects.bulk_create([Department(name=n) for n in COMMON if n.casefold() not in have])
        messages.success(request, "Anabilim dalları eklendi. Koordinatörlerini seçin.")
    elif act in ("create", "save", "delete"):
        department(request, act, people, number)
    else:
        raise Http404


def department(request, act, people, number):
    row = Department() if act == "create" else get_object_or_404(Department, pk=number("id"))
    if act == "delete":
        if row.lessons.exists():
            messages.error(request, f"{row.name} silinmedi: üzerinde ders kaydı var.")
        else:
            row.delete()
            messages.success(request, "Anabilim dalı silindi.")
        return
    name, head = " ".join(request.POST.get("name", "").split())[:120], number("head")
    if not name or (head and head not in people and head != row.head_id):
        messages.error(request, "Anabilim dalının adını yazın ve koordinatörü listeden seçin.")
    elif Department.objects.filter(name__iexact=name).exclude(pk=row.pk).exists():
        messages.error(request, f"{name} zaten var.")
    else:
        row.name, row.head_id = name, head or None
        row.save()
        messages.success(request, f"{name} kaydedildi.")
