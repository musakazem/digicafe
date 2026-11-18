from django.contrib import admin

from .models import Reservation


@admin.register(Reservation)
class ReservationAdmin(admin.ModelAdmin):
    list_display = ['reservation_date', 'student', 'daily_menu_item', 'quantity', 'total_amount', 'status']
    list_filter = ['status', 'reservation_date']
    search_fields = ['student__student_id', 'student__user__email', 'student__user__full_name']
    date_hierarchy = 'reservation_date'
    raw_id_fields = ['student', 'daily_menu_item']
    readonly_fields = ['created_at', 'updated_at']
