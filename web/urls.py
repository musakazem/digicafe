from django.urls import path

from . import views

app_name = 'web'

urlpatterns = [
    path('', views.home, name='home'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('theme/', views.set_theme, name='set-theme'),
    path('admin/', views.admin_home, name='admin-home'),
    path('admin/menu/add/', views.add_item, name='add-item'),
    path('admin/menu/items/<int:pk>/remove/', views.remove_item, name='remove-item'),
    path('admin/menu/<int:pk>/publish/', views.publish_menu, name='publish-menu'),
    path('admin/dev/reset-demo/', views.reset_demo_data, name='reset-demo'),
]
