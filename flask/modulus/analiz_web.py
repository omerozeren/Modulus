"""v0.9 web ekranları: değerlendirme analizi ve öğrenci akademik gelişim haritası.

Yetki (sunucuda denetlenir):
  Değerlendirme analizi   yönetici ve genel koordinatör: tümü; stüdyo koordinatörü: kendi stüdyosu; yürütücü: yok.
  Gelişim haritası        yönetici ve genel koordinatör: tümü; stüdyo koordinatörü: kendi stüdyosundaki öğrenciler;
                          yürütücü: kendi grubundaki öğrenci, o öğrencinin değerlendirmesi kesinleştikten sonra;
                          bağımsız değerlendirici, hakem ve öğrenci: yok.
Ön yargıyı önlemek için: kullanıcının bir öğrenci için kilitlemediği görüşü (yürütücü ekip notu, bağımsız jüri ya da
hakem) varsa o öğrencinin gelişim haritası ona açılmaz. Analizde kullanıcının bekleyen bağımsız görüşü olan stüdyo
gösterilmez (v0.5'ten beri stüdyo raporlarında geçerli kural).
"""
from __future__ import annotations

import io

from flask import Response, abort, flash, g, redirect, render_template, request, url_for

from . import analysis as an
from . import charts
from . import db as dbm
from . import development as dev
from . import miak, pdfdoc, service
from . import xlsx


def register(app, h) -> None:
    def staff():
        if not g.user:
            abort(redirect(url_for("student_home") if g.get("student") else url_for("login", next=request.path)))

    # ------------------------------------------------------------------ analiz kapsamı
    def analysis_allowed() -> bool:
        return bool(g.user and (h.is_sys() or h.is_genel() or h.my_studios()))

    def scope():
        """(görülebilen stüdyo-dönemler, gizlenen sayısı)."""
        visible, hidden = [], 0
        for c in g.d.execute("select * from courses order by created_at, id"):
            if not h.can_view(c):
                continue
            if h.blind_pending(c):
                hidden += 1
                continue
            visible.append(c)
        return visible, hidden

    def collect(args):
        courses, hidden = scope()
        parts = {c["id"]: dbm.term_parts(c["term"]) for c in courses}
        years = sorted({p["year"] for p in parts.values() if p["year"]}, reverse=True)
        seasons = [s for s in ("Güz", "Bahar", "Yaz") if any(p["season"] == s for p in parts.values())]
        studios = sorted({c["studio"] for c in courses}, key=miak._roman)
        f = {k: args.get(k, "") for k in ("yil", "donem", "studyo", "grup", "hoca")}
        if not any(f.values()) and courses and "tum" not in args:
            open_ = [c for c in courses if not c["closed"]] or courses
            latest = max(open_, key=lambda c: parts[c["id"]]["sort"])
            f["yil"], f["donem"] = parts[latest["id"]]["year"], parts[latest["id"]]["season"]
        sel = [c for c in courses
               if (not f["yil"] or parts[c["id"]]["year"] == f["yil"])
               and (not f["donem"] or parts[c["id"]]["season"] == f["donem"])
               and (not f["studyo"] or c["studio"] == f["studyo"])]
        cache: dict[int, list[dict]] = {}

        def rows_of(c):
            if c["id"] not in cache:
                cache[c["id"]] = an.project_rows(g.d, c)
            return cache[c["id"]]

        hoca = int(f["hoca"]) if f["hoca"].isdigit() else None
        keep = lambda r: (not f["grup"] or r["group"] == f["grup"]) and (hoca is None or hoca in r["team"])
        rows = [r for c in sel for r in rows_of(c) if keep(r)]
        teacher_opts = {}
        group_opts = set()
        for c in sel:
            for gid, ts in an.group_teachers(g.d, c["id"]).items():
                for uid, name in ts:
                    teacher_opts[uid] = name
            group_opts |= {r["code"] for r in g.d.execute("select code from groups where course_id=?", (c["id"],))}
        # Dönemsel karşılaştırma: dönem filtresi uygulanmaz (aynı yürütücü/ekip ya da stüdyonun bütün dönemleri).
        trend_courses = [c for c in courses if not f["studyo"] or c["studio"] == f["studyo"]]
        trend_rows = [r for c in trend_courses for r in rows_of(c) if keep(r)] if (hoca or f["studyo"] or f["grup"]) \
            else [r for c in courses for r in rows_of(c)]
        lim, need = an.limits(g.d), an.min_n(g.d)
        return {"f": f, "years": years, "seasons": seasons, "studios": studios, "groups": sorted(group_opts),
                "teachers": sorted(teacher_opts.items(), key=lambda x: x[1]), "hidden": hidden,
                "courses": sel, "rows": rows, "summary": an.stats(rows),
                "group_rows": an.group_table(rows, lim, need, len({r["course_id"] for r in rows}) > 1),
                "teacher_rows": an.teacher_table(rows, lim, need), "crit_rows": an.criteria_table(rows),
                "trend": an.trend(trend_rows), "trend_label": (teacher_opts.get(hoca) if hoca else
                                                               f"Stüdyo {f['studyo']}" if f["studyo"] else
                                                               "Görülebilen bütün stüdyolar"),
                "lim": lim, "need": need, "incomplete": sum(1 for r in rows if not r["comparable"]),
                "missing_ext": sum(1 for r in rows if r["missing_ext"])}

    def filter_label(data) -> str:
        f = data["f"]
        parts = [f"{f['yil']} {f['donem']}".strip() or "Bütün dönemler",
                 f"Stüdyo {f['studyo']}" if f["studyo"] else "bütün stüdyolar"]
        if f["grup"]:
            parts.append(f"Grup {f['grup']}")
        if f["hoca"]:
            parts.append(dict(data["teachers"]).get(int(f["hoca"]), "") if f["hoca"].isdigit() else "")
        return " · ".join(p for p in parts if p)

    @app.route("/analiz", methods=["GET", "POST"])
    def analysis_page():
        staff()
        if not analysis_allowed():
            abort(403)
        if request.method == "POST":
            if not h.is_sys():
                abort(403)
            fm = request.form
            try:
                an.save_settings(g.d, fm.get("a"), fm.get("b"), fm.get("c"), fm.get("n"), g.user["id"])
                flash("Renk sınırları kaydedildi.")
            except ValueError as ex:
                flash(str(ex))
            return redirect(url_for("analysis_page", **request.args))
        data = collect(request.args)
        bars = charts.diverging([{"label": r["label"] + (" (ortak)" if r["joint"] else ""), "value": r["diff"],
                                  "color": r["color"], "note": f"Yetersiz veri ({r['n']} proje)"}
                                 for r in data["group_rows"]], "Grup başına ortalama fark (fiziksel − bağımsız)")
        tr = data["trend"]
        trend_chart = ref_chart = None
        if tr:
            vals = [v for t in tr for v in (t["diff"], t["abs"]) if v is not None]
            top = max([abs(v) for v in vals] + [10])
            top = (int(top / 5) + 1) * 5
            trend_chart = charts.lines([t["term"] for t in tr], [
                {"name": "Ortalama fark", "values": [t["diff"] for t in tr]},
                {"name": "Ortalama mutlak fark", "values": [t["abs"] for t in tr], "dash": True}],
                "Dönemlere göre değerlendirme farkı", -top, top, 5 if top <= 20 else 10, zero=True)
            ref_chart = charts.lines([t["term"] for t in tr], [
                {"name": "Hakeme yönlendirme (%)", "values": [t["referred_pct"] for t in tr]}],
                "Dönemlere göre hakeme yönlendirme oranı", 0, 100, 25)
        args = {k: v for k, v in data["f"].items() if v}
        return render_template("analysis.html", d=data, bars=bars, trend_chart=trend_chart, ref_chart=ref_chart,
                               args=args, label=filter_label(data), COLOR_NAMES=an.COLOR_NAMES)

    @app.get("/analiz.xlsx")
    def analysis_xlsx():
        staff()
        if not analysis_allowed():
            abort(403)
        data = collect(request.args)
        sheets = an.export_rows(data["group_rows"], data["teacher_rows"], data["crit_rows"], data["summary"],
                                data["trend"], data["lim"], data["need"])
        sheets[0][1].insert(1, ["Kapsam", filter_label(data)])
        return Response(xlsx.make_book(sheets), mimetype="application/vnd.openxmlformats-officedocument."
                                                         "spreadsheetml.sheet",
                        headers={"Content-Disposition": h.attachment("Degerlendirme_analizi.xlsx")})

    @app.get("/analiz.pdf")
    def analysis_pdf():
        staff()
        if not analysis_allowed():
            abort(403)
        data = collect(request.args)
        return Response(analysis_report(data, filter_label(data)), mimetype="application/pdf",
                        headers={"Content-Disposition": h.attachment("Degerlendirme_analizi.pdf")})

    def analysis_report(data, label) -> bytes:
        W, H = pdfdoc.A4_LANDSCAPE
        doc = pdfdoc.Doc(pdfdoc.A4_LANDSCAPE, title="Değerlendirme analizi")
        n1 = lambda v, s=False: "—" if v is None else (f"{v:+.1f}" if s else f"{v:.1f}").replace(".", ",")
        fills = {"yesil": "#DDEFE3", "sari": "#FFF1C2", "turuncu": "#FBDCC4", "kirmizi": "#F5CFCA", "yetersiz": "#ECEAE4"}

        def page():
            p = doc.page()
            p.rect(0, H - 40, W, 40, fill="#16181D")
            p.text(36, H - 26, "MODULUS · Değerlendirme tutarlılığı analizi", 12, True, "#F4F2EC")
            p.text(W - 36, H - 26, label, 9, False, "#F4F2EC", align="right")
            p.text(36, 20, "Renkler inceleme kolaylığı içindir; öğretim elemanı başarısı ya da performans sıralaması "
                           "değildir. Analiz notları değiştirmez.", 7.5, False, "#5B5F68")
            p.text(W - 36, 20, str(len(doc.pages)), 8, False, "#5B5F68", align="right")
            return p

        p = page()
        s = data["summary"]
        y = H - 70
        cards = [("Karşılaştırılabilir proje", str(s["n"])), ("Ortalama işaretli fark", n1(s["diff"], True)),
                 ("Ortalama mutlak fark", n1(s["abs"])),
                 (f"{an.LARGE_DIFF:g} puandan fazla fark", f"{s['large']} · %{n1(s['large_pct'])}"),
                 ("Bağımsız jüriler arası fark", n1(s["ext_gap"])),
                 ("Hakeme yönlendirilen", f"{s['referred']} · %{n1(s['referred_pct'])}")]
        cw = (W - 72 - 50) / 6
        for i, (lab, val) in enumerate(cards):
            x = 36 + i * (cw + 10)
            p.rect(x, y - 50, cw, 50, stroke="#D5D1C6")
            p.text(x + 8, y - 16, pdfdoc.fit(lab, cw - 16, 7.5), 7.5, False, "#5B5F68")
            p.text(x + 8, y - 40, val, 16, True)
        y -= 74
        p.text(36, y, "Grup bazlı karşılaştırma (aynı projelerde fiziksel jüri − bağımsız jüri ortalaması)", 11, True)
        rows = [[g_["label"], g_["teachers"] + (" (ortak)" if g_["joint"] else ""), g_["n"], n1(g_["physical"]),
                 n1(g_["ext"]), n1(g_["diff"], True) if g_["color"] != "yetersiz" else "Yetersiz veri",
                 n1(g_["abs"])] for g_ in data["group_rows"]]
        colors = [g_["color"] for g_ in data["group_rows"]]
        p, y = pdfdoc.table(doc, p, 36, y - 8, [("Grup", 90, "left"), ("Yürütücü", 250, "left"),
                                               ("Proje", 50, "right"), ("Fiziksel jüri", 90, "right"),
                                               ("Bağımsız jüri", 90, "right"), ("Ortalama fark", 100, "right"),
                                               ("Mutlak fark", 100, "right")], rows, size=8.5,
                            fills=lambda ri, ci: fills[colors[ri]] if ci == 5 else None, new_page=page)
        y -= 24
        if y < 160:
            p, y = page(), H - 70
        p.text(36, y, "Bireysel yürütücü analizi (yürütücünün kendi notu − bağımsız jüri ortalaması)", 11, True)
        rows = [[t["label"], "Ortak değerlendirme" if t["joint"] else "Bireysel", n1(t["own"]), n1(t["ext"]),
                 n1(t["own_diff"], True) if t["color"] != "yetersiz" else "Yetersiz veri", t["n"]]
                for t in data["teacher_rows"]]
        colors2 = [t["color"] for t in data["teacher_rows"]]
        p, y = pdfdoc.table(doc, p, 36, y - 8, [("Yürütücü / ekip", 250, "left"), ("Tür", 130, "left"),
                                               ("Kendi değerlendirmesi", 110, "right"),
                                               ("Bağımsız jüri", 100, "right"), ("Fark", 90, "right"),
                                               ("Proje", 60, "right")], rows, size=8.5,
                            fills=lambda ri, ci: fills[colors2[ri]] if ci == 4 else None, new_page=page)
        for c in data["crit_rows"]:
            p = page()
            p.text(36, H - 70, f"Ölçüt bazında karşılaştırma · {c['term']} · Stüdyo {c['studio']} ({c['n']} proje, 0–4)",
                   11, True)
            rows = [[x["label"], n1(x["physical"]), n1(x["ext"]), n1(x["diff"], True)] for x in c["criteria"]]
            pdfdoc.table(doc, p, 36, H - 80, [("Ölçüt", 260, "left"), ("Fiziksel jüri", 120, "right"),
                                             ("Bağımsız jüri", 120, "right"), ("Fark", 100, "right")], rows, size=9)
        if data["trend"]:
            p = page()
            p.text(36, H - 70, f"Dönemsel karşılaştırma · {data['trend_label']}", 11, True)
            rows = [[t["term"], n1(t["diff"], True), n1(t["abs"]), "—" if t["referred_pct"] is None else
                     f"%{n1(t['referred_pct'])}", t["n"]] for t in data["trend"]]
            pdfdoc.table(doc, p, 36, H - 80, [("Dönem", 200, "left"), ("Ortalama fark", 120, "right"),
                                             ("Mutlak fark", 120, "right"), ("Hakeme yönlendirme", 130, "right"),
                                             ("Karşılaştırılan proje", 140, "right")], rows, size=9)
        return doc.bytes()

    # ------------------------------------------------------------------ gelişim haritası
    def pending_for_student(sid: int) -> int:
        """Kullanıcının bu öğrenci için kilitlemediği görüş/karar sayısı (yürütücü ekip, bağımsız jüri, hakem)."""
        uid = g.user["id"]
        return g.d.execute(
            "select count(*) from reviews r join active_enrollments e on e.id=r.enrollment_id "
            "where e.student_id=? and e.absent=0 and r.locked_at is null and ("
            " (r.role in ('Dış 1','Dış 2') and r.user_id=?)"
            " or (r.role='Ekip' and exists(select 1 from group_teachers gt where gt.group_id=e.group_id and gt.user_id=?))"
            ")", (sid, uid, uid)).fetchone()[0] + g.d.execute(
            "select count(*) from reviews r join active_enrollments e on e.id=r.enrollment_id "
            "where e.student_id=? and r.role='Moderatör' and r.user_id=? "
            "and not exists(select 1 from decisions x where x.enrollment_id=e.id)", (sid, uid)).fetchone()[0]

    def dev_access(st) -> tuple[bool, bool, str]:
        """(görebilir mi, ayrıntılı görüşler gösterilsin mi, açıklama)."""
        if not g.user or not st:
            return False, False, ""
        if h.is_sys():
            return True, True, ""
        if pending_for_student(st["id"]):
            return False, False, ("Bu öğrenci için kilitlemediğiniz bir değerlendirmeniz var. Ön yargı oluşmaması için "
                                  "gelişim haritası değerlendirmeniz kesinleşince açılır.")
        if h.is_genel():
            return True, True, ""
        courses = g.d.execute("select c.* from active_enrollments e join courses c on c.id=e.course_id where e.student_id=?",
                              (st["id"],)).fetchall()
        if h.my_studios() and any(c["studio"] in h.my_studios() for c in courses):
            return True, True, ""
        if g.mode == "yurutucu":
            mine = g.d.execute("select e.*, c.id as cid from active_enrollments e join courses c on c.id=e.course_id "
                               "join group_teachers gt on gt.group_id=e.group_id where e.student_id=? and gt.user_id=?",
                               (st["id"], g.user["id"])).fetchall()
            if not mine:
                return False, False, ""
            for e in mine:
                course = g.d.execute("select * from courses where id=?", (e["cid"],)).fetchone()
                item = next(x for x in service.course_results(g.d, course) if x["e"]["id"] == e["id"])
                if not e["absent"] and item["final"] is None:
                    return False, False, ("Gelişim haritası, öğrencinin bu dönemki değerlendirmesi kesinleştikten "
                                          "sonra açılır.")
            return True, False, ""
        return False, False, ""

    def dev_visible():
        """Notları ve dosyaları görülebilen stüdyolar: koordinatör yalnız kendi stüdyosununkileri (None: hepsi)."""
        if h.is_sys() or h.is_genel() or g.mode == "yurutucu":
            return None
        return set(h.my_studios())

    @app.template_global()
    def dev_link(number):
        """Yürütücünün sonuç ekranı için: gelişim haritası açılabiliyorsa bağlantı."""
        st = g.d.execute("select * from students where number=?", (number,)).fetchone()
        ok, _, _ = dev_access(st)
        return url_for("development_page", number=number) if ok else None

    def dev_data(number, args):
        staff()
        st = g.d.execute("select * from students where number=?", (number,)).fetchone()
        if not st:
            abort(404)
        ok, detail, msg = dev_access(st)
        if not ok:
            if msg:
                return None, msg
            abort(403)
        data = dev.build(g.d, number, detail, dev_visible())
        return data, ""

    def dev_context(data, args):
        code = args.get("y") or (data["codes"][0] if data["codes"] else "")
        chart = None
        if code in data["codes"]:
            xs, vs = dev.series(data, code)
            if xs:
                chart = charts.lines(xs, [{"name": miak.label(code), "values": vs}],
                                     f"{miak.label(code)} gelişimi", 0, 4, 1,
                                     fmt=lambda v: f"{v:g}".replace(".", ","))
        return {"dv": data, "dv_code": code, "dv_chart": chart, "BANDS": dev.BANDS, "dev_fmt": dev.fmt,
                "threshold": miak.THRESHOLD}

    @app.template_global()
    def development_section(number, args=None):
        """Öğrenci geçmişi ekranına eklenen Akademik Gelişim bölümü için veri (yetki yoksa açıklama)."""
        st = g.d.execute("select * from students where number=?", (number,)).fetchone()
        ok, detail, msg = dev_access(st)
        if not ok:
            return {"blocked": msg or "Bu öğrencinin gelişim haritasını görme yetkiniz yok."}
        return dev_context(dev.build(g.d, number, detail, dev_visible()), args or request.args)

    @app.get("/ogrenci/<number>/gelisim")
    def development_page(number):
        data, msg = dev_data(number, request.args)
        if data is None:
            return render_template("message.html", title="Gelişim haritası kapalı", text=msg), 403
        return render_template("gelisim.html", **dev_context(data, request.args))

    @app.get("/ogrenci/<number>/gelisim.pdf")
    def development_pdf(number):
        data, msg = dev_data(number, request.args)
        if data is None:
            return render_template("message.html", title="Gelişim haritası kapalı", text=msg), 403
        viewer = f"{g.user['name']} · {service.mode_label(g.mode)}"
        dbm.log(g.d, g.user["id"], "gelişim raporu indirildi", number)
        return Response(dev.pdf_report(data, viewer), mimetype="application/pdf",
                        headers={"Content-Disposition": h.attachment(f"Akademik_gelisim_{number}.pdf")})

    app.jinja_env.globals.update(dev_access_for=dev_access, miak_label=miak.label)
