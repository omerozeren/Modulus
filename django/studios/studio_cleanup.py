"""Yönetim ekranındaki tekil ve toplu silmelerin ortak denetimleri."""
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q

from modulus.db import academic_key
from .models import (Course, CourseFile, Delivery, Enrollment, GuestEntry, Jury, Preview, Review,
                     StudioChoice, SurveyAnswer, log)


def with_final_status(courses):
    # Hakem kararı varsa o projenin kesin notudur. Aksi hâlde onaylı final katkılarını kontrol et.
    # Böyle bir stüdyo ancak ikinci bir onayla silinir; taslaklar, vize puanları ve sıfır notları bunu gerektirmez.
    panels = Jury.objects.filter(entry__course_id=OuterRef("pk"), final__gt=0)
    reviews = Review.objects.filter(jury__entry__course_id=OuterRef("pk"), jury__final__isnull=True,
                                    locked__isnull=False, score__gt=0)
    positive = Q(levels__contains=[1]) | Q(levels__contains=[2]) | Q(levels__contains=[3]) | Q(levels__contains=[4])
    guests = GuestEntry.objects.filter(positive, jury__entry__course_id=OuterRef("pk"), jury__final__isnull=True,
                                       guest__exam="final", status="puan")
    return courses.annotate(has_final=Exists(panels) | Exists(reviews) | Exists(guests))


def overview(courses):
    midterm = (Q(enrollments__jury__midterm1__isnull=False) | Q(enrollments__jury__midterm2__isnull=False)
               | Q(enrollments__jury__guest_entries__guest__exam__in=("vize1", "vize2"),
                   enrollments__jury__guest_entries__status="puan"))
    return with_final_status(courses).annotate(
        midterms=Count("enrollments", filter=midterm, distinct=True),
        deliveries=Count("enrollments__delivery", filter=~Q(enrollments__delivery__pdf=""), distinct=True),
        student_count=Count("enrollments", distinct=True),
    )


def remove_unused_files(names):
    # Aynı depolama yolunu kullanan başka bir kaydı etkileme.
    used = set()
    for model, field in ((Delivery, "pdf"), (CourseFile, "stored"), (Preview, "stored")):
        used.update(model.objects.filter(**{field + "__in": names}).values_list(field, flat=True))
    for path in names - used:
        default_storage.delete(path)


def remove_course(course, actor, graded=False):
    rows = Enrollment.everything.filter(course=course)
    docs = Delivery.objects.filter(entry__course=course)
    names = set(docs.values_list("pdf", flat=True))
    names.update(course.files.values_list("stored", flat=True))
    names.update(Preview.objects.filter(entry__course=course).values_list("stored", flat=True))
    names.discard("")
    StudioChoice.objects.filter(student_id__in=rows.values("student_id"), period=academic_key(course.term),
                                studio=course.studio).delete()
    log(actor, "Stüdyo silindi", f"{course} · kayıt {course.pk} · {rows.count()} öğrenci · {len(names)} dosya"
        + (" · onaylı final notu vardı" if graded else ""))
    SurveyAnswer.objects.filter(course=course).delete()
    docs.delete()
    Jury.objects.filter(entry__course=course).delete()
    rows.delete()
    course.delete()
    if names:
        transaction.on_commit(lambda: remove_unused_files(names), robust=True)


@transaction.atomic
def delete_selected(actor, data):
    if not actor.is_superuser:
        raise PermissionDenied
    if data.get("confirm") != "yes":
        raise ValueError("Güncel stüdyoyu kontrol edip silmeyi onaylayın.")
    requested = (data.getlist("selected") if data.get("act") == "delete_selected"
                 else [f"{data.get('cid')}:{data.get('revision')}"])
    revisions = {}
    for item in requested:
        key, _, version = item.partition(":")
        if not key.isdecimal() or len(key) > 18 or int(key) in revisions:
            raise ValueError("Stüdyo seçimini kontrol edin.")
        revisions[int(key)] = version
    if not revisions:
        raise ValueError("Silinecek stüdyoları seçin.")
    # Kilit alındıktan sonra yeni sorguyla final girişlerini de kontrol et.
    courses = list(Course.objects.select_for_update().filter(pk__in=revisions).order_by("pk"))
    if len(courses) != len(revisions) or any(revisions[c.pk] != str(c.revision) for c in courses):
        raise ValueError("Güncel stüdyoyu kontrol edip silmeyi onaylayın.")
    graded = set(with_final_status(Course.objects.filter(pk__in=revisions)).filter(has_final=True)
                 .values_list("pk", flat=True))
    if graded and data.get("confirm_final") != "yes":
        names = ", ".join(str(c) for c in courses if c.pk in graded)
        raise ValueError(f"Onaylı final notu var: {names}. Silmek için final notlarının silineceğini de onaylayın. "
                         "Hiçbir stüdyo silinmedi.")
    label = str(courses[0]) if len(courses) == 1 else f"{len(courses)} stüdyo"
    for course in courses:
        remove_course(course, actor, course.pk in graded)
    return label
