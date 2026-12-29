from django import template
from django.urls import reverse

from studios.models import Course

register = template.Library()


@register.inclusion_tag("studios/course_tabs.html", takes_context=True)
def course_tabs(context, course):
    request = context["request"]
    user = request.user
    here = request.resolver_match.url_name
    manage = user.is_superuser or user.pk == course.coordinator_id
    teaches = course.published_at and course.groups.filter(teachers=user).exists()
    exam = context.get("exam") or context.get("kind") or "final"
    if exam not in ("vize1", "vize2"):
        exam = "final"
    if here == "vize" and exam == "final":
        exam = "vize1"
    section = request.GET.get("bolum")
    step = {
        "course": "overview", "course_settings": "settings",
        "course_miak": "settings" if section == "esleme" else "miak",
        "course_files": {"baslangic": "settings", "ders": "files"}.get(section, "miak"),
        "attendance": "attendance", "results": "results", "vize_form": exam, "jury_manage": exam,
        "team_finals": "final", "jury_vote": "final",
    }.get(here, exam)

    def url(view, *args):
        return reverse(view, args=[course.pk, *args])

    files = url("course_files")
    miak = url("course_miak")
    settings = url("course_settings")
    plan = url("plan")
    steps = [("overview", "", "Genel bakış", url("course")),
             ("settings", "1", "Dönem başı", settings), ("files", "2", "Ders dosyası", files + "?bolum=ders")]
    links = []
    if step == "settings":
        links = [("Kurallar ve ölçütler", settings), ("MİAK eşleştirmeleri", miak + "?bolum=esleme#miak"),
                 ("Dönem başı dosyaları", files + "?bolum=baslangic")]
    elif step == "files":
        links = [("Ders dosyası · EK 3", files + "?bolum=ders"), ("Grup dosyaları", files + "?bolum=baslangic")]
    if course.published_at:
        for key, label in (("vize1", "1. Vize"), ("vize2", "2. Vize")):
            path = url("vize") + "?sinav=" + key if teaches else url("roster", key)
            steps.append((key, "", label, path))
        if manage or teaches:
            steps.append(("attendance", "", "Devamsızlık", url("attendance")))
        final = url("jury_manage") if manage else url("team_finals") if teaches else url("roster", "final")
        steps.extend([("final", "4", "Final", final), ("results", "5", "Sonuçlar", url("results"))])
        if step in ("vize1", "vize2", "final"):
            if step == "final":
                if manage:
                    links.append(("Final jüri dağılımı", url("jury_manage") + "#dagitim"))
                links += [("Final teslim tarihi", url("roster", "final")),
                          ("Süreç teslim tarihi", url("roster", "surec"))]
            else:
                links.append(("Teslim tarihi", url("roster", step)))
            if teaches:
                guest = url("guests") + "?sinav=" + step
                links += [("Konuk jüri ekle", guest + "#uyeler"), ("Not hesabı ve ağırlıklar", guest + "#agirlik"),
                          ("Konuk jüri not girişi", guest + "#notlar")]
                if step == "final":
                    links.append(("Yürütücü not girişi", url("team_finals")))
                else:
                    links.append((step[-1] + ". vize not girişi", url("vize") + "?sinav=" + step))
            elif manage:
                links += [("Konuk jüri ve not hesabı", url("jury_manage") + "?sinav=" + step),
                          ("Grup notlarını incele", url("results"))]
    steps.append(("miak", "6", "MİAK dosyası", miak))
    if step == "miak":
        links = [("Dosya kontrolü ve örnekler", files), ("Ders dosyası", files + "?bolum=ders")]
        if manage:
            links.insert(0, ("Eksik dosyalar", miak + "#miak-ozet"))
            links.append(("Dönem kapanışı", settings + "#kapanis"))
    if user.has_perm("studios.manage_karne") and step in ("overview", "settings"):
        links.append(("Karne planı", plan))
    if not Course.objects.visible_to(user).filter(pk=course.pk).exists():  # yalnızca MİAK yetkisi olan inceleyici
        steps, links = [], [("Eşleştirme", miak + "?bolum=esleme#miak"), ("MİAK dosyası", miak),
                            ("Dosya kontrolü ve örnekler", files), ("Ders dosyası", files + "?bolum=ders")]
    return dict(steps=steps, step=step, links=links, path=request.get_full_path())
