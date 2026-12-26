"""Pure DockMon response handling."""
import json
import re


def versions(status):
    if not status or status.get("status") in ("failed", "error", "pending"):
        return None, None
    current = status.get("current_version") or status.get("current_image")
    if not current or not isinstance(status.get("update_available"), bool):
        return None, None
    current = str(current)
    if not status["update_available"]:
        return current, current
    latest = status.get("latest_version") or status.get("latest_image") or current
    if str(latest) == current:
        old, new = status.get("current_digest"), status.get("latest_digest")
        if old and new and old != new:
            return f"{current}@{old}", f"{latest}@{new}"
        return current, f"{latest} (new build)"
    return current, str(latest)


def inspect_health(payload):
    """Keep only a health result, never Docker configuration or probe logs."""
    if not isinstance(payload, dict):
        return "unknown"
    state = payload.get("State")
    if not isinstance(state, dict):
        return "unknown"
    if state.get("Running") is False:
        return "stopped"
    info = state.get("Health")
    if isinstance(info, dict):
        status = info.get("Status")
        if status in ("healthy", "unhealthy", "starting"):
            return status
        return "no_healthcheck" if status == "none" else "unknown"
    config = payload.get("Config")
    if state.get("Running") is True and isinstance(config, dict):
        check = config.get("Healthcheck")
        if not check or (isinstance(check, dict) and check.get("Test") == ["NONE"]):
            return "no_healthcheck"
    return "unknown"


def health(container):
    if container.get("state") != "running":
        return "stopped"
    if "dockmon_health" in container:
        return container["dockmon_health"]
    match = re.search(r"\((?:health: )?(healthy|unhealthy|starting)\)",
                      container.get("status") or "", re.I)
    return match[1].lower() if match else "unknown"


def action_error(payload):
    if isinstance(payload, dict):
        if payload.get("status") == "success":
            return None
        return payload.get("reason") or payload.get("message") or payload.get("status") or "Unknown result"
    return "Unexpected DockMon response"


def classify(event):
    kind = event.get("event_type")
    details = event.get("details") or {}
    if isinstance(details, str):
        try:
            details = json.loads(details)
        except ValueError:
            details = {}
    if not isinstance(details, dict):
        details = {}
    if kind in ("action_taken", "auto_restart"):
        action = "restart" if kind == "auto_restart" else details.get("action")
        if details.get("success") is True or event.get("title") == "Container restart succeeded":
            if action == "restart" or event.get("title") == "Container restart succeeded":
                return "restarted"
    if kind == "state_change":
        return {"running": "started", "exited": "stopped", "dead": "stopped",
                "stopped": "stopped"}.get(event.get("new_state"), kind)
    return kind or "unknown"


async def read_events(fetch, start, end, seen):
    """Read a fixed interval, independent of the server's preferred sort order."""
    offset = 0
    rows = {}
    while True:
        page = await fetch("/api/events", params={
            "start_date": start, "end_date": end, "limit": 200, "offset": offset})
        batch = page["events"]
        for row in batch:
            if row["id"] not in seen:
                rows[row["id"]] = row
        if not page.get("has_more"):
            break
        if not batch or offset >= 9800:
            raise ValueError("Event backlog exceeds one polling window")
        offset += len(batch)
    return sorted(rows.values(), key=lambda row: (row["timestamp"], row["id"]))


def update_policy(status, container):
    """Resolve the server decision, falling back to the label and saved policy."""
    info = status.get("validation_info")
    info = info if isinstance(info, dict) else {}
    decision = str(info.get("result") or "").lower()
    labels = (container or {}).get("labels") or {}
    label = str(labels.get("com.dockmon.update.policy") or "").lower()
    saved = str(status.get("update_policy") or "").lower()
    if decision == "block":
        return "block", info.get("reason") or "DockMon blocked this update."
    if label == "block":
        return "block", "Docker label com.dockmon.update.policy is set to block."
    if decision == "warn":
        return "warn", info.get("reason") or "DockMon requires confirmation."
    if label == "warn":
        return "warn", "Docker label com.dockmon.update.policy is set to warn."
    if decision == "allow":
        return "allow", info.get("reason")
    if label == "allow":
        return "allow", "Docker label com.dockmon.update.policy is set to allow."
    if saved in ("block", "warn", "allow"):
        return saved, "DockMon container policy is set to " + saved + "."
    return "unknown", None


def candidate(status):
    """Also compare digests when the displayed tag stays the same."""
    return tuple(status.get(k) for k in (
        "current_image", "latest_image", "current_digest", "latest_digest",
        "current_version", "latest_version",
    ))
