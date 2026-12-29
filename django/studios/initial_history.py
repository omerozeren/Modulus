"""İlk geçişte, öğrenci listesi ile birden fazla dönemi aynı tabloda al."""
import re

from modulus import sheet, xlsx
from modulus.karne_pool import column, norm, parse

COLUMNS = ["Öğrenci no", "Ad soyad", "Dönem", "Stüdyo", "Yürütücü", "Harf notu", "Puan", "Sonuç",
           "Yürütücü 2", "Yürütücü 3", "Cinsiyet", "Proje konusu"]


def workbook():
    examples = [
        COLUMNS,
        ["00001", "Örnek Öğrenci", "2024–2025 Bahar", "STD II", "hoca1", "BB", 82, "Geçti", "", "", "Kız", "Konut"],
        ["00001", "Örnek Öğrenci", "2025 Güz", "STD III", "hoca2", "CB", 74, "Geçti", "hoca3", "", "Kız", "Kültür merkezi"],
        ["00002", "İkinci Öğrenci", "2025 Güz", "STD III", "hoca3", "FF", 35, "Kaldı", "", "", "Erkek", "Okul"],
    ]
    notes = [
        ["Alan", "Nasıl doldurulur?"],
        ["Aktarım", "İlk sayfaya kendi listenizi girin. Örnek sayfası sisteme aktarılmaz."],
        ["Öğrenci no", "Her dönem aynı numarayı kullanın. Başındaki sıfırları koruyun."],
        ["Ad soyad", "Havuzda olmayan öğrenciler ad soyad ile otomatik eklenir."],
        ["Dönem", "Her öğrenci için dönem başına bir satır girin. Örnek dönem 2025–2026 Güz."],
        ["Stüdyo", "STD I ile STD VIII arasında bir stüdyo, 1–8 arasında bir sayı, Yapı Uygulama veya Restorasyon yazın."],
        ["Yürütücü", "Kullanıcı adı, e-posta veya ad soyad girin. Ek hocalar için sağdaki sütunları kullanın."],
        ["Harf notu ve puan", "Varsa ikisini de girin. Puan 0–100 aralığındadır."],
        ["Sonuç", "Geçti, Kaldı veya Bekliyor yazın. Boşsa harf notunun karşılığını önizlemede seçebilirsiniz."],
        ["Cinsiyet", "İsteğe bağlı. Kız veya Erkek. Yalnızca grupların dengeli dağıtılması için kullanılır."],
        ["Proje konusu", "İsteğe bağlı. Örneğin konut, okul, müze. Öğrencinin aynı konuyu yeniden almaması için kullanılır."],
        ["Dağıtım", "Karne bölümünde gelecek dönemi açıp önerileri kontrol edin. Ardından taslak planlara uygulayın."],
    ]
    return xlsx.make_book([("Aktarım", [COLUMNS]), ("Örnek", examples), ("Açıklamalar", notes)],
                          text_cols={0}, formatted=True)


def parse_initial(grid, threshold=""):
    grid = [row for row in grid if any(sheet.clean(c) for c in row)]
    if not grid:
        raise ValueError("Geçmiş dönem tablosu boş.")
    if not any(column(cell) == "number" for cell in grid[0]):
        grid.insert(0, COLUMNS)
        offset = 1
    else:
        offset = 0
    rows = parse(grid, "history")
    threshold = threshold.strip().replace(",", ".")
    if threshold and (not re.fullmatch(r"[0-9]{1,3}(?:[.][0-9]+)?", threshold) or not 0 <= float(threshold) <= 100):
        raise ValueError("Geçme sınırını 0 ile 100 arasında girin.")
    names = {}
    for r in rows:
        r["line"] -= offset
        num = r["number"].casefold()
        if r["name"]:
            if norm(names.setdefault(num, r["name"])) != norm(r["name"]):
                raise ValueError(f"{r['line']}. satırda {r['number']} için farklı bir ad soyad var.")
        if not r["score"] and re.fullmatch(r"[0-9]+(?:[,.][0-9]+)?", r["grade"]):
            r["score"], r["grade"] = r["grade"], ""
        if not r["result"] and threshold and re.fullmatch(r"[0-9]+(?:[,.][0-9]+)?", r["score"]):
            passed = float(r["score"].replace(",", ".")) >= float(threshold)
            r["result"] = "Geçti" if passed else "Kaldı"
            r["calculated"] = threshold
    numbers = {}
    for r in rows:
        key = r["number"].casefold()
        r["number"] = numbers.setdefault(key, r["number"])
        r["name"] = names.get(key, "")
    return rows
