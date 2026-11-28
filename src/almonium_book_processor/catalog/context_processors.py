"""What every staff page's top bar shows."""


def sync_indicator(request):
    """The sync's state beside the navigation (catalog/sync.py), for staff only."""

    user = getattr(request, "user", None)
    if not user or not user.is_authenticated or not user.is_staff:
        return {}
    from almonium_book_processor.catalog.sync import indicator

    try:
        return {"sync_indicator": indicator()}
    except Exception:  # noqa: BLE001 - a top bar never breaks the page under it
        return {}
