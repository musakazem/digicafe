from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import AdminProfile, EnrolledStudent, OrganizationProfile, StudentProfile, User


class AdminProfileInline(admin.StackedInline):
    model = AdminProfile
    can_delete = False
    extra = 0


class StudentProfileInline(admin.StackedInline):
    model = StudentProfile
    can_delete = False
    extra = 0


class OrganizationProfileInline(admin.StackedInline):
    model = OrganizationProfile
    can_delete = False
    extra = 0


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ['email']
    list_display = ['email', 'full_name', 'role', 'is_active', 'created_at']
    list_filter = ['role', 'is_active', 'is_staff']
    search_fields = ['email', 'full_name']
    readonly_fields = ['created_at', 'updated_at', 'last_login']
    inlines = [AdminProfileInline, StudentProfileInline, OrganizationProfileInline]
    fieldsets = [
        (None, {'fields': ['email', 'password']}),
        ('Profile', {'fields': ['full_name', 'role']}),
        ('Permissions', {'fields': ['is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions']}),
        ('Dates', {'fields': ['last_login', 'created_at', 'updated_at']}),
    ]
    add_fieldsets = [
        (None, {'classes': ['wide'], 'fields': ['email', 'full_name', 'role', 'password1', 'password2']}),
    ]


@admin.register(EnrolledStudent)
class EnrolledStudentAdmin(admin.ModelAdmin):
    list_display = ['student_id', 'full_name', 'department', 'enrolment_year', 'enrolment_semester', 'has_account']
    search_fields = ['student_id', 'full_name']
    readonly_fields = ['created_at']

    @admin.display(boolean=True, description='Account set up')
    def has_account(self, obj):
        return obj.has_account
