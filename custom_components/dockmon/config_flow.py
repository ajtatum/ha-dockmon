"""Config flow for DockMon integration."""
from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import aiohttp
from homeassistant.helpers import selector
try:
    import probatio as vol
except ImportError:
    import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult

from .const import (
    CONF_ALLOW_WARNINGS,
    CONF_API_KEY,
    CONF_URL,
    CONF_VERIFY_SSL,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
)
from .naming import is_local, resolve_host, tailscale_name
from .coordinator import FORBIDDEN, UNAUTHORIZED, DockmonCoordinator

_LOGGER = logging.getLogger(__name__)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_URL): str,
        vol.Optional("local_host_name"): str,
        vol.Required(CONF_API_KEY): str,
        vol.Optional(CONF_VERIFY_SSL, default=DEFAULT_VERIFY_SSL): bool,
    }
)

KEY_FIELD = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)
STEP_REAUTH_DATA_SCHEMA = vol.Schema({vol.Required(CONF_API_KEY): KEY_FIELD})
STEP_RECONFIGURE_DATA_SCHEMA = vol.Schema({
    vol.Required(CONF_API_KEY): KEY_FIELD,
    vol.Optional("require_update", default=True): bool,
})


def normalize_url(url: str) -> str:
    """Normalise a user-typed URL so the same instance yields the same unique id.

    Scheme and host are case-insensitive per RFC 3986; the path is not, so it is
    left alone beyond dropping the trailing slash.
    """
    parts = urlsplit(url.strip().rstrip("/"))
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path, "", "")
    )


def unique_id_for(url: str) -> str:
    """Config entry unique id for a DockMon instance."""
    return f"dockmon_{normalize_url(url)}"


async def async_validate(
    hass: HomeAssistant, url: str, api_key: str, verify_ssl: bool, *, require_update: bool = False
) -> tuple[list[dict], dict[str, str]]:
    """Return (hosts, errors) for the given credentials."""
    coordinator = DockmonCoordinator(
        hass, url=url, api_key=api_key, verify_ssl=verify_ssl
    )
    try:
        hosts = await coordinator.async_validate_connection()
        if not isinstance(hosts, list) or any(
            not isinstance(h, dict) or not h.get("id") for h in hosts
        ):
            return [], {"base": "cannot_connect"}
        # Catch an under-scoped key here rather than let it fail on some later
        # poll or switch press, where a 403 says nothing about what is missing.
        if missing := await coordinator.async_missing_capabilities():
            _LOGGER.warning(
                "DockMon API key is missing the capabilities: %s", ", ".join(missing)
            )
            return [], {"base": "insufficient_permissions"}
        if require_update:
            if coordinator.granted_capabilities is None:
                return [], {"base": "permissions_unknown"}
            if "containers.update" not in coordinator.granted_capabilities:
                return [], {"base": "missing_update"}
        return hosts, {}
    except aiohttp.ClientResponseError as err:
        _LOGGER.debug("DockMon /api/hosts returned HTTP %s", err.status)
        if err.status == UNAUTHORIZED:
            return [], {"base": "invalid_auth"}
        if err.status == FORBIDDEN:
            # Telling the user the key is wrong would send them hunting for the
            # wrong problem: it is valid, just not allowed to do this.
            return [], {"base": "insufficient_permissions"}
        return [], {"base": "cannot_connect"}
    except aiohttp.ClientSSLError as err:
        _LOGGER.error("DockMon TLS error: %s", err)
        return [], {"base": "invalid_certificate"}
    except (aiohttp.ClientError, TimeoutError) as err:
        _LOGGER.error("DockMon connection error: %s", err)
        return [], {"base": "cannot_connect"}
    except Exception:  # noqa: BLE001 - surfaced to the user as "unknown"
        _LOGGER.exception("Unexpected error talking to DockMon")
        return [], {"base": "unknown"}


class DockmonConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle DockMon config flow."""

    VERSION = 2

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        return DockmonOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial setup step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            url = normalize_url(user_input[CONF_URL])
            api_key = user_input[CONF_API_KEY]
            verify_ssl = user_input.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)

            hosts, errors = await async_validate(self.hass, url, api_key, verify_ssl)

            if not errors:
                await self.async_set_unique_id(unique_id_for(url))
                self._abort_if_unique_id_configured()
                local_name = user_input.get("local_host_name", "").strip()
                if not local_name and any(is_local(h) for h in hosts):
                    local_name = tailscale_name(self.hass, url)
                host_names = ", ".join(resolve_host(h, local_name=local_name)["name"] for h in hosts)
                return self.async_create_entry(
                    title=f"DockMon ({host_names})",
                    data={
                        CONF_URL: url,
                        "local_host_name": local_name,
                        CONF_API_KEY: api_key,
                        CONF_VERIFY_SSL: verify_ssl,
                    },
                )

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_DATA_SCHEMA,
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Replace credentials on the existing entry after read-only checks."""
        entry = self._get_reconfigure_entry()
        errors = {}
        if user_input is not None:
            key = user_input[CONF_API_KEY].strip()
            if not key or any(ch.isspace() for ch in key):
                errors = {"base": "invalid_auth"}
            else:
                _, errors = await async_validate(
                    self.hass, entry.data[CONF_URL], key,
                    entry.data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
                    require_update=user_input.get("require_update", True),
                )
                if not errors:
                    return self.async_update_reload_and_abort(
                        entry, data_updates={CONF_API_KEY: key}
                    )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=STEP_RECONFIGURE_DATA_SCHEMA,
            errors=errors,
            description_placeholders={"url": entry.data[CONF_URL]},
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> FlowResult:
        """Triggered when DockMon rejects the stored API key."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Ask for a fresh API key, keeping the rest of the entry untouched."""
        entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        assert entry is not None
        errors: dict[str, str] = {}

        if user_input is not None:
            api_key = user_input[CONF_API_KEY]
            _hosts, errors = await async_validate(
                self.hass,
                entry.data[CONF_URL],
                api_key,
                entry.data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
            )
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, data={**entry.data, CONF_API_KEY: api_key}
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=STEP_REAUTH_DATA_SCHEMA,
            errors=errors,
            description_placeholders={"url": entry.data[CONF_URL]},
        )


class DockmonOptionsFlow(config_entries.OptionsFlow):
    """Set the warning policy for this instance only."""

    async def async_step_init(self, user_input=None):
        current = self.config_entry.options
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={**current, CONF_ALLOW_WARNINGS: user_input.get(CONF_ALLOW_WARNINGS) is True},
            )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Required(CONF_ALLOW_WARNINGS, default=current.get(CONF_ALLOW_WARNINGS) is True): bool,
            }),
        )
