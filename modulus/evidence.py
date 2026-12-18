"""MiAK 2026. Şube ve sınav bazlı dosya denetimi, seçim ve ders dosyası."""
import json
from collections import defaultdict

from . import db, files, miak, service

EXAMS = {"vize1": "1. Vize", "vize2": "2. Vize", "final": "Final"}
SLOTS = {"high": "İyi", "middle": "Orta", "pass": "Sınırda geçer"}
FIELDS = {"description": "Ders tanımı ve amaç", "outputs": "Öğrenme çıktıları",
          "hours": "Haftalık, dönemlik ve ders dışı çalışma saatleri", "requires": "Ön koşullar ve devam dersleri",
          "plan": "Haftalık plan", "tasks": "Etkinlikler, ödevler ve sınavlar", "sources": "Kaynakça",
          "teachers": "Son iki yıldaki yürütücüler", "feedback": "Öğrenci ve konuk jüri geri bildirimi"}


def dossier(d, course, crit):
    row = d.execute("select fields from miak_dossier where course_id=?", (course["id"],)).fetchone()
    return {"description": crit.get("aim", ""), "outputs": "\n".join(crit.get("outcomes", [])),
            **(json.loads(row[0]) if row else {})}


def candidates(items, exam):
    for it in items:
        e = it["e"]
        if e["absent"] or (exam != "final" and e[exam + "_absent"]):
            continue
        yield {"e": e, "item": it, "score": it["final"] if exam == "final" else e[exam]}


def suggest(rows, threshold):
    graded = sorted((r for r in rows if r["score"] is not None),
                    key=lambda r: (r["score"], r["e"]["id"]))
    if not graded:
        return {}
    passing = [r for r in graded if r["score"] >= threshold]
    pool = passing or graded
    picks = {"high": graded[-1], "middle": pool[(len(pool)-1)//2]}
    if passing:
        picks["pass"] = passing[0]
    return picks


def inspect(d, root, c, results=None):
    cid = c["id"]
    by_group, resources, samples = defaultdict(list), defaultdict(list), defaultdict(list)
    for it in service.course_results(d, c) if results is None else results:
        by_group[it["e"]["group_id"]].append(it)
    choices = {(r["group_id"], r["exam"], r["slot"]): r for r in d.execute(
        "select m.* from miak_choices m join groups g on g.id=m.group_id where g.course_id=?", (cid,))}
    rows = d.execute("select f.*,u.name uploader,gr.code group_code,s.number,s.name student_name,e.label "
                     "from files f left join users u on u.id=f.uploaded_by left join groups gr on gr.id=f.group_id "
                     "left join enrollments e on e.id=f.enrollment_id left join students s on s.id=e.student_id "
                     "where f.course_id=? order by f.id desc", (cid,))
    for record in rows:
        f = dict(record)
        try:
            path = files.path_of(root, f["stored"])
            f["available"] = path.is_file() and path.stat().st_size == f["size"]
        except (ValueError, OSError):
            f["available"] = False
        if f["category"] == "miak":
            samples[f["exam"], f["enrollment_id"]].append(f)
        else:
            resources[f["unit"], f["category"]].append(f)

    sections, missing, selected = defaultdict(list), [], set()
    units = service.units(d, cid)
    for unit, groups in units.items():
        for cat in ("kaynak", "surec"):
            if not any(f["available"] for f in resources[unit, cat]):
                missing.append(f"{unit} · {files.CATEGORIES[cat]}")
        for group in groups:
            gid = group["id"]
            for exam, title in EXAMS.items():
                students = list(candidates(by_group[gid], exam))
                auto = suggest(students, c["pass_mark"])
                active = exam == "final" or c["vize_weight"] > 0 or bool(auto)
                slots = []
                for slot, label in SLOTS.items():
                    pick, reason, stale = auto.get(slot), "", False
                    manual = choices.get((gid, exam, slot))
                    if manual:
                        reason = manual["reason"]
                        pick = next((x for x in students if x["e"]["id"] == manual["enrollment_id"]), None)
                        stale = not pick or (slot == "pass" and pick["score"] is not None
                                             and pick["score"] < c["pass_mark"])
                        active = True
                    fl = []
                    if pick:
                        key = (exam, pick["e"]["id"])
                        fl = samples.get(key, [])
                        selected.add(key)
                    problem = ""
                    if stale:
                        problem = "Seçimi kontrol edin"
                    elif not pick:
                        problem = "Geçen yok" if auto else "Not bekleniyor"
                    elif pick["score"] is None:
                        problem = "Not bekleniyor"
                    elif not any(f["available"] for f in fl):
                        problem = "Dosya bekleniyor"
                    elif any(not f["available"] for f in fl):
                        problem = "Dosya eksik"
                    if active and problem and slot != "middle":
                        missing.append(f"{group['code']} · {title} · {label} · {problem}")
                    slots.append(dict(key=slot, label=label, pick=pick, files=fl, problem=problem,
                                      reason=reason, stale=stale))
                sections[unit].append(dict(group=group, exam=exam, title=title, students=students, slots=slots,
                                           active=active, graded=sum(x["score"] is not None for x in students)))
    extra = defaultdict(list)
    for key, fl in samples.items():
        if key not in selected:
            for f in fl:
                extra[f["unit"]].append(f)
    if not units:
        missing.append("Şube kaydı yok")
    return dict(sections=sections, missing=missing, us=units, by=resources, extra=extra)


def checklist(d, c, crit, evidence, fields):
    gaps = list(evidence["missing"])
    state = miak.current(d, c["id"])
    if not state or state["action"] != "approve":
        gaps.insert(0, "MiAK eşlemesi onay bekliyor")
    gaps.extend(name for key, name in FIELDS.items() if key != "feedback" and not fields.get(key))
    return gaps


def statistics(d, cid):
    return d.execute(
        "select gr.code, count(distinct e.id) students, count(distinct gt.user_id) teachers, "
        "count(distinct j.id) guests from groups gr left join enrollments e on gr.id=e.group_id "
        "left join group_teachers gt on gr.id=gt.group_id left join jury_guests j on gr.id=j.group_id and j.active=1 "
        "where gr.course_id=? group by gr.id order by gr.id", (cid,)).fetchall()


def census_line(r):
    ratio = f"{r['students']/r['teachers']:.1f}" if r["teachers"] else "–"
    return (f"Grup {r['code']} · {r['students']} kayıt · {r['teachers']} yürütücü · "
            f"yürütücü başına {ratio} öğrenci · {r['guests']} konuk jüri")


def sample_records(data):
    """Bir sınavda aynı öğrenci birkaç düzeydeyse dosyaları tek klasöre yaz."""
    for sections in data["sections"].values():
        for sec in sections:
            picks = {}
            for slot in sec["slots"]:
                if slot["pick"] and not slot["stale"]:
                    picks.setdefault(slot["pick"]["e"]["id"], []).append(slot)
            for slots in picks.values():
                yield sec, slots


def append_archive(z, root, data, crit, gaps):
    def add(f, directory):
        name = directory + "/" + files.clean_name(f["filename"])
        while name in z.NameToInfo:
            name = f"{directory}/{f['id']}_{name.rsplit('/', 1)[-1]}"
        try:
            if f["available"]:
                z.write(files.path_of(root, f["stored"]), name)
                return name
        except (OSError, ValueError):
            pass
        gaps.append("Dosya bulunamadı · " + name)
        return "Eksik"

    final = [miak.csv_row("Şube", "Düzey", "Numara", "Ad Soyad", "Vize", "Final", "Dönem notu",
                          *crit["labels"], "Dosya sayısı")]
    index = [miak.csv_row("Şube", "Sınav", "Düzey", "Numara", "Ad Soyad", "Not", "Seçim gerekçesi",
                          "Yeterlilik", "Pafta / açıklama", "Dosya")]
    for sec, slots in sample_records(data):
        first = slots[0]
        it = first["pick"]["item"]
        e, fl = it["e"], first["files"]
        labels = " / ".join(s["label"] for s in slots)
        reasons = " · ".join(s["label"] + " " + s["reason"] for s in slots if s["reason"])
        group, exam = sec["group"]["code"], sec["exam"]
        if exam == "final":
            final.append(miak.csv_row(group, labels, e["number"], e["student_name"], it["vize"], it["final"],
                                      it["term"], *(round(v, 1) for v in miak.per_criterion_levels(it) or []), len(fl)))
        # Önceki final klasör adlarını koru.
        prefix = "" if exam == "final" else exam + "/"
        level = labels.replace(" / ", "-").replace("İyi", "Yüksek").replace(" ", "_")
        order = list(SLOTS).index(first["key"]) + 1
        directory = f"{prefix}Birim_{files.clean_name(group)}/{order}_{level}_{files.clean_name(e['number'])}"
        for f in fl or [None]:
            path = add(f, directory) if f else "Dosya bekleniyor"
            index.append(miak.csv_row(group, sec["title"], labels, e["number"], e["student_name"],
                                       first["pick"]["score"], reasons, f["evidence_code"] if f else "",
                                       f["title"] if f else "", path))
    for (unit, cat), rows in data["by"].items():
        for f in rows:
            add(f, f"Belgeler/{files.clean_name(unit)}/{cat}")
    z.writestr("MiAK_ornek_projeler.csv", "\ufeff" + "\n".join(final))
    z.writestr("MiAK_sinav_kanitlari.csv", "\ufeff" + "\n".join(index))


def dossier_text(d, c, crit, data, fields, gaps, summary):
    rows = [f"{c['term']} · Stüdyo {c['studio']} · {crit['topic']}", "", "DERS BİLGİLERİ"]
    for k, label in FIELDS.items():
        rows.extend((label.replace("i", "İ").upper(), fields.get(k) or "Bilgi girilmedi", ""))
    rows.append("ŞUBE VE KATILIM")
    rows.extend(census_line(r) for r in statistics(d, c["id"]))
    rows.extend(("", "\n".join(summary.splitlines()[2:]), "", "SINAV ÖRNEKLERİ"))
    for sec, slots in sample_records(data):
        s = slots[0]
        pick = s["pick"]
        score = "–" if pick["score"] is None else f"{pick['score']:g}"
        rows.append(f"Grup {sec['group']['code']} · {sec['title']} · {' / '.join(x['label'] for x in slots)}"
                    f" · {pick['e']['number']} · {score}")
        for f in s["files"]:
            rows.append(f"   {f['evidence_code']} {f['filename']} · {f['title']}")
    rows.extend(("", "KAYNAKLAR VE SÜREÇ"))
    for (unit, cat), items in data["by"].items():
        rows.extend(f"{unit} · {files.CATEGORIES[cat]} · {f['filename']} · {f['title']}" for f in items)
    rows.extend(("", "KONTROL LİSTESİ", *(gaps or ["Dosyaların içeriğini ayrıca kontrol edin."])))
    return "\n".join(rows)


COLUMNS = ["Dönem", "Ders kodu", "Ders adı", "Tür", "Yeterlilikler", "Katkı / kanıt"]


def import_courses(d, rows):
    if not rows or [x.strip() for x in rows[0]] != COLUMNS:
        raise ValueError("Önce örnek şablonu indirin. Başlıklar aynı sırada olmalı.")
    batch = {}
    for n, row in enumerate(rows[1:], 2):
        if not any(v.strip() for v in row):
            continue
        if len(row) != 6:
            raise ValueError(f"Satır {n} için altı sütun gerekir.")
        term, code, title, kind, codes, note = (v.strip() for v in row)
        if not term or not code or not title or kind not in ("Zorunlu", "Seçmeli") or max(map(len, row)) > 500:
            raise ValueError(f"Satır {n} için dönem, kod, ders adı ve türü kontrol edin.")
        if (term, code) in batch:
            raise ValueError(f"Satır {n} tekrarlı ders kodu içeriyor.")
        outcomes = miak.validate_mapping([codes], 1)[0]
        if not 1 <= len(outcomes) <= miak.MAX_PER_COURSE or not note:
            raise ValueError(f"Satır {n} için 1–5 kod ve katkı açıklaması gerekli.")
        batch[term, code] = (term, code, title, kind, ", ".join(outcomes), note)
    if not batch:
        raise ValueError("Ders bulunamadı.")
    d.executemany("insert or replace into miak_curriculum values(?,?,?,?,?,?)", batch.values())
    return len(batch)


def curriculum(d, term):
    return d.execute("select * from miak_curriculum where ?='' or term=? order by term,kind,code",
                     (term, term)).fetchall()
