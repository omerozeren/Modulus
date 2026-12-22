"""Öğrenci teslim dosyalarının saklanması (v0.8).

PDF'ler veritabanına yazılmaz. Veritabanı yalnızca dosyanın göreli yolunu, boyutunu, özetini (SHA-256) ve teslim
bilgilerini tutar. Fiziksel dosyalar depolama kökünün altında rastgele ve benzersiz adlarla durur:

    <kök>/<stüdyo-dönem kimliği>/<kayıt kimliği>/<teslim türü>-<rastgele>.pdf

Kök varsayılan olarak veri klasöründeki ``teslimler`` dizinidir; ``--storage`` seçeneği ya da ``MODULUS_STORAGE``
ortam değişkeniyle harici disk, NAS veya ağ paylaşımı gösterilebilir. Başka bir depolama türüne (ör. bulut)
geçmek için aynı yöntemleri (save, open_path, delete, exists, usage) sağlayan bir sınıf yazmak yeterlidir;
veritabanındaki ``storage`` sütunu her dosyanın hangi depoda olduğunu söyler.

Yükleme bellekte tutulmaz: Werkzeug gelen dosyayı 500 KB'tan sonra geçici diske yazar, burada da 1 MB'lık
parçalarla kopyalanır. Yeni dosya önce geçici adla yazılır, doğrulanır ve ancak sonra kalıcı adına taşınır.
"""
from __future__ import annotations

import hashlib
import io
import os
import secrets
import shutil
import threading
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

CHUNK = 1024 * 1024
PDF_HEAD = b"%PDF-"
PDF_TAIL = b"%%EOF"


# ------------------------------------------------------------------ Türkiye saati
def _turkey_tz():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Europe/Istanbul")
    except Exception:  # Windows'ta saat dilimi veritabanı olmayabilir; Türkiye 2016'dan beri sabit UTC+3
        return timezone(timedelta(hours=3), "TRT")


TZ = _turkey_tz()


def now() -> datetime:
    """Türkiye saatiyle şimdiki zaman (saat dilimi bilgisi olmadan, kayıtlarla karşılaştırmak için)."""
    return datetime.now(TZ).replace(tzinfo=None, microsecond=0)


def stamp(dt: datetime | None = None) -> str:
    return (dt or now()).strftime("%Y-%m-%d %H:%M:%S")


# ------------------------------------------------------------------ hata
class StorageError(ValueError):
    """Kullanıcıya gösterilebilecek yükleme hatası. status: web yanıtının HTTP kodu (413 = boyut sınırı)."""

    def __init__(self, msg: str, status: int = 422):
        super().__init__(msg)
        self.status = status


# ------------------------------------------------------------------ yerel depo
class LocalStorage:
    kind = "yerel"

    def __init__(self, root: Path):
        self.root = Path(root)
        self._mkdir_lock = threading.Lock()

    def _abs(self, key: str) -> Path:
        # Windows'ta depoya kısa (8.3) yoldan erişilebilir. Eş zamanlı klasör
        # oluşturulurken henüz var olmayan dosyayı da aynı tam kökten çöz.
        base = self.root.resolve()
        p = (base / key).resolve()
        if p != base and base not in p.parents:
            raise StorageError("Geçersiz dosya yolu.")
        return p

    def open_path(self, key: str) -> Path:
        return self._abs(key)

    def _destination(self, key: str) -> Path:
        # Paralel yüklemeler klasör oluştururken birbirlerinin yol çözümünü
        # etkilemesin. Dosya aktarımı kilit dışında sürer.
        with self._mkdir_lock:
            target = self._abs(key)
            target.parent.mkdir(parents=True, exist_ok=True)
            return self._abs(key)

    def exists(self, key: str, size: int | None = None) -> bool:
        try:
            p = self._abs(key)
            return p.is_file() and (size is None or p.stat().st_size == size)
        except (OSError, StorageError):
            return False

    def delete(self, key: str) -> None:
        try:
            self._abs(key).unlink()
        except (OSError, StorageError):
            pass

    def save_pdf(self, src, folder: str, prefix: str, limit: int) -> dict:
        """Akıştan PDF kaydeder. Dönüş: {key, size, sha256}. Hata olursa geçici dosya silinir, StorageError.

        Sunucu tarafı denetim: ilk 1024 bayt içinde '%PDF-' imzası ve son 4 KB içinde '%%EOF' işareti. Yarım kalan
        (kesilen) bir yükleme son işareti taşımadığı için teslim sayılmaz."""
        tmp_dir = self.root / ".gecici"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp = tmp_dir / f"{secrets.token_hex(16)}.part"
        digest, size, head, tail = hashlib.sha256(), 0, b"", b""
        try:
            with open(tmp, "wb") as out:
                while True:
                    chunk = src.read(CHUNK)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > limit:
                        raise StorageError(f"Dosya {human_size(limit)} sınırını aşıyor.", 413)
                    if len(head) < 1024:
                        head += chunk[:1024 - len(head)]
                    tail = (tail + chunk)[-4096:]
                    digest.update(chunk)
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
            if size == 0:
                raise StorageError("Dosya boş.")
            if PDF_HEAD not in head:
                raise StorageError("Dosya PDF değil. Lütfen paftalarınızı PDF olarak kaydedip yükleyin.")
            if PDF_TAIL not in tail:
                raise StorageError("PDF eksik ya da bozuk görünüyor (yükleme tamamlanmamış olabilir). Tekrar deneyin.")
            key = f"{folder}/{prefix}-{secrets.token_hex(12)}.pdf"
            final = self._destination(key)
            os.replace(tmp, final)
        except BaseException:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
        return {"key": key, "size": size, "sha256": digest.hexdigest()}

    def save_bytes(self, key: str, data: bytes) -> None:
        """Küçük türetilmiş dosyalar (v0.9 önizleme görselleri) için atomik yazma: yarım dosya görünmez."""
        final = self._destination(key)
        tmp = final.with_name(final.name + f".{secrets.token_hex(6)}.part")
        try:
            with open(tmp, "wb") as out:
                out.write(data)
            os.replace(tmp, final)
        except BaseException:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise

    def usage(self) -> dict:
        """Diskteki toplam, kullanılan ve boş alan (depolama kökünün bulunduğu birimde)."""
        self.root.mkdir(parents=True, exist_ok=True)
        du = shutil.disk_usage(self.root)
        return {"total": du.total, "used": du.used, "free": du.free, "root": str(self.root)}


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}".replace(".", ",")
        n /= 1024
    return str(n)


# ------------------------------------------------------------------ akış hâlinde ZIP
class _Sink(io.RawIOBase):
    def __init__(self):
        self.buf = bytearray()
        self.pos = 0

    def writable(self):
        return True

    def seekable(self):
        return False

    def write(self, b):
        self.buf += b
        self.pos += len(b)
        return len(b)

    def tell(self):
        return self.pos

    def take(self) -> bytes:
        out = bytes(self.buf)
        self.buf.clear()
        return out


def stream_zip(items, texts=()):
    """ZIP'i diske ya da belleğe toplamadan parça parça üretir (çok büyük arşivler için).

    items: [(arşivdeki ad, dosya yolu)], texts: [(arşivdeki ad, metin)]. PDF'ler zaten sıkıştırılmış olduğundan
    yeniden sıkıştırılmaz (ZIP_STORED). Bulunamayan dosya atlanır ve EKSIK_DOSYALAR.txt'ye yazılır."""
    sink = _Sink()
    missing = []
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
        for name, text in texts:
            z.writestr(name, text, compress_type=zipfile.ZIP_DEFLATED)
            yield sink.take()
        for name, path in items:
            try:
                f = open(path, "rb")
            except OSError:
                missing.append(name)
                continue
            with f, z.open(name, "w", force_zip64=True) as w:
                while chunk := f.read(CHUNK):
                    w.write(chunk)
                    if len(sink.buf) >= CHUNK:
                        yield sink.take()
            yield sink.take()
        if missing:
            z.writestr("EKSIK_DOSYALAR.txt", "Diskte bulunamayan dosyalar:\n" + "\n".join(missing))
    yield sink.take()


def copy_tree_incremental(src: Path, dst: Path) -> tuple[int, int]:
    """Yedek klasörüne yalnızca yeni ya da değişmiş dosyaları kopyalar. Dönüş: (kopyalanan, atlanan)."""
    copied = skipped = 0
    if not src.is_dir():
        return 0, 0
    for p in src.rglob("*"):
        if not p.is_file() or ".gecici" in p.parts:
            continue
        target = dst / p.relative_to(src)
        try:
            st = p.stat()
            if target.is_file() and target.stat().st_size == st.st_size and \
                    int(target.stat().st_mtime) >= int(st.st_mtime):
                skipped += 1
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)
            copied += 1
        except OSError:
            continue
    return copied, skipped
