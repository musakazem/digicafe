from django.urls import path

from . import org_views, student_views, views

app_name = 'web'

urlpatterns = [
    path('', views.home, name='home'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('theme/', views.set_theme, name='set-theme'),
    path('student/login/', student_views.student_login, name='student-login'),
    path('student/', student_views.student_menu, name='student-menu'),
    path('student/reserve/', student_views.reserve, name='reserve'),
    path('student/reservations/', student_views.student_reservations, name='student-reservations'),
    path('student/reservations/<int:pk>/cancel/', student_views.cancel, name='cancel-reservation'),
    path('student/reservations/<int:pk>/pay/', student_views.pay, name='pay-reservation'),
    path('student/notifications/<int:pk>/open/', student_views.open_notification, name='open-notification'),
    path('student/notifications/read-all/', student_views.read_all_notifications, name='read-all-notifications'),
    path('student/profile/', student_views.student_profile, name='student-profile'),
    path('student/payments/bkash/callback/', student_views.bkash_callback, name='bkash-callback'),
    path('org/', org_views.org_menu, name='org-menu'),
    path('org/claim/', org_views.claim, name='org-claim'),
    path('org/claims/', org_views.org_claims, name='org-claims'),
    path('org/claims/<int:pk>/cancel/', org_views.cancel, name='org-cancel-claim'),
    path('admin/', views.admin_home, name='admin-home'),
    path('admin/menu/add/', views.add_item, name='add-item'),
    path('admin/dishes/', views.admin_dishes, name='admin-dishes'),
    path('admin/dishes/<int:pk>/calories/', views.edit_dish_calories, name='edit-dish-calories'),
    path('admin/donations/', views.admin_donations, name='admin-donations'),
    path('admin/donations/add/', views.add_donation_item, name='add-donation-item'),
    path('admin/donations/items/<int:pk>/remove/', views.remove_donation_item, name='remove-donation-item'),
    path('admin/donations/<int:pk>/publish/', views.publish_donations, name='publish-donations'),
    path('admin/users/', views.admin_users, name='admin-users'),
    path('admin/accounts/', views.admin_accounts, name='admin-accounts'),
    path('admin/pickup/', views.admin_pickup, name='admin-pickup'),
    path('admin/menu/items/<int:pk>/remove/', views.remove_item, name='remove-item'),
    path('admin/menu/<int:pk>/publish/', views.publish_menu, name='publish-menu'),
    path('admin/dev/reset-demo/', views.reset_demo_data, name='reset-demo'),
]
