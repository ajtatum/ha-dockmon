"""Resolve display names without changing registry identity or Docker IDs."""
from ipaddress import ip_address
from urllib.parse import urlsplit


def is_local(host):
    return (host.get("name") or "").strip().casefold() == "local docker" and (
        host.get("connection_type") != "agent"
    )


def tailscale_name(hass, url):
    """Only trust a single matching Tailscale device. No reverse DNS lookup."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er

    try:
        address = ip_address(urlsplit(url).hostname)
    except ValueError:
        return ""
    matches = {}
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    for item in registry.entities.values():
        if item.platform != "tailscale" or not item.device_id or not item.entity_id.startswith("sensor."):
            continue
        state = hass.states.get(item.entity_id)
        if state is None or state.state != str(address):
            continue
        device = devices.async_get(item.device_id)
        if device:
            matches[device.id] = device.name_by_user or device.name
    return (next(iter(matches.values())) or "") if len(matches) == 1 else ""


def resolve_host(host, user_name=None, local_name=""):
    """Explicit HA device names take precedence, including for remote hosts."""
    original = host.get("name") or host["id"]
    name = (user_name or "").strip()
    if not name and is_local(host):
        name = (local_name or "").strip() or (host.get("hostname") or "").strip()
    return {**host, "name": name or original}


def named_hosts(hass, hosts, local_name):
    from homeassistant.helpers import device_registry as dr

    registry = dr.async_get(hass)
    result = {}
    for host in hosts:
        device = registry.async_get_device(identifiers={("dockmon", host["id"])})
        result[host["id"]] = resolve_host(
            host, device.name_by_user if device else None, local_name
        )
    return result
