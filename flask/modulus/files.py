"""Dosya saklama: stüdyo kaynakları, süreç dosyaları ve MiAK örnek projeleri.

Dosyalar veri klasöründe rastgele adlarla saklanır; özgün ad yalnızca veritabanında tutulur.
Erişim her zaman yetki kontrolünden geçen bir adresle yapılır.
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

CATEGORIES = {
    "kaynak": "Stüdyo kaynakları",
    "surec": "Ara jüri ve süreç notları",
    "miak": "MiAK örnek projesi",
}
ALLOWED = {"pdf", "jpg", "jpeg", "png", "webp", "docx", "doc", "pptx", "xlsx", "zip", "dwg", "txt", "mp4"}
INLINE = {"pdf": "application/pdf", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
          "webp": "image/webp", "txt": "text/plain; charset=utf-8", "mp4": "video/mp4"}


def ext_of(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def clean_name(name: str) -> str:
    name = os.path.basename(name.replace("\\", "/")).strip()
    keep = "".join(ch for ch in name if ch.isalnum() or ch in " ._-()")
    return (keep or "dosya")[:120]


def store(root: Path, course_id: int, filename: str, data: bytes) -> tuple[str, str, int]:
    """Dosyayı kaydeder. Dönüş: (kayıtlı ad, temiz özgün ad, boyut)."""
    ext = ext_of(filename)
    if ext not in ALLOWED:
        raise ValueError(f"'.{ext or '?'}' türü kabul edilmiyor. İzin verilenler: "
                         + ", ".join(sorted(ALLOWED)))
    if not data:
        raise ValueError("Dosya boş.")
    folder = root / "dosyalar" / str(course_id)
    folder.mkdir(parents=True, exist_ok=True)
    stored = f"{course_id}/{secrets.token_hex(16)}.{ext}"
    (root / "dosyalar" / stored).write_bytes(data)
    return stored, clean_name(filename), len(data)


def path_of(root: Path, stored: str) -> Path:
    p = (root / "dosyalar" / stored).resolve()
    if not str(p).startswith(str((root / "dosyalar").resolve())):
        raise ValueError("Geçersiz dosya yolu.")
    return p


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)
