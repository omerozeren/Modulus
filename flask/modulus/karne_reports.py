"""Karne komisyonu raporları ile duyuru listelerini ayrı üretir."""
from . import balance, karne, karne_pool as pool, pdfdoc, xlsx


def template(kind):
    examples = {
        "pool": [["00231001", "Öğrenci Bir", "STD III", "AA", "Geçti", "Aktif öğrenci", 93],
                 ["00231002", "Öğrenci İki", "STD III", "FF", "Kaldı", "Stüdyo tekrarı", 42],
                 ["00231003", "Öğrenci Üç", "", "", "", "Yeni kayıt", ""]],
        "history": [["00231001", "2024 Güz", "STD I", "Hoca 1", "BB", "Geçti", 81, "Hoca 2", ""],
                    ["00231001", "2025 Bahar", "STD II", "Hoca 3", "BA", "Geçti", 86],
                    ["00231001", "2025 Güz", "STD III", "Hoca 4", "AA", "Geçti", 93],
                    ["00231002", "2025 Güz", "STD III", "Hoca 5", "FF", "Kaldı", 42]],
        "obs": [["00231001", "2025 Güz", "STD III", "AA", "Geçti", 93],
                ["00231002", "2025 Güz", "STD III", "FF", "Kaldı", 42]]}
    return xlsx.make_book([("Aktarım", [pool.HEADERS[kind]] + examples[kind])],text_cols={0},formatted=True)


def tables(p, names, scope=""):
    public, assignments, stats, letters, repeat, collisions, pending = [], [], [], [], [], [], []
    grades = sorted({r["grade"] or "Yok" for r in p["rows"] if r["studio"] and (not scope or r["studio"]==scope) and not r.get("off")})
    appendix = []
    summary = karne.summary(p)
    for s in p.get("studios", balance.STUDIOS):
        if scope and s != scope:
            continue
        base = len(public)
        for g in summary[s]["groups"]:
            staff = ", ".join(names[u] for u in g["teachers"])
            key = [s, g["code"]]
            assignments.extend([*key, names[uid], g["target"], g["max"]] for uid in g["teachers"])
            stats.append([*key, g["n"], g["target"], g["max"], g["avg"], g["repeats"], g["overlaps"]])
            letters.append([*key, *[g["letters"][x] for x in grades],g["repeats"]])
            for r in karne.active(p,s):
                if r["group"] == g["code"]:
                    row = [*key,r["number"],r["name"],staff]
                    public.append(row)
                    if r["repeat"]:
                        repeat.append(row + [r["fails"]])
                    why = karne.explain(p,r,names)
                    if why:
                        collisions.append(row + [why])
        if len(public) != base:
            appendix.append(("STD " + s, public[base:]))
    for r in p["rows"]:
        if r.get("off") or (scope and r["studio"] != scope):
            continue
        reasons = []
        if r["studio"] and not r["group"]:
            reasons.append("Atanamadı")
        if not r["studio"] and r["reason"] == "İnceleme bekliyor":
            reasons.append("Sonuç bekliyor")
        if r["missing"]:
            reasons.append("Geçmiş eksik")
        if reasons:
            pending.append([r["number"], r["name"], r["studio"], " · ".join(reasons)])
    header = ["Stüdyo","Grup","Öğrenci numarası","Ad soyad","Yürütücüler"]
    return [("Dönem listesi", [header]+public),
            ("Görevlendirme", [["Stüdyo","Grup","Yürütücü","Grup hedefi","Kapasite"]]+assignments),
            ("Denge", [["Stüdyo","Grup","Öğrenci","Hedef","Üst sınır","Önceki ort.","Tekrar","Hoca tekrarı"]]+stats),
            ("Harf dağılımı", [["Stüdyo","Grup",*grades,"Tekrar"]]+letters),
            ("Tekrar alanlar",[header+["Başarısız deneme"]]+repeat),
            ("Yürütücü tekrarları",[header+["Gerekçe"]]+collisions),
            ("İnceleme",[["Öğrenci numarası","Ad soyad","Stüdyo","Uyarı"]]+pending),
            *[(title,[header]+rows) for title, rows in appendix]]


def export(p, names, kind, scope="", code=""):
    tabs = tables(p,names,scope)
    title = p["term"] + (" · Kesin" if p["final"] or scope in p["locked"] else " · Taslak")
    if kind == "excel":
        return xlsx.make_book(tabs,formatted=True)
    if kind in ("class", "lists"):
        rows = tabs[0][1]
        if code:
            rows = [rows[0]] + [r for r in rows[1:] if r[1] == code]
        if kind == "class":
            return xlsx.make_book([("Duyuru",rows)],formatted=True)
        sets = []
        for s in p.get("studios", balance.STUDIOS):
            for gr in p["groups"][s]:
                chosen = [r[2:4] for r in rows[1:] if r[:2] == [s,gr["code"]]]
                if chosen:
                    sets.append((f"STD {s} · Grup {gr['code']}", [rows[0][2:4]] + chosen, [165,355],
                                 ", ".join(names[u] for u in gr["teachers"])))
    elif kind == "staff":
        sets = [(tabs[1][0], tabs[1][1], [55,60,245,80,80], "")]
    elif kind in ("plan", "balance"):
        data = tabs[2][1]
        sets = [("Stüdyo ve grup planı", [x[:5] for x in data], [105,100,110,105,100], "")] if kind == "plan" else [
            ("Dağılım denge raporu", data, [52,44,65,54,65,81,64,95], "Yalnız yetkili personel")]
        if kind == "balance":
            data = tabs[3][1]
            for start in range(2,len(data[0]),8):
                part = [x[:2]+x[start:start+8] for x in data]
                sets.append(("Harf notu dağılımı",part,[60,60]+[400/(len(part[0])-2)]*(len(part[0])-2),""))
    else:
        raise ValueError("Çıktı türü bulunamadı.")
    doc = pdfdoc.Doc(title=title)
    for heading, data, widths, sub in sets or [("Öğrenci listesi", [["Kayıt yok"]],[520],"")]:
        def page():
            pg = doc.page()
            pg.rect(0,pg.h-84,pg.w,84,fill="#163E40")
            pg.text(37,pg.h-30,"MODULUS   /   " + title,10,True,"#D6E9DD")
            pg.text(37,pg.h-57,heading,16,True,"#FFFFFF")
            if sub:
                pg.text(37,pg.h-101,pdfdoc.fit(sub,520,9),9)
            pg.text(37,24,"MODULUS v0.12   /   Karne ve Dönem Planlama",8,False,"#546965")
            pg.text(556,24,str(len(doc.pages)),9,True,align="right")
            return pg
        pg = page()
        cols = [(x,w,"left") for x,w in zip(data[0],widths)]
        pdfdoc.table(doc,pg,37,pg.h-115,cols,data[1:],size=9,top_margin=115,new_page=page)
    return doc.bytes()
