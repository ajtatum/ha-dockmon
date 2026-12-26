"""Expose DockMon events in the device automation picker."""
try:
    import probatio as vol
except ImportError:
    import voluptuous as vol
from homeassistant.components.device_automation import DEVICE_TRIGGER_BASE_SCHEMA
from homeassistant.components.homeassistant.triggers import event
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN

TYPES = ("started", "stopped", "restarted", "update_available")
TRIGGER_SCHEMA = DEVICE_TRIGGER_BASE_SCHEMA.extend({
    vol.Required("type"): vol.In(TYPES),
})


async def async_get_triggers(hass, device_id):
    device = dr.async_get(hass).async_get(device_id)
    if not device or not device.via_device_id:
        return []
    return [dict(platform="device", device_id=device_id, domain=DOMAIN, type=t)
            for t in TYPES]


async def async_attach_trigger(hass, config, action, trigger_info):
    trigger = event.TRIGGER_SCHEMA({
        "platform": "event", "event_type": "dockmon_event",
        "event_data": {"device_id": config["device_id"], "event_type": config["type"]},
    })
    return await event.async_attach_trigger(hass, trigger, action, trigger_info,
                                            platform_type="device")
