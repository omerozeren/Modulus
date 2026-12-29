"""Django kayıtlarını Flask `service.course_results` biçimine çevirir.

MİAK, analiz, gelişim, sergi ve rapor hesapları Flask'ta bu biçim üzerinde çalışan saf fonksiyonlardır; bu
uyarlayıcı sayesinde o fonksiyonlar değiştirilmeden kullanılır (mantık tek yerde kalır).
Rol adları: team → "Ekip", first → "Dış 1", second → "Dış 2", referee → "Moderatör".
"""
import json

from .jury import criteria, result
from .models import Jury

ROLE = {"team": "Ekip", "first": "Dış 1", "second": "Dış 2", "referee": "Moderatör"}


def course_row(course):
    """Flask courses satırı gibi okunan sözlük (köşeli parantezle erişilir)."""
    return {"id": course.pk, "term": course.term, "studio": course.studio, "closed": int(course.closed),
            "pass_mark": course.pass_mark, "diff_threshold": course.diff_threshold, "vize_weight": course.vize_weight,
            "final_min": course.final_min, "calc": "v2", "criteria": json.dumps(criteria(course), ensure_ascii=False),
            "coordinator_id": course.coordinator_id}


def _op(review):
    who = review.reviewer
    return {"id": review.pk, "role": ROLE[review.role], "user_id": review.reviewer_id,
            "rater": (who.get_full_name() or who.username) if who else None, "score": review.score,
            "levels": json.dumps(review.levels or []), "note": review.note,
            "locked_at": review.locked.isoformat() if review.locked else None}


def course_results(course, panels=None):
    panels = panels if panels is not None else (
        Jury.objects.filter(entry__course=course, entry__inactive=False)
        .select_related("entry__student", "entry__group", "entry__course")
        .prefetch_related("guest_entries__guest", "entry__group__guests", "reviews__reviewer", "entry__course__juryguest_set")
        .order_by("entry_id"))
    out = []
    for panel in panels:
        e = panel.entry
        it = result(panel)
        ops = {ROLE[r.role]: _op(r) for r in panel.reviews.all()}
        three = [{"score": ops[k]["score"], "levels": json.loads(ops[k]["levels"])}
                 if k in ops and ops[k]["locked_at"] else {"score": None, "levels": None}
                 for k in ("Ekip", "Dış 1", "Dış 2")]
        names = {g.pk: g.name for g in e.course.juryguest_set.all()}
        decision = ({"final": it["final"], "reason": panel.reason,
                     "moderator": (ops.get("Moderatör") or {}).get("rater") or ""} if panel.final is not None else None)
        row = {"id": e.pk, "course_id": e.course_id, "student_id": e.student_id, "number": e.student.number,
               "student_name": e.student.name, "label": f"K-{e.pk:03d}", "group_id": e.group_id,
               "group_code": e.group.code, "absent": int(e.absent), "manual_flag": int(panel.manual_flag),
               "manual_reason": panel.manual_reason}
        out.append({"e": row, "ops": ops, "decision": decision, "opinions": three, **it, "term": it["grade"],
                    "unassigned": 0 if e.absent else sum(1 for k in ("Dış 1", "Dış 2")
                                                         if k not in ops or ops[k]["user_id"] is None),
                    "panel": [{"guest_id": p["guest"] or 0, "name": "Yürütücü" if not p["guest"]
                               else names.get(p["guest"], "Konuk"), "institution": "", "levels": p["levels"],
                               "score": p["score"]} for p in panel.panel or []]})
    return out
