"""Bağımlılıksız PDF yazıcı (v0.9): metin, dikdörtgen, çizgi ve JPEG görsel.

Katalog, değerlendirme analizi ve akademik gelişim raporu bu modülle üretilir. Yazı tipi PDF'in standart Helvetica'sıdır;
Türkçe karakterler coursepdf.py'deki gibi Windows-1254 kodlaması ve /Differences tablosuyla gösterilir. Görseller
(JPEG) yeniden sıkıştırılmadan, oranları korunarak gömülür ve yazma sırasında diskten okunur (bellekte biriktirilmez).
Koordinatlar PDF puntosu, başlangıç noktası sayfanın sol alt köşesidir.
"""
from __future__ import annotations

import io
import unicodedata
from pathlib import Path

A4_PORTRAIT = (595.0, 842.0)
A4_LANDSCAPE = (842.0, 595.0)

# Helvetica genişlikleri (1/1000 em, Adobe AFM). Türkçe harfler temel harfin genişliğini kullanır.
_W = dict(zip(" !\"#$%&'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~",
              [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278] + [556] * 10 +
              [278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833,
               722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556,
               556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556,
               500, 722, 500, 500, 500, 334, 260, 334, 584]))
_W.update({"ç": 500, "ğ": 556, "ı": 222, "ö": 556, "ş": 500, "ü": 556, "Ç": 722, "Ğ": 778, "İ": 278, "Ö": 778,
           "Ş": 667, "Ü": 722, "â": 556, "î": 278, "û": 556, "–": 556, "—": 1000, "·": 278, "’": 222, "‘": 222,
           "“": 333, "”": 333, "…": 1000, "°": 400, "×": 584, "•": 350})
_SUBST = {"−": "-", "✓": "+", "→": "-", "≥": ">=", "≤": "<=", "\u00a0": " ", "\u2009": " ", "\u202f": " "}

FONTS = b"""<< /Type /Font /Subtype /Type1 /BaseFont /%s
 /Encoding << /Type /Encoding /BaseEncoding /WinAnsiEncoding
 /Differences [208 /Gbreve 221 /Idotaccent /Scedilla 240 /gbreve 253 /dotlessi /scedilla] >> >>"""


def clean(s) -> str:
    s = unicodedata.normalize("NFC", str(s if s is not None else ""))
    return "".join(_SUBST.get(ch, ch) for ch in s)


def width(s: str, size: float, bold: bool = False) -> float:
    w = sum(_W.get(ch, 556) for ch in clean(s)) * size / 1000
    return w * 1.06 if bold else w


def wrap(text: str, max_w: float, size: float, bold: bool = False) -> list[str]:
    out = []
    for para in clean(text).split("\n"):
        line = ""
        for word in para.split(" "):
            cand = f"{line} {word}" if line else word
            if width(cand, size, bold) <= max_w or not line:
                line = cand
            else:
                out.append(line)
                line = word
        out.append(line)
    return out


def fit(text: str, max_w: float, size: float, bold: bool = False) -> str:
    """Tek satıra sığmayan metni '…' ile kısaltır."""
    text = clean(text)
    if width(text, size, bold) <= max_w:
        return text
    while text and width(text + "…", size, bold) > max_w:
        text = text[:-1]
    return text + "…"


def _literal(s: str) -> bytes:
    raw = clean(s).encode("cp1254", "replace")
    return b"(" + raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)").replace(b"\r", b"") + b")"


def jpeg_info(data: bytes) -> tuple[int, int, int]:
    """(genişlik, yükseklik, bileşen sayısı). JPEG değilse ValueError."""
    if data[:3] != b"\xff\xd8\xff":
        raise ValueError("JPEG değil")
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg = int.from_bytes(data[i + 2:i + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            h = int.from_bytes(data[i + 5:i + 7], "big")
            w = int.from_bytes(data[i + 7:i + 9], "big")
            comps = data[i + 9]
            if not (w and h and comps in (1, 3, 4)):
                raise ValueError("JPEG boyutu okunamadı")
            return w, h, comps
        i += 2 + seg
    raise ValueError("JPEG boyutu okunamadı")


def _rgb(c) -> str:
    if isinstance(c, str):
        c = c.lstrip("#")
        c = tuple(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return " ".join(f"{v:.3f}" for v in c)


class Page:
    def __init__(self, doc: "Doc", size: tuple[float, float]):
        self.doc, self.w, self.h = doc, size[0], size[1]
        self.ops: list[bytes] = []
        self.images: set[int] = set()

    def text(self, x, y, s, size=10, bold=False, color="#16181D", align="left"):
        s = clean(s)
        if align != "left":
            tw = width(s, size, bold)
            x = x - tw if align == "right" else x - tw / 2
        font = "B" if bold else "R"
        self.ops.append(f"BT {_rgb(color)} rg /{font} {size:g} Tf {x:.2f} {y:.2f} Td ".encode() + _literal(s) + b" Tj ET")

    def paragraph(self, x, y, s, max_w, size=10, bold=False, color="#16181D", leading=1.35) -> float:
        """Sarılmış metin; dönüş: son satırın altındaki y."""
        for line in wrap(s, max_w, size, bold):
            self.text(x, y, line, size, bold, color)
            y -= size * leading
        return y

    def rect(self, x, y, w, h, fill=None, stroke=None, lw=0.6):
        parts = []
        if fill:
            parts.append(f"{_rgb(fill)} rg")
        if stroke:
            parts.append(f"{_rgb(stroke)} RG {lw:g} w")
        op = "B" if fill and stroke else "f" if fill else "S"
        self.ops.append(f"{' '.join(parts)} {x:.2f} {y:.2f} {w:.2f} {h:.2f} re {op}".encode())

    def line(self, x1, y1, x2, y2, color="#16181D", lw=0.6):
        self.ops.append(f"{_rgb(color)} RG {lw:g} w {x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S".encode())

    def polyline(self, pts, color="#16181D", lw=1.2):
        if len(pts) < 2:
            return
        path = " ".join(f"{x:.2f} {y:.2f} {'m' if i == 0 else 'l'}" for i, (x, y) in enumerate(pts))
        self.ops.append(f"{_rgb(color)} RG {lw:g} w {path} S".encode())

    def image(self, img_id: int, x, y, max_w, max_h, align="center") -> tuple[float, float, float, float]:
        """Görseli kutuya oranını bozmadan sığdırır (kırpmaz). Dönüş: çizilen (x, y, w, h)."""
        iw, ih = self.doc.images[img_id]["size"]
        k = min(max_w / iw, max_h / ih)
        w, h = iw * k, ih * k
        dx = (max_w - w) / 2 if align == "center" else 0
        dy = (max_h - h) / 2 if align == "center" else max_h - h
        self.ops.append(f"q {w:.2f} 0 0 {h:.2f} {x + dx:.2f} {y + dy:.2f} cm /I{img_id} Do Q".encode())
        self.images.add(img_id)
        return x + dx, y + dy, w, h


class Doc:
    def __init__(self, size=A4_PORTRAIT, title: str = ""):
        self.size = size
        self.title = title
        self.pages: list[Page] = []
        self.images: dict[int, dict] = {}

    def page(self, size=None) -> Page:
        p = Page(self, size or self.size)
        self.pages.append(p)
        return p

    def add_jpeg(self, path: Path) -> int:
        """Diskteki JPEG'i kaydeder (boyutu okunur, içerik yazma anında akıtılır). Hatalıysa ValueError."""
        with open(path, "rb") as f:
            head = f.read(256 * 1024)
        w, h, comps = jpeg_info(head)
        img_id = len(self.images) + 1
        self.images[img_id] = {"path": Path(path), "size": (w, h), "comps": comps}
        return img_id

    def write(self, out) -> None:
        """PDF'i dosya benzeri nesneye yazar."""
        offsets: list[int] = []
        pos = 0

        def emit(b: bytes):
            nonlocal pos
            out.write(b)
            pos += len(b)

        def obj(num: int, body: bytes):
            while len(offsets) < num:
                offsets.append(0)
            offsets[num - 1] = pos
            emit(f"{num} 0 obj\n".encode() + body + b"\nendobj\n")

        emit(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        # 1 katalog, 2 sayfalar, 3-4 yazı tipleri, 5 bilgi, sonra görseller, sonra sayfa içerikleri
        img_obj = {img_id: 5 + i for i, img_id in enumerate(sorted(self.images), 1)}
        nxt = 6 + len(self.images)
        page_objs = []
        for p in self.pages:
            page_objs.append((nxt, nxt + 1))
            nxt += 2
        obj(1, b"<< /Type /Catalog /Pages 2 0 R >>")
        kids = " ".join(f"{pg} 0 R" for pg, _ in page_objs)
        obj(2, f"<< /Type /Pages /Kids [{kids}] /Count {len(self.pages)} >>".encode())
        obj(3, FONTS % b"Helvetica")
        obj(4, FONTS % b"Helvetica-Bold")
        obj(5, b"<< /Title " + _literal(self.title or "MODULUS") + b" /Producer (MODULUS v0.11) >>")
        for img_id, num in img_obj.items():
            im = self.images[img_id]
            data = im["path"].read_bytes()
            cs = {1: "/DeviceGray", 3: "/DeviceRGB", 4: "/DeviceCMYK"}[im["comps"]]
            extra = " /Decode [1 0 1 0 1 0 1 0]" if im["comps"] == 4 else ""
            head = (f"<< /Type /XObject /Subtype /Image /Width {im['size'][0]} /Height {im['size'][1]} "
                    f"/ColorSpace {cs} /BitsPerComponent 8 /Filter /DCTDecode{extra} /Length {len(data)} >>\nstream\n")
            obj(num, head.encode() + data + b"\nendstream")
            del data
        for p, (pg, content) in zip(self.pages, page_objs):
            xobj = " ".join(f"/I{i} {img_obj[i]} 0 R" for i in sorted(p.images))
            res = f"/Font << /R 3 0 R /B 4 0 R >>" + (f" /XObject << {xobj} >>" if xobj else "")
            obj(pg, f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {p.w:g} {p.h:g}] /Resources << {res} >> "
                    f"/Contents {content} 0 R >>".encode())
            body = b"\n".join(p.ops)
            obj(content, f"<< /Length {len(body)} >>\nstream\n".encode() + body + b"\nendstream")
        xref = pos
        emit(f"xref\n0 {len(offsets) + 1}\n0000000000 65535 f \n".encode())
        emit("".join(f"{o:010} 00000 n \n" for o in offsets).encode())
        emit(f"trailer\n<< /Size {len(offsets) + 1} /Root 1 0 R /Info 5 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())

    def bytes(self) -> bytes:
        buf = io.BytesIO()
        self.write(buf)
        return buf.getvalue()


def table(doc: Doc, page: Page, x: float, y: float, cols: list[tuple[str, float, str]], rows: list[list],
          size: float = 8.5, header_fill="#EEEAE1", row_h: float | None = None, fills=None, top_margin=60,
          bottom=50, new_page=None) -> tuple[Page, float]:
    """Basit tablo. cols: [(başlık, genişlik, 'left'|'right'|'center')]. fills: satır, sütun → renk ya da None.
    Sayfa biterse new_page() ile yeni sayfa açılır ve başlık tekrarlanır. Dönüş: (son sayfa, y)."""
    row_h = row_h or size * 2.1
    total_w = sum(c[1] for c in cols)

    def header(pg, yy):
        pg.rect(x, yy - row_h, total_w, row_h, fill=header_fill)
        cx = x
        for title, w, align in cols:
            tx = cx + 4 if align == "left" else cx + w - 4 if align == "right" else cx + w / 2
            pg.text(tx, yy - row_h + row_h * 0.35, fit(title, w - 8, size, True), size, True, align=align)
            cx += w
        return yy - row_h

    y = header(page, y)
    for ri, row in enumerate(rows):
        if y - row_h < bottom:
            page = new_page() if new_page else doc.page()
            y = header(page, page.h - top_margin)
        cx = x
        for ci, ((title, w, align), val) in enumerate(zip(cols, row)):
            fill = fills(ri, ci) if fills else None
            if fill:
                page.rect(cx, y - row_h, w, row_h, fill=fill)
            tx = cx + 4 if align == "left" else cx + w - 4 if align == "right" else cx + w / 2
            page.text(tx, y - row_h + row_h * 0.35, fit("" if val is None else val, w - 8, size), size, align=align)
            cx += w
        page.line(x, y - row_h, x + total_w, y - row_h, "#D9D4C8", 0.4)
        y -= row_h
    return page, y
