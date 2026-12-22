from pathlib import Path
from tempfile import TemporaryDirectory

from user_management.settings import *


_test_directory = TemporaryDirectory(prefix="django-attendance-")
_database_directory = Path(_test_directory.name)
# Django must close the startup connection before opening the test database.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": _database_directory / "startup.sqlite3",
        "TEST": {"NAME": _database_directory / "test.sqlite3"},
    }
}

# The legacy users history creates PhoneBook twice on a fresh database.
# Sync those apps from current models while running the attendance migration normally.
MIGRATION_MODULES = dict.fromkeys(("users", "FoodPrice", "StoneFlow", "menu", "order_flow", "utils"))

# Legacy admin discovery imports forms that query users_jobs before test DB setup.
INSTALLED_APPS = [
    "django.contrib.admin.apps.SimpleAdminConfig" if app == "django.contrib.admin" else app
    for app in INSTALLED_APPS
]
