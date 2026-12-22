"""MiAK 2026. Şube ve sınav bazlı dosya denetimi, seçim ve ders dosyası.

v0.8: Öğrencinin MODULUS'a yüklediği PDF'ler seçilen örneklere kendiliğinden bağlanır. Dosyanın ikinci bir
fiziksel kopyası oluşturulmaz; MiAK ekranı ve arşivi teslim kaydındaki dosyaya başvurur. Süreç dosyası ayrıca
seçilmez: finalde seçilen öğrencilerin süreç dosyaları getirilir. Elle yüklenmiş eski MiAK dosyaları korunur ve
aynı düzeyde birlikte gösterilir.
"""
import json
import zipfile
from collections import defaultdict
from pathlib import Path

from . import db, files, miak, service
from . import storage as stg
from . import submissions as subm

EXAMS = {"vize1": "1. Vize", "vize2": "2. Vize", "final": "Final"}
# Dosya yüklenebilen ve arşive giren bütün teslimler (süreç dosyası final seçimini izler, ayrıca seçilmez).
FILE_EXAMS = {**EXAMS, "surec": "Süreç dosyası"}
ARCHIVE_DIRS = {"vize1": "1. Vize", "vize2": "2. Vize", "final": "Final", "surec": "Süreç dosyaları"}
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
        if e["absent"]:
            continue
        if exam == "final":
            yield {"e": e, "item": it, "score": it["final"]}
            continue
        # Vize: ortalama ve kapanışla aynı geçerli sınav kaydı. Katılmayan, mazeretli ve çelişkili kayıt aday olmaz.
        ex = it["exams"][0 if exam == "vize1" else 1]
        if ex["code"] in ("katilmadi", "mazeretli", "celiskili"):
            continue
        yield {"e": e, "item": it, "score": ex["value"]}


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


def submission_record(store, c, s, e):
    """Öğrenci teslimini MiAK dosya listesindeki bir kayıt gibi gösterir (kopya değil, başvuru)."""
    return {"id": None, "source": "teslim", "eid": s["enrollment_id"], "kind": s["kind"], "exam": s["kind"],
            "filename": subm.download_name(c["term"], c["studio"], e["group_code"], e["number"], s["kind"]),
            "title": "Öğrenci teslimi", "size": s["size"], "uploaded_at": s["uploaded_at"],
            "uploader": e["student_name"] or e["number"], "group_code": e["group_code"], "group_id": e["group_id"],
            "evidence_code": "", "available": store.exists(s["stored"], s["size"]),
            "path": store.open_path(s["stored"]), "unit": "", "number": e["number"], "student_name": e["student_name"]}


WAITING = {"Geçen yok", "Not bekleniyor"}


def required_slots(section):
    """İsteğe bağlı ortayı çıkar, aynı zorunlu örneği sınav başına bir kez say."""
    if not section["active"]:
        return
    seen = set()
    for slot in section["slots"]:
        if slot["key"] == "middle":
            continue
        if slot["pick"] and not slot["stale"]:
            eid = slot["pick"]["e"]["id"]
            if eid in seen:
                continue
            seen.add(eid)
        yield slot


def inspect(d, root, c, results=None, store=None):
    cid = c["id"]
    store = store or stg.LocalStorage(Path(root) / "teslimler")
    teslim = {(r["kind"], r["enrollment_id"]): r for r in d.execute("select * from submissions where course_id=?",
                                                                    (cid,))}
    results = service.course_results(d, c) if results is None else results
    choices = {(r["group_id"], r["exam"], r["slot"]): r for r in d.execute(
        "select m.* from miak_choices m join groups g on g.id=m.group_id where g.course_id=?", (cid,))}
    file_rows = []
    rows = d.execute("select f.*,u.name uploader,gr.code group_code,s.number,s.name student_name,e.label "
                     "from files f left join users u on u.id=f.uploaded_by left join groups gr on gr.id=f.group_id "
                     "left join active_enrollments e on e.id=f.enrollment_id left join students s on s.id=e.student_id "
                     "where f.course_id=? order by f.id desc", (cid,))
    for record in rows:
        f = dict(record)
        try:
            path = files.path_of(root, f["stored"])
            f["available"] = path.is_file() and path.stat().st_size == f["size"]
        except (ValueError, OSError):
            f["available"] = False
        file_rows.append(f)

    def teslim_record(key, e):
        return submission_record(store, c, teslim[key], e) if key in teslim else None

    return build(c, results, service.units(d, cid), choices, file_rows, teslim_record)


def build(c, results, units, choices, file_rows, teslim_record):
    """inspect çekirdeği, veritabanından bağımsız (Django da aynı kuralları buradan kullanır).
    file_rows: `available` alanı dolu dosya kayıtları, yeniden eskiye. teslim_record((sınav, kayıt), e): öğrenci
    teslimi kaydı ya da None. choices: {(grup, sınav, düzey): {"enrollment_id", "reason"}}."""
    by_group, resources, samples = defaultdict(list), defaultdict(list), defaultdict(list)
    for it in results:
        by_group[it["e"]["group_id"]].append(it)
    for f in file_rows:
        if f["category"] == "miak":
            samples[f["exam"], f["enrollment_id"]].append(f)
        else:
            resources[f["unit"], f["category"]].append(f)

    sections, missing, selected = defaultdict(list), [], set()

    def pick_files(exam, pick):
        key = (exam, pick["e"]["id"])
        fl = list(samples.get(key, []))
        rec = teslim_record(key, pick["e"])
        if rec:
            fl.insert(0, rec)
        return fl

    def problem_of(fl):
        if any(f.get("source") == "teslim" and not f["available"] for f in fl):
            return "Dosya eksik"  # öğrenci teslim etmiş ama fiziksel dosya depoda yok
        if not any(f["available"] for f in fl):
            return "Dosya bekleniyor"
        return "Dosya eksik" if any(not f["available"] for f in fl) else ""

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
                        fl = pick_files(exam, pick)
                        selected.add((exam, pick["e"]["id"]))
                    problem = ""
                    if stale:
                        problem = "Seçimi kontrol edin"
                    elif not pick:
                        problem = "Geçen yok" if auto else "Not bekleniyor"
                    elif pick["score"] is None:
                        problem = "Not bekleniyor"
                    else:
                        problem = problem_of(fl)
                    slots.append(dict(key=slot, label=label, pick=pick, files=fl, problem=problem,
                                      reason=reason, stale=stale))
                sections[unit].append(dict(group=group, exam=exam, title=title, students=students, slots=slots,
                                           active=active, graded=sum(x["score"] is not None for x in students)))
            # Süreç dosyası: finalde seçilen öğrencilerin dosyaları (ayrı seçim yok).
            fin = sections[unit][-1]
            slots = []
            for fs in fin["slots"]:
                pick = None if fs["stale"] else fs["pick"]
                fl = []
                if pick:
                    fl = pick_files("surec", pick)
                    selected.add(("surec", pick["e"]["id"]))
                    problem = problem_of(fl)
                else:
                    problem = "Final seçimini kontrol edin" if fs["stale"] else (fs["problem"] or "Not bekleniyor")
                slots.append(dict(key=fs["key"], label=fs["label"], pick=pick, files=fl, problem=problem,
                                  reason="", stale=False))
            sections[unit].append(dict(group=group, exam="surec", title=FILE_EXAMS["surec"], students=[],
                                       slots=slots, active=fin["active"], graded=fin["graded"], follows="final"))
    extra = defaultdict(list)
    for key, fl in samples.items():
        if key not in selected:
            for f in fl:
                extra[f["unit"]].append(f)
    if not units:
        missing.append("Şube kaydı yok")
    waiting = []
    for unit_sections in sections.values():
        for sec in unit_sections:
            for sl in required_slots(sec):
                if sl["problem"]:
                    target = waiting if sl["problem"] in WAITING else missing
                    target.append(f"{sec['group']['code']} · {sec['title']} · {sl['label']} · {sl['problem']}")
    return dict(sections=sections, missing=missing, waiting=waiting, us=units, by=resources, extra=extra)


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
        "count(distinct j.id) guests from groups gr left join active_enrollments e on gr.id=e.group_id "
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
    """MiAK arşivi (v0.8 klasör yapısı):

        Grup A/1. Vize/İyi · Orta · Sınırda geçer
        Grup A/2. Vize/…   Grup A/Final/…   Grup A/Süreç dosyaları/…

    Öğrenci teslimi diskteki tek kopyadan arşive yazılır. Aynı öğrenci bir sınavda birden fazla düzeye denk
    gelirse dosya ilk düzeyin klasörüne bir kez konur; diğer düzeylerde AYNI_OGRENCI.txt açıklaması bulunur.
    Örneği ya da dosyası eksik düzeyde EKSIK.txt nedenini yazar."""
    def add(f, directory):
        name = directory + "/" + files.clean_name(f["filename"])
        while name in z.NameToInfo:
            name = f"{directory}/{f['id'] or f.get('kind', '')}_{name.rsplit('/', 1)[-1]}"
        try:
            if f["available"]:
                path = f.get("path") or files.path_of(root, f["stored"])
                pdf = name.lower().endswith(".pdf")
                z.write(path, name, compress_type=zipfile.ZIP_STORED if pdf else zipfile.ZIP_DEFLATED)
                return name
        except (OSError, ValueError):
            pass
        gaps.append("Dosya bulunamadı · " + name)
        return "Eksik"

    def mkdir(path):
        if path + "/" not in z.NameToInfo:
            z.writestr(zipfile.ZipInfo(path + "/"), "")

    def note(path, text):
        if path not in z.NameToInfo:
            z.writestr(path, text + "\n")

    def level_dir(sec, slot):
        return f"Grup {files.clean_name(sec['group']['code'])}/{ARCHIVE_DIRS[sec['exam']]}/{slot['label']}"

    for sections in data["sections"].values():
        for sec in sections:
            for slot in sec["slots"]:
                mkdir(level_dir(sec, slot))
                if not slot["pick"] or slot["stale"]:
                    note(level_dir(sec, slot) + "/EKSIK.txt", f"{sec['title']} · {slot['label']}: "
                         f"{slot['problem'] or 'örnek yok'}" + (" (isteğe bağlı düzey)" if slot["key"] == "middle" else ""))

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
        directory = level_dir(sec, first)
        for other in slots[1:]:
            note(level_dir(sec, other) + "/AYNI_OGRENCI.txt",
                 f"{sec['title']} · {other['label']} örneği {first['label']} klasöründeki çalışmayla aynıdır "
                 f"({e['number']}). Dosya yinelenmedi.")
        if not any(f["available"] for f in fl):
            note(directory + "/EKSIK.txt", f"{sec['title']} · {labels}: {e['number']} · {first['problem'] or 'Dosya bekleniyor'}")
        score = "" if exam == "surec" else first["pick"]["score"]
        for f in fl or [None]:
            path = add(f, directory) if f else "Dosya bekleniyor"
            index.append(miak.csv_row(group, sec["title"], labels, e["number"], e["student_name"],
                                       score, reasons, f["evidence_code"] if f else "",
                                       f["title"] if f else "", path))
    for unit, rows in data["extra"].items():
        for f in rows:
            add(f, f"Seçki dışı dosyalar/{files.clean_name(unit)}/{FILE_EXAMS.get(f['exam'], f['exam'])}")
    for (unit, cat), rows in data["by"].items():
        for f in rows:
            add(f, f"Belgeler/{files.clean_name(unit)}/{cat}")
    z.writestr("MiAK_ornek_projeler.csv", "\ufeff" + "\n".join(final))
    z.writestr("MiAK_sinav_kanitlari.csv", "\ufeff" + "\n".join(index))


def dossier_text(d, c, crit, data, fields, gaps, summary, stats=None):
    rows = [f"{c['term']} · Stüdyo {c['studio']} · {crit['topic']}", "", "DERS BİLGİLERİ"]
    for k, label in FIELDS.items():
        rows.extend((label.replace("i", "İ").upper(), fields.get(k) or "Bilgi girilmedi", ""))
    rows.append("ŞUBE VE KATILIM")
    rows.extend(census_line(r) for r in (statistics(d, c["id"]) if stats is None else stats))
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
