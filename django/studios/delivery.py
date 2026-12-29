from uuid import uuid4

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import F
from django.http import JsonResponse, FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_http_methods

from .models import Course, Deadline, Delivery, Enrollment, Jury, KINDS


class Schedule(forms.Form):
    opens = forms.DateTimeField(required=False)
    due = forms.DateTimeField()


class Extension(forms.Form):
    due = forms.DateTimeField()
    reason = forms.CharField(min_length=5, max_length=300)


def entries(user, course):
    rows = course.enrollments.filter(group__course=course)
    if not user.is_superuser and user.pk != course.coordinator_id:
        rows = rows.filter(group__teachers=user)
    return rows


def own(user):
    return Enrollment.objects.filter(student__user=user, course__closed=False,
                                     course__published_at__isnull=False, group__course_id=F("course_id"))


def window(slot, work):
    if not slot:
        return None, "Tarih belirlenmedi"
    due = max(slot.due, work.extension or slot.due)
    now = timezone.now()
    if slot.opens and now < slot.opens:
        return due, "Henüz açılmadı"
    return due, "Süre doldu" if now > due else "Açık"


@login_required
@xframe_options_sameorigin
def download(request, pk, kind):
    work = get_object_or_404(Delivery.objects.select_related("entry__course").exclude(pdf=""),
                             entry_id=pk, kind=kind, entry__course__published_at__isnull=False)
    from .miak_views import can_review  # genel koordinatör MiAK örneklerini salt izler
    mine = Enrollment.objects.filter(student__user=request.user, course__published_at__isnull=False)  # kapanmış dönem dahil
    from .sergi_views import can_publish, submitted
    showcase = kind == "final" and can_publish(request.user) and submitted(request.user, pk)
    if not mine.filter(pk=pk).exists() and not showcase and not can_review(request.user) and not entries(
            request.user, work.entry.course).filter(pk=pk).exists():
        raise Http404
    return pdf_response(request, work.pdf.open(), f"{kind}-{pk}.pdf")


def pdf_response(request, file, name):
    """Tarayıcıda önizleme; ?indir=1 ile indirme. Tür sabittir, içerik başka bir tür olarak yorumlanamaz."""
    response = FileResponse(file, as_attachment=request.GET.get("indir") == "1", filename=name,
                            content_type="application/pdf")
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def file_sha(file):
    import hashlib
    h = hashlib.sha256()
    for chunk in file.chunks():
        h.update(chunk)
    file.seek(0)
    return h.hexdigest()


def valid_pdf(file):
    if not file or not file.name.lower().endswith(".pdf") or not 10 <= file.size <= 100*1024*1024:
        return False
    header = file.read(5)
    file.seek(max(0, file.size-1024))
    tail = file.read()
    file.seek(0)
    return header == b"%PDF-" and b"%%EOF" in tail


@login_required
@require_http_methods(["GET", "POST"])
def student(request, pk, kind):
    if kind not in KINDS:
        raise Http404
    entry = get_object_or_404(own(request.user).select_related("course"), pk=pk)
    error, status = "", 200
    if request.method == "POST":
        file = request.FILES.get("pdf")
        with transaction.atomic():
            entry = get_object_or_404(own(request.user).select_for_update(of=("self",)).select_related("course"), pk=pk)
            slot = Deadline.objects.filter(course=entry.course, kind=kind).first()
            work = Delivery.objects.filter(entry=entry, kind=kind).first() or Delivery(entry=entry, kind=kind)
            if window(slot, work)[1] != "Açık":
                error, status = "Teslim şu anda açık değil.", 422
            elif request.POST.get("version") != str(work.version):
                error, status = "Teslim değişti. Güncel dosyayı kontrol edin.", 409
            elif not valid_pdf(file):
                error, status = "En fazla 100 MB boyutunda geçerli bir PDF seçin.", 422
            else:
                old = work.pdf.name
                work.sha256 = file_sha(file)
                work.pdf.save(f"{uuid4().hex}.pdf", file, save=False)
                work.version += 1
                work.uploaded = timezone.now()
                work.save()
                if old and not Jury.objects.filter(entry=entry, documents__contains={kind: {"name": old}}).exists():
                    transaction.on_commit(lambda: default_storage.delete(old))
                if request.headers.get("X-Requested-With") == "fetch":  # teslim.js ilerleme çubuğu
                    return JsonResponse({"ok": True, "msg": "Teslim kaydedildi."})
                messages.success(request, "Teslim kaydedildi.")
                return redirect(request.path)
        if request.headers.get("X-Requested-With") == "fetch":
            return JsonResponse({"ok": False, "msg": error}, status=status)
    slot = Deadline.objects.filter(course=entry.course, kind=kind).first()
    work = Delivery.objects.filter(entry=entry, kind=kind).first() or Delivery()
    due, state = window(slot, work)
    return render(request, "studios/delivery.html", dict(entry=entry, kinds=KINDS, kind=kind,
                  slot=slot, work=work, state=state, due=due, error=error), status=status)


@transaction.atomic
def change(course, user, kind, data, manager):
    action = data.get("action")
    if action == "schedule":
        if not manager:
            raise PermissionDenied
        form = Schedule(data)
        if not form.is_valid():
            return "Teslim tarihini ve saatini kontrol edin."
        values = form.cleaned_data
        if values["opens"] and values["opens"] >= values["due"]:
            return "Açılış son teslimden önce olmalı."
        Deadline.objects.update_or_create(course=course, kind=kind, defaults=values)
        return
    entry = get_object_or_404(entries(user, course).select_for_update(of=("self",)),
                              pk=data.get("entry") if data.get("entry", "").isdecimal() else None)
    work, _ = Delivery.objects.get_or_create(entry=entry, kind=kind)
    if action == "clear":
        work.extension, work.reason = None, ""
    else:
        form = Extension(data)
        slot = Deadline.objects.filter(course=course, kind=kind).first()
        if action != "extend" or not slot or not form.is_valid() or form.cleaned_data["due"] <= slot.due:
            return "Son teslimden ileri bir tarih ve en az beş karakterlik gerekçe girin."
        work.extension, work.reason = form.cleaned_data["due"], form.cleaned_data["reason"]
    work.save()


@transaction.atomic
def mark_absent(course, user, data):
    """Dönem devamsızı: grubun yürütücüsü ya da yönetici; girilmiş notlar silinmez, geri alınabilir."""
    from .jury import set_absent
    course = Course.objects.select_for_update().get(pk=course.pk)
    if course.closed or data.get("value") not in ("0", "1"):
        raise PermissionDenied
    entry = get_object_or_404(entries(user, course).select_related("student"),
                              pk=data.get("entry") if data.get("entry", "").isdecimal() else None)
    value = data.get("value") == "1"
    set_absent(course, entry, value)
    who = f"{entry.student.name} ({entry.student.number})"
    return (f"{who} dönem devamsızı işaretlendi: puanlama, bekleyen görevler ve başarı hesapları dışında. "
            "Girilmiş notlar silinmedi." if value else
            f"{who} yeniden değerlendirmede: önceki notları geri geldi, eksik görevler yeniden atandı.")


@transaction.atomic
def temp_passwords(request, course):
    """Grubun yürütücüsü veya yönetici: bir öğrenciye ya da ilk girişini bekleyen herkese geçici şifre."""
    from .accounts import credentials, issue_missing, issue_temp
    rows = entries(request.user, course).select_related("student__user")
    try:
        if request.POST["action"] == "temp_one":
            entry = get_object_or_404(rows, pk=request.POST.get("entry") if request.POST.get("entry", "").isdecimal() else None)
            creds = [issue_temp(entry.student)]
        else:
            creds = issue_missing([e.student for e in rows])
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect(request.get_full_path())
    if not creds:
        messages.success(request, "İlk girişini bekleyen öğrenci yok: herkes kendi şifresini belirlemiş.")
        return redirect(request.get_full_path())
    return credentials(request, creds, request.get_full_path())


@login_required
@require_http_methods(["GET", "POST"])
def roster(request, pk, kind):
    if kind not in KINDS:
        raise Http404
    course = get_object_or_404(Course.objects.visible_to(request.user), pk=pk, published_at__isnull=False)
    manager = request.user.is_superuser or course.coordinator_id == request.user.pk
    error = ""
    if request.method == "POST":
        if course.closed:
            raise PermissionDenied
        if request.POST.get("action") == "absent":
            messages.success(request, mark_absent(course, request.user, request.POST))
            return redirect(request.get_full_path())
        if request.POST.get("action") in ("temp_one", "temp_list"):
            return temp_passwords(request, course)
        error = change(course, request.user, kind, request.POST, manager)
        if not error:
            messages.success(request, "Değişiklik kaydedildi.")
            return redirect(request.get_full_path())
    rows = entries(request.user, course).select_related("student", "group")
    works = {w.entry_id: w for w in Delivery.objects.filter(entry__in=rows, kind=kind)}
    missing = request.GET.get("eksik") == "1"
    items = [(row, works.get(row.pk)) for row in rows
             if not missing or not (row.absent or (row.pk in works and works[row.pk].pdf))]
    slot = Deadline.objects.filter(course=course, kind=kind).first()
    return render(request, "studios/roster.html", dict(course=course, kinds=KINDS, kind=kind, kind_label=KINDS[kind], items=items,
                  manager=manager, slot=slot, missing=missing, error=error), status=422 if error else 200)


@login_required
@require_http_methods(["GET", "POST"])
def attendance(request, pk):
    course = get_object_or_404(Course.objects.visible_to(request.user), pk=pk, published_at__isnull=False)
    if request.method == "POST":
        messages.success(request, mark_absent(course, request.user, request.POST))
        return redirect("attendance", pk=pk)
    rows = entries(request.user, course).select_related("group", "student").order_by("group__code", "student__number")
    return render(request, "studios/attendance.html", dict(course=course, rows=rows))
