from django.contrib import admin

from .models import DonationClaim, DonationMenu, DonationMenuItem


class DonationMenuItemInline(admin.TabularInline):
    model = DonationMenuItem
    extra = 0


@admin.register(DonationMenu)
class DonationMenuAdmin(admin.ModelAdmin):
    list_display = ('date', 'is_published', 'created_by')
    list_filter = ('is_published',)
    inlines = [DonationMenuItemInline]


@admin.register(DonationClaim)
class DonationClaimAdmin(admin.ModelAdmin):
    list_display = ('claim_date', 'organization', 'donation_menu_item', 'quantity', 'status', 'pickup_code')
    list_filter = ('status', 'claim_date')
    readonly_fields = ('created_at', 'updated_at', 'picked_up_at', 'picked_up_by')
