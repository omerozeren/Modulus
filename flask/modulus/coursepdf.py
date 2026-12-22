"""Bağımlılıksız, metin tabanlı A4 ders dosyası. Türkçe için özel Helvetica kodlaması."""
import textwrap
import unicodedata


def render(text):
    def literal(s):
        raw = unicodedata.normalize("NFC", s).encode("cp1254", "replace")
        return b"(" + raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") + b")"

    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b""]
    for font in ("Helvetica", "Helvetica-Bold"):
        objects.append(f"""<< /Type /Font /Subtype /Type1 /BaseFont /{font}
        /Encoding << /Type /Encoding /BaseEncoding /WinAnsiEncoding
        /Differences [208 /Gbreve 221 /Idotaccent /Scedilla 240 /gbreve 253 /dotlessi /scedilla] >> >>""".encode())
    pages, rows, y = [], [], 0
    for line in text.splitlines():
        heading = line.isupper() and len(line) < 80
        for part in textwrap.wrap(line, width=72 if heading else 86) or [""]:
            if y < (84 if heading else 55):
                rows = []
                pages.append(rows)
                y = 765
            if part:
                rows.append((y, heading, part))
            y -= 18 if heading else 14 if part else 8

    ids = []
    for n, rows in enumerate(pages, 1):
        content = [b"0.07 0.22 0.27 rg 0 789 595 53 re f",
                   b"BT 1 1 1 rg /B 13 Tf 46 809 Td (MODULUS    /    MiAK     +     EK 3) Tj ET",
                   f"BT 0.12 0.31 0.34 rg /R 9 Tf 46 29 Td (MODULUS v0.12    /    {n} - {len(pages)}) Tj ET".encode()]
        for y, heading, line in rows:
            style = "0.00 0.35 0.32 rg /B 11" if heading else "0.09 0.16 0.20 rg /R 10"
            content.append(f"BT {style} Tf 46 {y} Td ".encode() + literal(line) + b" Tj ET")
        body = b"\n".join(content)
        stream = len(objects) + 1
        objects.append(f"<< /Length {len(body)} >>\nstream\n".encode() + body + b"\nendstream")
        ids.append(f"{stream+1} 0 R")
        objects.append(f"""<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842]
            /Resources << /Font << /R 3 0 R /B 4 0 R >> >> /Contents {stream} 0 R >>""".encode())
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(ids)}] /Count {len(ids)} >>".encode()
    data = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    xref = ["0000000000 65535 f "]
    for i, obj in enumerate(objects, 1):
        xref.append(f"{len(data):010} 00000 n ")
        data.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    trailer = f"xref\n0 {len(xref)}\n" + "\n".join(xref)
    trailer += f"\ntrailer\n<< /Size {len(xref)} /Root 1 0 R >>\nstartxref\n{len(data)}\n%%EOF\n"
    return bytes(data) + trailer.encode()
