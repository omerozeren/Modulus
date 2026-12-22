"""Sunucuda üretilen sade SVG grafikleri (v0.9). Betik ya da dış kütüphane gerekmez; yazdırılabilir.
Her grafiğin yanında aynı veriler tabloyla da verilir (erişilebilirlik)."""
from __future__ import annotations

from markupsafe import Markup, escape

INK, MUTED, LINE = "#16181D", "#5B5F68", "#D5D1C6"
SERIES = ["#1E3A8A", "#B8430E", "#1F6B45", "#6B4E0A"]
FILL = {"yesil": "#2E8B57", "sari": "#C9A227", "turuncu": "#D9731F", "kirmizi": "#B3261E", "yetersiz": "#A9A59B"}


def _num(v: float) -> str:
    return f"{v:+.1f}".replace(".", ",").replace("+0,0", "0").replace("-0,0", "0")


def diverging(items: list[dict], title: str, unit: str = "puan") -> Markup:
    """Sıfır çizgisinin iki yanına yatay çubuklar. items: [{"label", "value", "color", "note"}]."""
    rows = [it for it in items]
    if not rows:
        return Markup("")
    vmax = max([abs(it["value"]) for it in rows if it["value"] is not None] + [10])
    vmax = (int(vmax / 5) + 1) * 5
    w, left, right, bar_h, gap = 760, 230, 60, 18, 10
    h = 40 + len(rows) * (bar_h + gap) + 24
    mid = left + (w - left - right) / 2
    scale = (w - left - right) / 2 / vmax
    out = [f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="{escape(title)}" '
           f'xmlns="http://www.w3.org/2000/svg" font-family="Inter,system-ui,sans-serif" font-size="12">',
           f'<title>{escape(title)}</title>']
    for t in range(-vmax, vmax + 1, max(5, vmax // 3 // 5 * 5 or 5)):
        x = mid + t * scale
        out.append(f'<line x1="{x:.1f}" y1="28" x2="{x:.1f}" y2="{h - 22}" stroke="{LINE}" stroke-width="1"/>')
        out.append(f'<text x="{x:.1f}" y="{h - 6}" text-anchor="middle" fill="{MUTED}">{_num(t) if t else "0"}</text>')
    out.append(f'<line x1="{mid:.1f}" y1="24" x2="{mid:.1f}" y2="{h - 22}" stroke="{INK}" stroke-width="1.5"/>')
    out.append(f'<text x="{left}" y="16" fill="{MUTED}">← bağımsız jüri daha yüksek</text>'
               f'<text x="{w - right}" y="16" text-anchor="end" fill="{MUTED}">fiziksel jüri daha yüksek →</text>')
    y = 34
    for it in rows:
        out.append(f'<text x="{left - 10}" y="{y + 13}" text-anchor="end" fill="{INK}">{escape(it["label"][:34])}</text>')
        if it["value"] is None or it["color"] == "yetersiz":
            out.append(f'<text x="{mid + 6:.1f}" y="{y + 13}" fill="{MUTED}">{escape(it.get("note") or "Yetersiz veri")}</text>')
        else:
            v = it["value"]
            x0, bw = (mid, v * scale) if v >= 0 else (mid + v * scale, -v * scale)
            out.append(f'<rect x="{x0:.1f}" y="{y}" width="{max(bw, 1.5):.1f}" height="{bar_h}" rx="2" '
                       f'fill="{FILL[it["color"]]}"/>')
            tx, anchor = (x0 + bw + 6, "start") if v >= 0 else (x0 - 6, "end")
            out.append(f'<text x="{tx:.1f}" y="{y + 13}" text-anchor="{anchor}" fill="{INK}" font-weight="600">'
                       f'{_num(v)}</text>')
        y += bar_h + gap
    out.append("</svg>")
    return Markup("".join(out))


def lines(xlabels: list[str], series: list[dict], title: str, ymin: float, ymax: float, step: float,
          zero: bool = False, fmt=None) -> Markup:
    """Çizgi grafiği. series: [{"name", "values": [float|None], "dash": bool}]. Eksik değer çizgiyi böler."""
    if not xlabels:
        return Markup("")
    fmt = fmt or (lambda v: f"{v:g}".replace(".", ","))
    w, h, left, right, top, bottom = 760, 300, 54, 20, 34, 62
    pw, ph = w - left - right, h - top - bottom
    n = len(xlabels)
    xs = [left + (pw * (i + 0.5) / n) for i in range(n)]
    ys = lambda v: top + ph - (v - ymin) / (ymax - ymin) * ph
    out = [f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="{escape(title)}" '
           f'xmlns="http://www.w3.org/2000/svg" font-family="Inter,system-ui,sans-serif" font-size="12">',
           f'<title>{escape(title)}</title>']
    t = ymin
    while t <= ymax + 1e-9:
        y = ys(t)
        strong = zero and abs(t) < 1e-9
        out.append(f'<line x1="{left}" y1="{y:.1f}" x2="{w - right}" y2="{y:.1f}" stroke="{INK if strong else LINE}" '
                   f'stroke-width="{1.5 if strong else 1}"/>')
        out.append(f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" fill="{MUTED}">{fmt(t)}</text>')
        t += step
    for x, lab in zip(xs, xlabels):
        parts = lab.split("\n")
        for k, p in enumerate(parts):
            out.append(f'<text x="{x:.1f}" y="{h - bottom + 18 + 14 * k}" text-anchor="middle" fill="{INK}">'
                       f'{escape(p[:22])}</text>')
    lx = left
    for si, s in enumerate(series):
        col = s.get("color") or SERIES[si % len(SERIES)]
        dash = ' stroke-dasharray="6 4"' if s.get("dash") else ""
        seg = []
        for x, v in zip(xs, s["values"]):
            if v is None:
                if len(seg) > 1:
                    out.append(f'<polyline points="{" ".join(seg)}" fill="none" stroke="{col}" stroke-width="2.2"{dash}/>')
                seg = []
                continue
            seg.append(f"{x:.1f},{ys(max(ymin, min(ymax, v))):.1f}")
        if len(seg) > 1:
            out.append(f'<polyline points="{" ".join(seg)}" fill="none" stroke="{col}" stroke-width="2.2"{dash}/>')
        for x, v in zip(xs, s["values"]):
            if v is not None:
                y = ys(max(ymin, min(ymax, v)))
                out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="#fff" stroke="{col}" stroke-width="2"/>'
                           f'<text x="{x:.1f}" y="{y - 9:.1f}" text-anchor="middle" fill="{col}" '
                           f'font-weight="600">{fmt(round(v, 2))}</text>')
        out.append(f'<line x1="{lx}" y1="14" x2="{lx + 22}" y2="14" stroke="{col}" stroke-width="2.2"{dash}/>'
                   f'<text x="{lx + 28}" y="18" fill="{INK}">{escape(s["name"])}</text>')
        lx += 40 + 7 * len(s["name"])
    out.append("</svg>")
    return Markup("".join(out))
