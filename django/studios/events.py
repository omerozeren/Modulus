"""Bölüm etkinlikleri: siteden ve Instagram'dan çekilen öneriler, elle ekleme ve MİAK raporuna alma.

Çekilen hiçbir kayıt kendiliğinden rapora girmez: sınav ilanı gibi duyurular da gelir, tarihi etkinlik günü değil yayın
günüdür. Yetkili kişi tarih ve türü doğrulayıp "Rapora al" der. Instagram yalnızca hesabın kendi erişim anahtarıyla,
Meta'nın resmî arayüzünden okunur; sayfa kazınmaz.
"""
import hashlib
import ipaddress
import json
import re
import socket
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlsplit, urldefrag
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_http_methods

from modulus.db import academic_key
from .miak_views import is_general
from .models import Activity, ActivitySource

INSTAGRAM = "https://graph.instagram.com"
MAX_BYTES, MAX_ITEMS = 3 * 1024 * 1024, 200
WORDS = (("seminer", r"seminer|konferans|söyleşi|panel|sempozyum|kongre|webinar|konuşma"), ("sergi", r"sergi(?!le)"),
         ("atolye", r"atölye|çalıştay|workshop"), ("gezi", r"gezi|saha çalışması"), ("yarisma", r"yarışma|ödül"),
         ("diger", r"etkinlik|tören|şenlik|festival|buluşma"))
MONTHS = "ocak şubat mart nisan mayıs haziran temmuz ağustos eylül ekim kasım aralık".split()
DATE = re.compile(r"\b(\d{1,2})[./](\d{1,2})[./](20\d\d)\b|\b(\d{1,2})\s+(" + "|".join(MONTHS) + r")\s+(20\d\d)\b|\b(20\d\d)-(\d\d)-(\d\d)")


def can_manage(user):
    """Yönetici, genel stüdyo koordinatörü ve etkinlik yetkisi verilen kişiler."""
    return is_general(user) or user.has_perm("studios.manage_events")


def lower(text):
    return text.replace("I", "ı").replace("İ", "i").lower()


def guess_kind(text):
    text = lower(text)
    return next((k for k, words in WORDS if re.search(r"\b(?:" + words + ")", text)), "")


def find_date(text):
    for m in DATE.finditer(lower(text)):
        g = m.groups()
        try:
            if g[0]:
                return date(int(g[2]), int(g[1]), int(g[0]))
            if g[3]:
                return date(int(g[5]), MONTHS.index(g[4]) + 1, int(g[3]))
            return date(int(g[6]), int(g[7]), int(g[8]))
        except ValueError:
            continue
    return None


# ------------------------------------------------------------------ güvenli indirme
def check_url(url):
    """Yalnızca dış ağdaki http(s) adresleri: sunucunun kendi iç servisleri bu ekrandan okunamaz."""
    part = urlsplit(url)
    try:
        port = part.port
    except ValueError:
        port = -1
    if part.scheme not in ("http", "https") or not part.hostname or part.username or port not in (None, 80, 443):
        raise ValueError("Adres http:// ya da https:// ile başlayan bir web sayfası olmalı.")
    try:
        found = {x[4][0] for x in socket.getaddrinfo(part.hostname, port or 443, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        raise ValueError("Site adresi bulunamadı.") from None
    if not found or any(not ipaddress.ip_address(ip.split("%")[0]).is_global for ip in found):
        raise ValueError("Bu adres dış ağda değil.")


class _Redirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url):
    """(içerik, karakter kümesi, son adres). Hata iletileri adresi, dolayısıyla erişim anahtarını içermez."""
    check_url(url)
    request = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; etkinlik-okuyucu)"})
    try:
        with build_opener(_Redirects).open(request, timeout=10) as r:
            body = r.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise ValueError("Sayfa çok büyük.")
            return body, r.headers.get_content_charset() or "utf-8", r.geturl()
    except HTTPError as exc:
        raise ValueError(f"Karşı taraf isteği reddetti (HTTP {exc.code}).") from None
    except (URLError, OSError):
        raise ValueError("Siteye bağlanılamadı.") from None


# ------------------------------------------------------------------ site
class _Node:
    __slots__ = ("tag", "parent", "text", "links")

    def __init__(self, tag, parent):
        self.tag, self.parent, self.text, self.links = tag, parent, [], set()


class _Page(HTMLParser):
    """Bağlantılar ve onları saran en küçük tarihli kutu (tablo satırı, liste öğesi, kart)."""
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
    DEPTH = 6

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.node, self.links, self.open, self.mute = _Node("", None), [], None, 0

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID:
            return
        if tag in ("script", "style", "nav", "footer"):
            self.mute += 1
        self.node = _Node(tag, self.node)
        if tag == "a":
            self.open = dict(href=dict(attrs).get("href") or "", text=[], node=self.node)

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        probe = self.node
        while probe.parent and probe.tag != tag:
            probe = probe.parent
        if not probe.parent:
            return  # karşılığı olmayan kapanış
        while self.node is not probe:
            self._leave()
        self._leave()

    def _leave(self):
        if self.node.tag in ("script", "style", "nav", "footer"):
            self.mute -= 1
        if self.node.tag == "a" and self.open:
            if not self.mute:
                self.links.append(self.open)
            self.open = None
        self.node = self.node.parent

    def handle_data(self, data):
        if self.mute or not data.strip():
            return
        if self.open:
            self.open["text"].append(data)
        node, depth = self.node, 0
        while node.parent and depth <= self.DEPTH:
            node.text.append(data)
            node, depth = node.parent, depth + 1


def parse_html(text, base):
    page = _Page()
    page.feed(text)
    page.close()
    host, rows = (urlsplit(base).hostname or "").removeprefix("www."), []
    for link in page.links:
        title, url = " ".join(" ".join(link["text"]).split()), urldefrag(urljoin(base, link["href"].strip()))[0]
        if len(title) < 12 or not url.startswith(("http://", "https://")) or url == urldefrag(base)[0] \
                or (urlsplit(url).hostname or "").removeprefix("www.") != host:
            continue
        rows.append((title, url, link["node"]))
        node, depth = link["node"], 0
        while node.parent and depth <= page.DEPTH:
            node.links.add(url)
            node, depth = node.parent, depth + 1
    out = {}
    for title, url, node in rows:
        when = depth = 0
        while node.parent and depth <= page.DEPTH and len(node.links) == 1:
            when = find_date(" ".join(node.text))
            if when:
                break
            node, depth = node.parent, depth + 1
        if url not in out and (when or guess_kind(title)):  # menü ve sabit sayfa bağlantıları elenir
            out[url] = (url, title, url, when or None, "")
    return list(out.values())


def parse_feed(body):
    """RSS ve Atom."""
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError:
        raise ValueError("Site akışı okunamadı.") from None
    out, tag = [], lambda e: e.tag.rsplit("}", 1)[-1]
    for item in (e for e in root.iter() if tag(e) in ("item", "entry")):
        got = {}
        for e in item:
            value = (e.text or "").strip() or (e.get("href") or "" if tag(e) == "link" else "")
            got.setdefault(tag(e), value)
        title, url = " ".join(got.get("title", "").split()), got.get("link", "")
        if not title or not url.startswith(("http://", "https://")):
            continue
        when, raw = None, got.get("pubDate") or got.get("published") or got.get("updated") or got.get("date") or ""
        try:
            from email.utils import parsedate_to_datetime
            when = parsedate_to_datetime(raw).date()
        except (TypeError, ValueError):
            when = find_date(raw)
        plain = re.sub(r"<[^>]+>", " ", got.get("description") or got.get("summary") or "")
        out.append((url, title, url, when, " ".join(plain.split())))
    return out


def read_site(source):
    body, charset, final = download(source.url)
    if body.lstrip()[:200].lower().startswith((b"<?xml", b"<rss", b"<feed")) and b"<html" not in body[:1000].lower():
        return parse_feed(body)
    try:
        text = body.decode(charset, "replace")
    except LookupError:
        text = body.decode("utf-8", "replace")
    return parse_html(text, final)


# ------------------------------------------------------------------ Instagram
def graph(path, **params):
    try:
        data = json.loads(download(f"{INSTAGRAM}/{path}?{urlencode(params)}")[0])
    except json.JSONDecodeError:
        raise ValueError("Instagram yanıtı okunamadı.") from None
    if not isinstance(data, dict):
        raise ValueError("Instagram yanıtı okunamadı.")
    return data


def read_instagram(source):
    # Anahtar 60 gün geçerlidir ve en az bir günlükken uzatılabilir: her hafta kendiliğinden yenilenir.
    if source.token_at and timezone.now() - source.token_at > timedelta(days=7):
        try:
            fresh = graph("refresh_access_token", grant_type="ig_refresh_token", access_token=source.token).get("access_token")
            if fresh:
                source.token, source.token_at = fresh, timezone.now()
        except ValueError:
            pass  # eski anahtar hâlâ geçerliyse okuma sürer; değilse aşağıdaki istek hatayı gösterir
    try:
        data = graph("me/media", fields="id,caption,permalink,timestamp", limit=50, access_token=source.token)
    except ValueError as exc:
        raise ValueError(f"Instagram okunamadı. {exc} Erişim anahtarı yanlış ya da süresi dolmuş olabilir.") from None
    out = []
    for m in data.get("data") or []:
        text, link = str(m.get("caption") or "").strip(), str(m.get("permalink") or "")
        if m.get("id") and link.startswith("https://"):
            title = next((" ".join(x.split()) for x in text.splitlines() if x.strip()), "") or "Instagram gönderisi"
            out.append((f"ig:{m['id']}", title, link, parse_date(str(m.get("timestamp") or "")[:10]), text))
    return out


# ------------------------------------------------------------------ çekme
def fetch(source):
    """Yeni kayıt sayısı. Hata kaynağa yazılır, diğer kaynakları durdurmaz."""
    source.error, before = "", Activity.objects.count()
    try:
        items = (read_instagram if source.kind == "instagram" else read_site)(source)[:MAX_ITEMS]
        if not items:
            source.error = "Sayfada tarihli bir duyuru bulunamadı. Duyuruların listelendiği sayfanın adresini yazın."
        Activity.objects.bulk_create([
            Activity(title=title[:300], url=url[:1000], date=when, text=text[:3000], source=source.kind,
                     kind=guess_kind(f"{title} {text}"), external=hashlib.sha256(key.encode()).hexdigest())
            for key, title, url, when, text in items if len(url) <= 1000], ignore_conflicts=True)
    except ValueError as exc:
        source.error = str(exc)[:300]
    source.checked_at = timezone.now()
    source.save()
    return Activity.objects.count() - before


def stale():
    limit = timezone.now() - timedelta(days=1)
    return any(s.checked_at is None or s.checked_at < limit for s in ActivitySource.objects.all())


# ------------------------------------------------------------------ rapor
def term_of(day):
    """Etkinlik günü → akademik dönem. Eylül–Ocak güz, Şubat–Ağustos bahar sayılır."""
    return academic_key(f"{day.year} Güz" if day.month >= 9 else f"{day.year - 1} Güz" if day.month == 1 else f"{day.year} Bahar")


def report_activities(term=""):
    rows = Activity.objects.filter(state="rapor", date__isnull=False)
    return [a for a in rows if not term or term_of(a.date) == academic_key(term)]


# ------------------------------------------------------------------ ekran
def filled(data):
    title, when = " ".join(data.get("title", "").split())[:300], None
    try:
        when = parse_date(data.get("date", ""))
    except ValueError:
        pass
    if not title or not when or data.get("kind") not in Activity.KINDS:
        raise ValueError("Etkinliğin adını, tarihini ve türünü girin.")
    return dict(title=title, date=when, kind=data["kind"], place=" ".join(data.get("place", "").split())[:150], state="rapor")


@login_required
@require_http_methods(["GET", "POST"])
def page(request):
    user = request.user
    if hasattr(user, "student") or not can_manage(user):
        raise PermissionDenied
    if request.method == "POST":
        try:
            change(request)
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect("activities")
    proposals = list(Activity.objects.filter(state="oneri"))
    return render(request, "studios/activities.html", {
        "likely": [a for a in proposals if a.kind], "others": [a for a in proposals if not a.kind],
        "accepted": Activity.objects.filter(state="rapor").select_related("by"), "skipped": Activity.objects.filter(state="gec")[:100],
        "kinds": Activity.KINDS, "sources": ActivitySource.objects.all(), "stale": stale()})


def change(request):
    data, act, user = request.POST, request.POST.get("act"), request.user
    number = lambda: int(data["id"]) if data.get("id", "").isdecimal() else 0
    if act == "fetch":
        sources = list(ActivitySource.objects.all())
        if not sources:
            raise ValueError("Önce site ya da Instagram kaynağı eklenmeli.")
        n = sum(fetch(s) for s in sources)
        messages.success(request, f"{n} yeni kayıt geldi." if n else "Yeni kayıt yok.")
    elif act == "add":
        url = data.get("url", "").strip()
        if url and (not url.startswith(("http://", "https://")) or len(url) > 1000):
            raise ValueError("Bağlantı https:// ile başlamalı.")
        Activity.objects.create(**filled(data), url=url, by=user)
        messages.success(request, "Etkinlik rapora eklendi.")
    elif act == "accept":
        row = get_object_or_404(Activity, pk=number())
        for name, value in filled(data).items():
            setattr(row, name, value)
        row.by = user
        row.save()
        messages.success(request, "Etkinlik rapora alındı.")
    elif act in ("skip", "restore"):
        row = get_object_or_404(Activity, pk=number())
        if act == "skip" and not row.external:
            row.delete()  # elle eklenen kayıt yeniden önerilmeyeceği için silinir
            messages.success(request, "Etkinlik silindi.")
            return
        row.state, row.by = "gec" if act == "skip" else "oneri", user
        row.save()
        messages.success(request, "Kayıt rapora alınmadı." if act == "skip" else "Kayıt önerilere döndü.")
    elif act == "skip_others":
        n = Activity.objects.filter(state="oneri", kind="", pk__in=[x for x in data.getlist("ids") if x.isdecimal()]).update(state="gec")
        messages.success(request, f"{n} duyuru geçildi.")
    elif act == "source_add":
        kind, url, token = data.get("kind"), data.get("url", "").strip(), data.get("token", "").strip()
        if kind == "site":
            if len(url) > 500:
                raise ValueError("Adres çok uzun.")
            check_url(url)
            source = ActivitySource.objects.filter(kind=kind, url=url).first() or ActivitySource(kind=kind, url=url)
        elif kind == "instagram":
            if not re.fullmatch(r"[A-Za-z0-9_.|-]{20,1000}", token):
                raise ValueError("Instagram erişim anahtarını eksiksiz yapıştırın.")
            source = ActivitySource.objects.filter(kind=kind).first() or ActivitySource(kind=kind)
            source.token, source.token_at = token, timezone.now()
        else:
            raise Http404
        n = fetch(source)
        if source.error:
            raise ValueError(f"Kaynak kaydedildi ama okunamadı: {source.error}")
        messages.success(request, f"Kaynak kaydedildi, {n} yeni kayıt geldi.")
    elif act == "source_delete":
        get_object_or_404(ActivitySource, pk=number()).delete()
        messages.success(request, "Kaynak kaldırıldı. Gelen kayıtlar duruyor.")
    else:
        raise PermissionDenied
