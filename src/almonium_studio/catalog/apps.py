from django.apps import AppConfig


class CatalogConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "almonium_studio.catalog"
    verbose_name = "Book processing"

    def ready(self) -> None:
        from almonium_studio.processing import checks  # noqa: F401
