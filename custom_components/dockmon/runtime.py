"""Independent polling for event history and image metadata."""
import asyncio
from datetime import datetime, timedelta, timezone
import logging

import aiohttp
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN
from .coordinator import container_name
from .logic import classify, read_events, versions

_LOGGER = logging.getLogger(__name__)


def path(c, action):
    cid = c.get("short_id") or c["id"].split(":")[-1][:12]
    return f"/api/hosts/{c['host_id']}/containers/{cid}/{action}"


class Monitor:
    def __init__(self, coordinator, entry):
        self.co = coordinator
        self.entry = entry
        self.status = {}
        self.previous = {}
        self.cursor = self.start = datetime.now(timezone.utc)
        self.seen = {}
        self.limit = asyncio.Semaphore(3)
        self.busy = set()
        self.image_entities = {}

    async def fetch(self, endpoint, params=None):
        async with self.co._session().get(
            self.co.url + endpoint, headers=self.co._headers, params=params,
            allow_redirects=False, timeout=aiohttp.ClientTimeout(total=35)
        ) as response:
            response.raise_for_status()
            return await response.json()

    def emit(self, key, kind, row):
        fields = ("id", "timestamp", "host_id", "host_name", "container_id",
                  "container_name", "old_state", "new_state", "severity", "triggered_by")
        data = {field: row.get(field) for field in fields}
        host = self.co.data["hosts"].get(data["host_id"])
        if host:
            data["host_name"] = host["name"]
        data.update(config_entry_id=self.entry.entry_id, event_type=kind,
                    source_type=row.get("event_type"), container_key=key)
        if key:
            device = dr.async_get(self.co.hass).async_get_device(identifiers={(DOMAIN, key)})
            if device:
                data["device_id"] = device.id
        self.co.hass.bus.async_fire("dockmon_event", data)

    async def events(self):
        end = datetime.now(timezone.utc)
        rows = await read_events(self.fetch, self.cursor.isoformat(), end.isoformat(), self.seen)
        containers = self.co.data["containers_by_key"]
        for row in rows:
            if not (row.get("container_id") or row.get("container_name")):
                continue
            cid = (row.get("container_id") or "").split(":")[-1][:12]
            key = next((k for k, c in containers.items()
                        if c["host_id"] == row.get("host_id") and
                        (cid == c["id"].split(":")[-1][:12] or
                         container_name(c) == (row.get("container_name") or "").lstrip("/"))), None)
            self.emit(key, classify(row), row)
            self.seen[row["id"]] = end
        self.cursor = max(self.start, end - timedelta(seconds=30))
        self.seen = {i: t for i, t in self.seen.items() if t >= self.cursor}

    async def refresh_one(self, key, c):
        async with self.limit:
            try:
                result = await self.fetch(path(c, "update-status"))
                if not isinstance(result, dict):
                    raise ValueError("Invalid status")
            except (aiohttp.ClientError, TimeoutError, ValueError) as err:
                _LOGGER.debug("No update status for %s: %s", key, err)
                result = {}
            if self.co.data["containers_by_key"].get(key, {}).get("id") != c["id"]:
                return
            self.status[key] = (c["id"], result)
            installed, latest = versions(result)
            if installed:
                pending = installed != latest
                if pending and self.previous.get(key) is False:
                    self.emit(key, "update_available", dict(
                        host_id=c["host_id"], host_name=c.get("host_name"),
                        container_id=c["id"], container_name=container_name(c),
                        old_state=installed, new_state=latest,
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        event_type="update_status"))
                self.previous[key] = pending


    async def statuses(self):
        items = list(self.co.data["containers_by_key"].items())
        await asyncio.gather(*(self.refresh_one(k, c) for k, c in items))
        self.co.async_update_listeners()

    async def run(self, method, interval):
        failed = False
        while True:
            try:
                await method()
                failed = False
            except Exception:
                if not failed:
                    _LOGGER.warning("DockMon %s polling failed", method.__name__, exc_info=True)
                failed = True
            await asyncio.sleep(interval)
