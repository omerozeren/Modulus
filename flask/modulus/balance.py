"""Karne dağıtımı. Tam sayılı en düşük maliyetli akış ve yerel değişimler."""
from collections import Counter, defaultdict
from fractions import Fraction
import heapq
import random

STUDIOS = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII")
# Sekiz stüdyonun yanında yürüyen projeler: I–VIII ilerlemesine girmez, aynı dönemde stüdyoyla birlikte alınabilir.
EXTRA = {"YU": "Yapı Uygulama", "RES": "Restorasyon"}


def title(code):
    return EXTRA.get(code) or f"Stüdyo {code}"


# Aynı konu sayılan sözcükler. Listede olmayan konularda ortak sözcük aranır (ör. "iskele" ↔ "iskele meydanı").
TOPIC_FAMILIES = {
    "konut": ("konut", "ev", "evi", "evler", "evleri", "villa", "apartman", "rezidans", "residans", "yurt", "yurdu"),
    "egitim": ("egitim", "okul", "okulu", "ilkokul", "ortaokul", "lise", "kres", "anaokulu", "kampus", "fakulte"),
    "saglik": ("saglik", "hastane", "hastanesi", "klinik", "poliklinik"),
    "kultur": ("kultur", "muze", "muzesi", "kutuphane", "kutuphanesi", "galeri", "sergi", "sanat", "tiyatro", "opera"),
    "konaklama": ("konaklama", "otel", "oteli", "hostel", "pansiyon", "tatil"),
    "spor": ("spor", "stadyum", "yuzme"),
    "ofis": ("ofis", "buro"),
    "ulasim": ("ulasim", "terminal", "istasyon", "gar", "havalimani", "otogar"),
}
TOPIC_COMMON = {"proje", "projesi", "tasarim", "tasarimi", "mimari", "mimarlik", "yapi", "yapisi", "yapilar", "bina",
                "binasi", "merkez", "merkezi", "studyo", "kompleks", "karma", "islevli", "fonksiyonlu", "cok", "icin",
                "alan", "alani", "yeni", "kucuk", "buyuk", "olcekli", "temel", "kentsel", "kent", "baglam", "toplu",
                "sosyal", "mekan", "kavram", "diploma", "ile"}


def topics(text):
    """Konu metnini karşılaştırılabilir anahtarlara çevirir: 'Toplu konut' ve 'Konut ve bağlam' → {'konut'}."""
    words = str(text or "").replace("İ", "i").replace("I", "ı").lower().translate(str.maketrans("ıüğşöçâî", "iugsocai"))
    words = "".join(ch if ch.isalnum() else " " for ch in words).split()
    out = set()
    for w in words:
        family = next((key for key, names in TOPIC_FAMILIES.items()
                       if w in names or (len(key) > 3 and w.startswith(key))), None)
        if family:
            out.add(family)
        elif len(w) > 3 and w not in TOPIC_COMMON:
            out.add(w)
    return out


def recommend(n, low=10, target=11, high=12):
    if not 1 <= low <= target <= high:
        raise ValueError("Minimum, hedef ve maksimum kapasiteyi artan sırada girin.")
    if not n:
        return 0
    least = (n + high - 1) // high
    return min(range(least, max(least, n // low) + 1), key=lambda k: abs(Fraction(n, k) - target))


def size_pattern(n, k):
    return [n // k + (i < n % k) for i in range(k)]


def weight(group):
    # Özel hedef yoksa gerçek üst sınır, ortak grupların da orantılı payını belirler.
    return group["weight"] if group.get("weight") else group["max"]


def overlap(row, group):
    return set(group["teachers"]).intersection(row["past"])


def risk(row, group):
    seen = overlap(row, group)
    return (len(seen), len(seen.intersection(row["failed"])) + len(seen.intersection(row["last"])),
            sum(row["past"].count(uid) for uid in seen))


def topic_clash(row, group):
    """Grubun konusu öğrencinin son dönem konusuyla aynıysa 2, daha eski bir konuyla aynıysa 1, değilse 0."""
    wanted = topics(group.get("topic"))
    if not wanted:
        return 0
    if wanted & set(row.get("last_topics") or ()):
        return 2
    return int(bool(wanted & set(row.get("topics") or ())))


class Network:
    """Birim kapasiteli artık ağ. Ters kenarlar, önceki atamaları da yeniden değerlendirebilir."""
    def __init__(self):
        self.graph = []

    def node(self):
        self.graph.append([])
        return len(self.graph) - 1

    def edge(self, a, b, cost):
        x = [b, cost, 1, len(self.graph[b])]
        y = [a, -cost, 0, len(self.graph[a])]
        self.graph[a].append(x)
        self.graph[b].append(y)
        return x

    def flow(self, src, sink, units):
        g = self.graph
        prices = [0] * len(g)
        for _ in range(units):
            dist, prev = [None] * len(g), [None] * len(g)
            dist[src] = 0
            q = [(0, src)]
            while q:
                value, u = heapq.heappop(q)
                if value != dist[u]:
                    continue
                for e in g[u]:
                    v, cost, available, _ = e
                    if available:
                        d = value + cost + prices[u] - prices[v]
                        if dist[v] is None or d < dist[v]:
                            dist[v], prev[v] = d, (u, e)
                            heapq.heappush(q, (d, v))
            if prev[sink] is None:
                raise ValueError("Uygun kapasite bulunamadı. Sabitleri ve yürütücüleri kontrol edin.")
            for i, diff in enumerate(dist):
                if diff is not None:
                    prices[i] += diff
            v = sink
            while v != src:
                u, edge = prev[v]
                edge[2] = 0
                g[v][edge[3]][2] = 1
                v = u


def distribute(rows, groups, seed):
    """Bir stüdyoda sabitler dışındaki atamaları yeniden hesaplar. Aşırı talep boş atama olarak görünür."""
    by = {g["code"]: g for g in groups}
    pinned = defaultdict(list)
    free = []
    for r in rows:
        if r.get("pin"):
            if r["group"] not in by:
                raise ValueError(f"{r['number']} için sabitlenen grup yok. Önce sabitlemeyi kaldırın.")
            pinned[r["group"]].append(r)
        else:
            free.append(r)
            r["group"] = ""
    if any(len(pinned[c]) > by[c]["max"] for c in by):
        raise ValueError("Sabit öğrenciler kapasiteyi aşıyor. Kapasiteyi artırın veya sabitlemeyi kaldırın.")
    rng = random.Random(seed)
    rng.shuffle(free)
    net = Network()
    src, sink = net.node(), net.node()
    n = len(rows)
    graph = {}
    edges = [[] for _ in free]
    # Her seviyenin maliyeti bir alt seviyenin bütün olası değişimlerinden büyüktür.
    scale = 10**6
    base = (2 * n * n + 1) * scale + 1
    seen_bound = 1 + sum(len(r["past"]) for r in rows)
    priority = base ** 3
    def slots(u, v, start, count, mult, size):
        for k in range(start, start + count):
            net.edge(u, v, ((2 * k + 1) * scale // size) * mult)

    categories = Counter((r["repeat"], r["grade"]) for r in free)
    for code, group in by.items():
        fixed = pinned[code]
        room = min(len(free), group["max"] - len(fixed))
        if not room:
            continue
        node = net.node()
        size = weight(group)
        slots(node, sink, len(fixed), room, base ** 2, size)
        bucket = {}
        graph[code] = bucket
        for repeat in (False, True):
            section = net.node()
            fixed_grades = Counter(r["grade"] for r in fixed if r["repeat"] == repeat)
            slots(section, node, sum(fixed_grades.values()), room, base if repeat else 0, size)
            for key, amount in categories.items():
                if key[0] == repeat:
                    bucket[key] = net.node()
                    slots(bucket[key], section, fixed_grades[key[1]], min(room, amount), 1, size)
    for i, r in enumerate(free):
        u = net.node()
        net.edge(src, u, 0)
        for c, bucket in graph.items():
            a, b, f = risk(r, by[c])
            # Konu tekrarı, hoca tekrarından sonra ve sayı/not dengesinden önce gelir.
            cost = (((a * (2 * seen_bound + 1) + b) * seen_bound + f) * (2 * n + 1) + topic_clash(r, by[c])) * priority
            e = net.edge(u, bucket[r["repeat"], r["grade"]], cost)
            edges[i].append((c, e))
    net.flow(src, sink, min(len(free), sum(g["max"] for g in groups) - sum(map(len, pinned.values()))))
    for row, links in zip(free, edges):
        row["group"] = next((c for c, e in links if not e[2]), "")
    improve(rows, by)


def team_cost(rows, teachers):
    """Bir yürütücü takımının bir gruptaki öğrencilerle karşılaşma maliyeti: risk() bileşenlerinin toplamı."""
    total = [0, 0, 0]
    for r in rows:
        for i, x in enumerate(risk(r, {"teachers": teachers})):
            total[i] += x
    return tuple(total)


def match_teachers(rows, groups):
    """Dağıtılmış gruplardaki yürütücü takımlarını, öğrencilerin eski hocalarıyla en az karşılaşacağı gruplara taşır.
    Öğrenciler, grup kodları ve kapasiteler yerinde kalır. Yalnız aynı sayıda yürütücüsü olan takımlar yer
    değiştirir; böylece ortak grubun kapasitesi tek yürütücülü bir gruba geçmez. Maliyet eşitse mevcut yer korunur.
    Dönüş: [(grup kodu, eski takım, yeni takım)]."""
    members = defaultdict(list)
    for r in rows:
        if r["group"]:
            members[r["group"]].append(r)
    classes = defaultdict(list)
    for g in groups:
        if g["teachers"]:
            classes[len(g["teachers"])].append(g)
    moves = []
    for same in classes.values():
        if len(same) < 2:
            continue
        teams = [list(g["teachers"]) for g in same]
        costs = [[team_cost(members[g["code"]], t) for t in teams] for g in same]
        base = 1 + max(max(c) for line in costs for c in line) * len(same)
        n = len(same)
        net = Network()
        src, sink = net.node(), net.node()
        team_nodes = [net.node() for _ in teams]
        group_nodes = [net.node() for _ in same]
        links = []
        for j, node in enumerate(team_nodes):
            net.edge(src, node, 0)
        for i, node in enumerate(group_nodes):
            net.edge(node, sink, 0)
            for j, team in enumerate(teams):
                a, b, f = costs[i][j]
                # Sözlük sırası: önce karşılaşan öğrenci, sonra başarısız/son dönem, sonra tekrar sayısı.
                cost = ((a * base + b) * base + f) * (n + 1) + (i != j)
                links.append((i, j, net.edge(team_nodes[j], node, cost)))
        net.flow(src, sink, n)
        chosen = {i: j for i, j, e in links if not e[2]}
        for i, g in enumerate(same):
            team = teams[chosen[i]]
            if team != g["teachers"]:
                moves.append((g["code"], list(g["teachers"]), team))
        for i, g in enumerate(same):
            g["teachers"] = teams[chosen[i]]
    return moves


def improve(rows, by):
    """Boyutları, yürütücü ve konu maliyetini koruyarak tekrar, harf (ya da not bandı), cinsiyet ve puan
    dağılımını iyileştir."""
    free = [r for r in rows if not r.get("pin") and r["group"]]
    if len(by) < 2 or len(free) < 2:
        return
    costs = {(r["sid"], c): (*risk(r, g), topic_clash(r, g)) for r in free for c, g in by.items()}
    known = [r["score"] for r in rows if r["score"] is not None and r["group"]]
    avg = sum(known) / len(known) if known else 0
    def features(r):
        x = r["score"]
        return (int(r["repeat"]), int(r["fails"] > 1), r["grade"], x - avg if x is not None else 0,
                int(x is not None), r.get("gender") or "")

    stats = {c: [0, 0, Counter(), 0., 0, Counter()] for c in by}
    def adjust(st, f, sign):
        for k in (0, 1, 3, 4):
            st[k] += f[k] * sign
        st[2][f[2]] += sign
        st[5][f[5]] += sign
    for r in rows:
        if r["group"]:
            adjust(stats[r["group"]], features(r), 1)
    data = [features(r) for r in free]
    if len(set(data)) == 1:
        return
    weights = {c: weight(g) for c, g in by.items()}
    for _ in range(8):
        changed = False
        for i, left in enumerate(free):
            a = left["group"]
            s, x, wa = stats[a], data[i], weights[a]
            best, partner = (0, 0, 0, -1e-8), None
            for j in range(i + 1, len(free)):
                right = free[j]
                b = right["group"]
                if a == b or x == data[j]:
                    continue
                l, r = left["sid"], right["sid"]
                if costs[l, a] + costs[r, b] != costs[l, b] + costs[r, a]:
                    # Değişen kişilerdeki risklerin toplamı aynı kalabilir.
                    old1, old2, new1, new2 = costs[l, a], costs[r, b], costs[l, b], costs[r, a]
                    if any(old1[k] + old2[k] != new1[k] + new2[k] for k in (0, 1, 2, 3)):
                        continue
                t, y, wb = stats[b], data[j], weights[b]
                delta = [(2 * s[k] * (y[k]-x[k]) + (y[k]-x[k])**2) * wb +
                         (2 * t[k] * (x[k]-y[k]) + (y[k]-x[k])**2) * wa for k in (0, 1)]
                g, h = x[2], y[2]
                letter = ((s[2][h]-s[2][g]+1) * wb + (t[2][g]-t[2][h]+1) * wa) if g != h else 0
                g, h = x[5], y[5]  # cinsiyet dengesi harf/not bandı dengesiyle eşit ağırlıkta
                if g != h:
                    letter += (s[5][h]-s[5][g]+1) * wb + (t[5][g]-t[5][h]+1) * wa
                diff, count = y[3] - x[3], y[4] - x[4]
                numeric = ((s[3]+diff)**2 / max(1, s[4]+count) + (t[3]-diff)**2 / max(1, t[4]-count)
                           - s[3]**2 / max(1,s[4]) - t[3]**2 / max(1,t[4]))
                score = (delta[0], delta[1], letter, numeric)
                if score < best:
                    best, partner = score, j
            if partner is not None:
                right = free[partner]
                b, y = right["group"], data[partner]
                adjust(s, x, -1)
                adjust(s, y, 1)
                adjust(stats[b], y, -1)
                adjust(stats[b], x, 1)
                left["group"], right["group"] = b, a
                changed = True
        if not changed:
            break
