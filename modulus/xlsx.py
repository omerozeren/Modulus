"""Excel (.xlsx) ve CSV dosyalarını hücre tablosuna (liste listesi, hepsi metin) çeviren küçük okuyucu.

Dış kütüphane gerekmez: .xlsx bir ZIP içindeki XML dosyalarıdır. Yalnızca ilk (etkin) çalışma sayfasının hücre
değerleri okunur; biçim, formül ve grafikler yok sayılır. Öğrenci numaralarının başındaki sıfırlar korunur:
metin olarak saklanan hücre olduğu gibi alınır; sayı olarak saklanıp "00000000" gibi sıfır biçimiyle gösterilen
hücre aynı uzunluğa sıfırla tamamlanır.
"""
from __future__ import annotations

import csv
import io
import zipfile
import xml.etree.ElementTree as ET

MAX_ROWS = 5000
MAX_COLS = 50
MAX_XML = 30 * 1024 * 1024  # açılmış XML boyutu sınırı (sıkıştırma bombasına karşı)
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "pr": "http://schemas.openxmlformats.org/package/2006/relationships"}


class SheetError(ValueError):
    pass


def _col_index(ref: str) -> int:
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + (ord(ch.upper()) - 64)
    return n - 1


def _read(z: zipfile.ZipFile, name: str) -> bytes | None:
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_XML:
        raise SheetError("Dosya çok büyük.")
    return z.read(info)


def _text(el) -> str:
    """Paylaşılan/satır içi metin: <t> ve zengin metin parçaları (<r><t>), fonetik (<rPh>) hariç."""
    out = []
    for node in el.iter():
        if node.tag == f"{{{NS['m']}}}rPh":
            continue
        if node.tag == f"{{{NS['m']}}}t" and node.text:
            out.append(node.text)
    return "".join(out)


def _number(raw: str, fmt: str) -> str:
    try:
        v = float(raw)
    except ValueError:
        return raw
    if v == int(v) and abs(v) < 1e15:
        s = str(int(v))
        code = fmt.split(";")[0].strip().strip('"')
        if code and set(code) == {"0"}:
            s = s.zfill(len(code))  # "00000000" biçimli numara: baştaki sıfırlar geri gelir
        return s
    return format(v, ".15g")


def read_xlsx(data: bytes) -> list[list[str]]:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise SheetError("Dosya okunamadı. Excel'de 'Farklı kaydet → Excel Çalışma Kitabı (.xlsx)' ile kaydedin.")
    with z:
        wb = _read(z, "xl/workbook.xml")
        if wb is None:
            raise SheetError("Bu bir Excel çalışma kitabı değil.")
        root = ET.fromstring(wb)
        sheets = root.findall("m:sheets/m:sheet", NS)
        if not sheets:
            raise SheetError("Çalışma kitabında sayfa yok.")
        active = 0
        view = root.find("m:bookViews/m:workbookView", NS)
        if view is not None and view.get("activeTab", "").isdigit():
            active = min(int(view.get("activeTab")), len(sheets) - 1)
        rid = sheets[active].get(f"{{{NS['r']}}}id")
        target = "worksheets/sheet1.xml"
        rels = _read(z, "xl/_rels/workbook.xml.rels")
        if rels is not None:
            for rel in ET.fromstring(rels).findall("pr:Relationship", NS):
                if rel.get("Id") == rid:
                    target = rel.get("Target", target)
        target = target.lstrip("/")
        path = target if target.startswith("xl/") else "xl/" + target
        sheet = _read(z, path)
        if sheet is None:
            raise SheetError("Çalışma sayfası bulunamadı.")
        shared = []
        ss = _read(z, "xl/sharedStrings.xml")
        if ss is not None:
            shared = [_text(si) for si in ET.fromstring(ss).findall("m:si", NS)]
        formats: list[str] = []
        st = _read(z, "xl/styles.xml")
        if st is not None:
            sr = ET.fromstring(st)
            custom = {nf.get("numFmtId"): nf.get("formatCode", "") for nf in sr.findall("m:numFmts/m:numFmt", NS)}
            for xf in sr.findall("m:cellXfs/m:xf", NS):
                fid = xf.get("numFmtId", "0")
                formats.append("@" if fid == "49" else custom.get(fid, ""))
        grid: list[list[str]] = []
        for row in ET.fromstring(sheet).iter(f"{{{NS['m']}}}row"):
            r = int(row.get("r", len(grid) + 1)) - 1
            if r >= MAX_ROWS:
                raise SheetError(f"En çok {MAX_ROWS} satır okunabilir.")
            while len(grid) <= r:
                grid.append([])
            cells = grid[r]
            for k, c in enumerate(row.findall("m:c", NS)):
                ci = _col_index(c.get("r", "")) if c.get("r") else len(cells)
                if ci >= MAX_COLS or ci < 0:
                    continue
                t = c.get("t", "n")
                v = c.find("m:v", NS)
                raw = v.text if v is not None and v.text is not None else ""
                if t == "s":
                    val = shared[int(raw)] if raw.isdigit() and int(raw) < len(shared) else ""
                elif t == "inlineStr":
                    is_ = c.find("m:is", NS)
                    val = _text(is_) if is_ is not None else ""
                elif t in ("str", "e"):
                    val = raw
                elif t == "b":
                    val = "DOĞRU" if raw == "1" else "YANLIŞ"
                else:
                    s = c.get("s", "0")
                    fmt = formats[int(s)] if s.isdigit() and int(s) < len(formats) else ""
                    val = _number(raw, fmt) if raw else ""
                while len(cells) <= ci:
                    cells.append("")
                cells[ci] = val
        return grid


def read_csv(data: bytes) -> list[list[str]]:
    for enc in ("utf-8-sig", "cp1254", "latin-1"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    first = text.split("\n", 1)[0]
    delim = max((";", "\t", ","), key=first.count)
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    if len(rows) > MAX_ROWS:
        raise SheetError(f"En çok {MAX_ROWS} satır okunabilir.")
    return [r[:MAX_COLS] for r in rows]


def read_file(filename: str, data: bytes) -> list[list[str]]:
    name = filename.lower()
    if name.endswith(".xlsx") or name.endswith(".xlsm"):
        return read_xlsx(data)
    if name.endswith(".csv") or name.endswith(".txt"):
        return read_csv(data)
    if name.endswith(".xls"):
        raise SheetError("Eski .xls biçimi okunamıyor. Excel'de 'Farklı kaydet → Excel Çalışma Kitabı (.xlsx)' "
                         "seçin ya da hücreleri kopyalayıp tabloya yapıştırın.")
    raise SheetError("Yalnızca .xlsx ya da .csv dosyası yüklenebilir.")


def make_xlsx(rows: list[list], text_cols: set[int] = frozenset()) -> bytes:
    """Testler ve örnek şablon için en basit .xlsx üretir (ilk satır başlık olabilir).
    text_cols: metin olarak saklanacak sütunlar (baştaki sıfırlar için); diğer sayılar sayı olarak yazılır."""
    def esc(s):
        return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    body = []
    for r, row in enumerate(rows, 1):
        cells = []
        for c, v in enumerate(row):
            ref = (chr(65 + c) if c < 26 else "A" + chr(65 + c - 26)) + str(r)
            if isinstance(v, (int, float)) and c not in text_cols:
                cells.append(f'<c r="{ref}"><v>{v}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{esc(v)}</t></is></c>')
        body.append(f'<row r="{r}">{"".join(cells)}</row>')
    sheet = ('<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/'
             f'spreadsheetml/2006/main"><sheetData>{"".join(body)}</sheetData></worksheet>')
    wb = ('<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/'
          '2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
          '<sheet name="Liste" sheetId="1" r:id="rId1"/></sheets></workbook>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/'
            '2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
            '2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
    ctypes = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
              'content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
              'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/'
              'workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
              '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-'
              'officedocument.spreadsheetml.worksheet+xml"/></Types>')
    root_rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/'
                 'package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
                 'officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ctypes)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return buf.getvalue()
