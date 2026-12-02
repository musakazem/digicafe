"""Context processor for the bell in the header: the signed-in student's notifications."""
from notifications.services import sync_student_notifications, tray
from users.models import StudentProfile, User


def notification_tray(request):
    user = getattr(request, 'user', None)
    if not (user and user.is_authenticated and user.role == User.Role.STUDENT):
        return {}
    try:
        student = user.student_profile
    except StudentProfile.DoesNotExist:
        return {}
    sync_student_notifications(student)
    notifications, unread = tray(user)
    return {'show_notification_tray': True, 'notifications': notifications, 'unread_notifications': unread}
