from django.contrib import admin

from .models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ['title', 'user', 'kind', 'created_at', 'read_at']
    list_filter = ['kind', 'created_at']
    search_fields = ['title', 'user__full_name', 'user__student_profile__student_id']
    raw_id_fields = ['user']
