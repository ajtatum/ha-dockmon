"""DockMon image update entities."""
from __future__ import annotations

from functools import partial

from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.exceptions import HomeAssistantError
from .logic import versions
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
            ImageUpdate(coordinator, c)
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


class ImageUpdate(DockmonContainerEntity, UpdateEntity):
    _attr_name = "Image update"
    _attr_supported_features = UpdateEntityFeature.INSTALL

    def __init__(self, coordinator, container):
        super().__init__(coordinator, container)
        self._attr_unique_id = f"{DOMAIN}_{self.key}_image_update"

    @property
    def status(self):
        cid, result = self.coordinator.monitor.status.get(self.key, (None, {}))
        return result if cid == self._container_id else {}

    @property
    def installed_version(self):
        return versions(self.status)[0]

    @property
    def latest_version(self):
        return versions(self.status)[1]

    def version_is_newer(self, latest_version, installed_version):
        return latest_version != installed_version

    @property
    def available(self):
        return super().available and self.installed_version is not None

    @property
    def release_url(self):
        return self.status.get("changelog_url")

    @property
    def extra_state_attributes(self):
        return {k: self.status.get(k) for k in (
            "current_image", "latest_image", "current_digest", "latest_digest",
            "auto_update_enabled", "last_checked_at", "update_policy", "is_compose_container")}

    async def async_install(self, version, backup, **kwargs):
        monitor = self.coordinator.monitor
        if version or backup:
            raise HomeAssistantError("Only the latest update without backup is supported")
        if not self.available or self.key in monitor.busy:
            raise HomeAssistantError("Container unavailable or busy")
        monitor.busy.add(self.key)
        try:
            cid = self._container_id
            target = self.latest_version
            await monitor.refresh_one(self.key, self._container)
            if (cid != self._container_id or not self.available or
                    not self.status.get("update_available") or target != self.latest_version):
                raise HomeAssistantError("Update changed or unavailable. Check DockMon.")
            await self.coordinator.async_container_action(self._host_id, cid, "execute-update")
            monitor.status.pop(self.key, None)
            monitor.previous[self.key] = False
            await self.coordinator.async_refresh()
            if self._container:
                await monitor.refresh_one(self.key, self._container)
        finally:
            monitor.busy.discard(self.key)
