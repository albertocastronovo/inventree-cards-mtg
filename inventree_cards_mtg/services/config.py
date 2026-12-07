"""Access to the plugin instance and its settings from service code."""

from typing import Any, Optional

from ..constants import SLUG


def get_plugin():
    """Return the (registered) plugin instance, or None."""
    from plugin import registry

    try:
        return registry.get_plugin(SLUG, active=None)
    except TypeError:
        # Older signature without the 'active' argument
        return registry.get_plugin(SLUG)


def get_setting(key: str, default: Any = None) -> Any:
    """Return a plugin setting value (or the default if the plugin is unavailable)."""
    plugin = get_plugin()

    if plugin is None:
        return default

    value = plugin.get_setting(key, backup_value=default)
    return default if value in (None, '') else value


def set_setting(key: str, value: Any, user=None):
    """Store a plugin setting value."""
    plugin = get_plugin()

    if plugin is not None:
        plugin.set_setting(key, value, user=user)


def get_bool(key: str, default: bool = False) -> bool:
    """Return a boolean plugin setting."""
    from InvenTree.helpers import str2bool

    value = get_setting(key, default)
    return value if isinstance(value, bool) else str2bool(value)


def to_pk(value) -> Optional[int]:
    """Parse a primary key, returning None if invalid."""
    try:
        pk = int(value)
    except (TypeError, ValueError):
        return None

    return pk if pk > 0 else None


def get_model_setting(key: str, model):
    """Return the model instance referenced by a model setting, or None."""
    pk = to_pk(get_setting(key))

    if pk is None:
        return None

    return model.objects.filter(pk=pk).first()
