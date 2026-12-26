"""DockMon image update entities."""
from __future__ import annotations

from functools import partial

from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.exceptions import HomeAssistantError
from .logic import candidate, update_policy, versions
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_ALLOW_WARNINGS, DOMAIN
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
    _attr_supported_features = (
        UpdateEntityFeature.INSTALL | UpdateEntityFeature.RELEASE_NOTES | UpdateEntityFeature.PROGRESS
    )

    def __init__(self, coordinator, container):
        super().__init__(coordinator, container)
        self._attr_unique_id = f"{DOMAIN}_{self.key}_image_update"

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        entities = self.coordinator.monitor.image_entities
        entities[self.key] = self

        @callback
        def unregister():
            if entities.get(self.key) is self:
                entities.pop(self.key, None)

        self.async_on_remove(unregister)

    @property
    def native_approval(self):
        return self.coordinator.monitor.entry.options.get(CONF_ALLOW_WARNINGS) is True

    @property
    def can_confirm(self):
        info = self.status.get("validation_info")
        return (
            self.available and self.status.get("update_available") is True
            and self.policy[0] == "warn" and isinstance(info, dict)
            and info.get("result") == "warn"
            and self.key not in self.coordinator.monitor.busy
        )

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
    def policy(self):
        return update_policy(self.status, self._container)

    @property
    def release_summary(self):
        policy, reason = self.policy
        if policy == "warn":
            if self.native_approval:
                return f"Warning approval enabled for standard installs. {reason}"
            return f"Confirmation required. {reason}"
        if policy == "block":
            return f"Update blocked. {reason}"
        return reason

    async def async_release_notes(self):
        policy, reason = self.policy
        notes = [f"**DockMon policy:** {policy}", reason or "No policy details reported."]
        if policy == "warn":
            if self.native_approval:
                notes.append("Standard Install and automated `update.install` calls approve verified warnings.")
            else:
                notes.append("Review the warning, then use **Confirm and install update** on the container device.")
            notes.append("For one explicit approval use `dockmon.install_update` with `confirm_warning: true`.")
        elif policy == "block":
            notes.append("No Home Assistant action can override this block.")
        return "\n\n".join(notes)

    @property
    def extra_state_attributes(self):
        policy, reason = self.policy
        return {
            **{k: self.status.get(k) for k in (
                "current_image", "latest_image", "current_digest", "latest_digest",
                "auto_update_enabled", "last_checked_at", "update_policy", "is_compose_container")},
            "effective_update_policy": policy,
            "update_policy_reason": reason,
            "requires_confirmation": policy == "warn",
            "native_warning_approval": self.native_approval,
        }

    async def async_install(self, version, backup, **kwargs):
        if version or backup:
            raise HomeAssistantError("Only the latest update without backup is supported")
        await self._install(self.native_approval, native=True)

    async def async_install_update(self, confirm_warning=False):
        """Explicit consent belongs only to this service call."""
        await self._install(confirm_warning is True)

    async def async_confirm_warning(self):
        """Approve one pending, verified warning without changing options."""
        if not self.can_confirm:
            raise HomeAssistantError("No verified warning is awaiting approval for this container.")
        await self._install(True)

    async def _install(self, confirmed, *, native=False):
        monitor = self.coordinator.monitor
        if not self.available or self.key in monitor.busy:
            raise HomeAssistantError("Container unavailable or busy")
        if not self.status.get("update_available"):
            raise HomeAssistantError("No pending DockMon update")
        monitor.busy.add(self.key)
        try:
            cid = self._container_id
            target = candidate(self.status)
            original = self.policy
            await monitor.refresh_one(self.key, self._container)
            if (cid != self._container_id or not self.available or
                    not self.status.get("update_available") or target != candidate(self.status)):
                raise HomeAssistantError("Image or container changed. Review the latest update.")
            policy, reason = self.policy
            if policy == "block":
                raise HomeAssistantError(f"DockMon blocked this update: {reason}")
            if original != self.policy:
                raise HomeAssistantError("DockMon policy changed. Review the release notes again.")
            if native:
                confirmed = confirmed and self.native_approval
            if policy == "warn" and not confirmed:
                raise HomeAssistantError(
                    f"Confirmation required: {reason}. Review the release notes and press "
                    "Confirm and install update on this container's device page."
                )
            if policy == "warn":
                info = self.status.get("validation_info")
                if not isinstance(info, dict) or info.get("result") != "warn":
                    raise HomeAssistantError(
                        "DockMon did not verify the warning. Review this update in DockMon."
                    )
            self._attr_in_progress = True
            self.async_write_ha_state()
            await self.coordinator.async_container_action(
                self._host_id, cid, "execute-update",
                approve_warning=confirmed and policy == "warn",
            )
            monitor.status.pop(self.key, None)
            monitor.previous[self.key] = False
            await self.coordinator.async_refresh()
            if self._container:
                await monitor.refresh_one(self.key, self._container)
        finally:
            monitor.busy.discard(self.key)
            self._attr_in_progress = False
            self.coordinator.async_update_listeners()
