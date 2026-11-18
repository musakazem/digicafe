"""Light / dark / system theme choice, kept in a cookie so the server renders the right theme
on the first paint (no flash of the wrong colours)."""

THEME_COOKIE = 'digicafe_theme'
THEMES = ('light', 'dark', 'system')
DEFAULT_THEME = 'system'
COOKIE_MAX_AGE = 60 * 60 * 24 * 365  # a year


def theme_from_request(request) -> str:
    value = request.COOKIES.get(THEME_COOKIE)
    return value if value in THEMES else DEFAULT_THEME


def theme(request):
    """Context processor: `theme` is light, dark or system."""
    return {'theme': theme_from_request(request)}
