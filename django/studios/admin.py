from django.contrib import admin

from .models import Course, Student

admin.site.site_header = "MODULUS yönetimi"


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("studio", "term", "coordinator", "closed")
    list_filter = ("closed", "term")
    search_fields = ("studio", "term")

    def has_delete_permission(self, request, obj=None):
        # Akademik kayıt ve sürüm kontrolleri yalnızca stüdyo yönetimindeki silme formunda yapılır.
        return False

    def save_model(self, request, obj, form, change):
        if change:
            # Açık kalan bir yönetim formu Karne sürümünü veya kesinleştirmeyi geri alamaz.
            obj.save(update_fields=["coordinator", "closed"])
        else:
            super().save_model(request, obj, form, change)

    def get_readonly_fields(self, request, obj=None):
        return ("term", "studio") if obj else ()


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    search_fields = ("number", "name")
    list_display = ("number", "name", "user")
    autocomplete_fields = ("user",)
