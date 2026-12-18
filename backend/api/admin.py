from django.contrib import admin

from .models import Session


@admin.register(Session)
class SessionAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "status", "overall_score", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("user__username", "user__email", "user__first_name")
    readonly_fields = ("created_at",)
    ordering = ("-created_at", "-id")
