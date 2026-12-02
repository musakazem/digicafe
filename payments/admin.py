from django.contrib import admin

from .models import Payment


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ['invoice_number', 'reservation', 'amount', 'status', 'trx_id', 'created_at']
    list_filter = ['status', 'provider', 'created_at']
    search_fields = ['invoice_number', 'payment_id', 'trx_id', 'reservation__student__student_id']
    date_hierarchy = 'created_at'
    raw_id_fields = ['reservation']
    # Gateway records: change them through the services, not by hand.
    readonly_fields = [
        'provider', 'amount', 'invoice_number', 'payment_id', 'trx_id', 'customer_msisdn',
        'refund_trx_id', 'status_message', 'created_at', 'updated_at', 'completed_at',
    ]
