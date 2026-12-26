"""DockMon restart entities."""
from __future__ import annotations

from functools import partial

from homeassistant.components.button import ButtonEntity, ButtonDeviceClass
from homeassistant.exceptions import HomeAssistantError
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import DockmonCoordinator
from .entity import DockmonContainerEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: DockmonCoordinator = hass.data[DOMAIN][entry.entry_id]
    known_keys: set[str] = set()

    @callback
    def _add_new_entities() -> None:
        new = [
            RestartButton(coordinator, c)
            for key, c in coordinator.data["containers_by_key"].items()
            if key not in known_keys
        ]
        if not new:
            return
        known_keys.update(e.key for e in new)
        for entity in new:
            entity.async_on_remove(partial(known_keys.discard, entity.key))
        async_add_entities(new)

    _add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_add_new_entities))


class RestartButton(DockmonContainerEntity, ButtonEntity):
    _attr_name = "Restart"
    _attr_device_class = ButtonDeviceClass.RESTART

    def __init__(self, coordinator, container):
        super().__init__(coordinator, container)
        self._attr_unique_id = f"{DOMAIN}_{self.key}_restart"

    async def async_press(self):
        if not self.available or self.key in self.coordinator.monitor.busy:
            raise HomeAssistantError("Container unavailable or busy")
        busy = self.coordinator.monitor.busy
        busy.add(self.key)
        try:
            await self.coordinator.async_container_action(self._host_id, self._container_id, "restart")
            await self.coordinator.async_request_refresh()
        finally:
            busy.discard(self.key)
