from django import template

register = template.Library()


@register.filter
def n1(v, signed=""):
    """Flask analysis.html n1 makrosu: tek ondalık, virgüllü; signed ile işaretli."""
    if v is None:
        return "—"
    return (f"{v:+.1f}" if signed else f"{v:.1f}").replace(".", ",")


@register.filter
def n2(v, signed=""):
    return "—" if v is None else (f"{v:+.2f}" if signed else f"{v:.2f}").replace(".", ",")


@register.filter
def bar_width(v):
    return min(abs(v) * 25, 50)
