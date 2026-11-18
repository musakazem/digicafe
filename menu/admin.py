from django.contrib import admin

from .models import DailyMenu, DailyMenuItem, MenuItem


@admin.register(MenuItem)
class MenuItemAdmin(admin.ModelAdmin):
    list_display = ['name', 'category', 'price', 'is_available']
    list_filter = ['category', 'is_available']
    search_fields = ['name']


class DailyMenuItemInline(admin.TabularInline):
    model = DailyMenuItem
    extra = 0
    autocomplete_fields = ['menu_item']


@admin.register(DailyMenu)
class DailyMenuAdmin(admin.ModelAdmin):
    list_display = ['date', 'meal_type', 'is_published']
    list_filter = ['meal_type', 'is_published']
    date_hierarchy = 'date'
    inlines = [DailyMenuItemInline]
