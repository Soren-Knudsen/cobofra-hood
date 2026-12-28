"""The hood's fan."""

from math import ceil
from typing import Any, override

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util.percentage import percentage_to_ranged_value, ranged_value_to_percentage

from . import CobofraConfigEntry
from .entity import CobofraEntity
from .protocol import SPEEDS

PARALLEL_UPDATES = 0

_RANGE = (1, SPEEDS)
# The physical remote also starts the fan at speed 2.
_FIRST_SPEED = 2


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CobofraConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the fan."""
    async_add_entities([CobofraFan(entry)])


class CobofraFan(CobofraEntity, FanEntity):
    """A fan with four speeds."""

    _attr_speed_count = SPEEDS
    _attr_supported_features = (
        FanEntityFeature.SET_SPEED | FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF
    )

    def __init__(self, entry: CobofraConfigEntry) -> None:
        """Start without a remembered speed."""
        super().__init__(entry, "fan")
        self._last_speed = _FIRST_SPEED

    @property
    @override
    def percentage(self) -> int | None:
        """Return the speed as Home Assistant's percentage."""
        if (state := self.hood.state) is None:
            return None
        if state.speed == 0:
            return 0
        self._last_speed = state.speed
        return ranged_value_to_percentage(_RANGE, state.speed)

    @override
    async def async_set_percentage(self, percentage: int) -> None:
        """Set the speed that matches the percentage."""
        speed = 0
        if percentage > 0:
            # Whole speeds only: 1-25 % is speed 1, 26-50 % is speed 2, and so on.
            speed = ceil(percentage_to_ranged_value(_RANGE, percentage))
        await self._run(self.hood.set_speed(speed))

    @override
    async def async_turn_on(
        self, percentage: int | None = None, preset_mode: str | None = None, **kwargs: Any
    ) -> None:
        """Turn on at the given speed, or at the last one used."""
        if percentage is not None:
            await self.async_set_percentage(percentage)
        else:
            await self._run(self.hood.set_speed(self._last_speed))

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop the fan."""
        await self._run(self.hood.set_speed(0))
