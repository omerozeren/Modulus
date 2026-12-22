from django import template

register = template.Library()


@register.inclusion_tag("studios/course_tabs.html", takes_context=True)
def course_tabs(context, course):
    """Flask ders sekmeleri: kişinin açabileceği ekranlar (yetkiyi ekranın kendisi yine denetler)."""
    request = context["request"]
    user = request.user
    return {"course": course, "here": request.resolver_match.url_name, "published": bool(course.published_at),
            "manage": user.is_superuser or user.pk == course.coordinator_id,
            "teaches": bool(course.published_at) and course.groups.filter(teachers=user).exists(),
            "karne": user.has_perm("studios.manage_karne")}
