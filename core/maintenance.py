from maintenance_mode.backends import AbstractStateBackend
from waffle import get_waffle_switch_model, switch_is_active

MAINTENANCE_SWITCH = "MAINTENANCE_MODE"


class WaffleSwitchBackend(AbstractStateBackend):
    """Drive the maintenance mode with a waffle switch, editable in the admin."""

    def get_value(self):
        return switch_is_active(MAINTENANCE_SWITCH)

    def set_value(self, value):
        get_waffle_switch_model().objects.update_or_create(name=MAINTENANCE_SWITCH, defaults={"active": value})
