# DockMon for Home Assistant • 1.5.0b1

Independent beta based on [Gautier Labarre's HA-dockmon 1.4.0](https://github.com/gautierlabarre/HA-dockmon). MIT license included. This fork retains the dockmon domain and existing entity identifiers. Install only one copy. An upstream HACS update can overwrite these changes.

## Install

1. Back up your existing custom component if present. Copy the extracted custom_components/dockmon folder to /config/custom_components/dockmon. Confirm manifest.json sits directly inside dockmon. Restart Home Assistant.
2. In DockMon Settings → API Keys, create a dedicated key with hosts.view, containers.view and containers.operate. Add events.view for history and containers.update for installs. Restrict visibility to the hosts you intend to control. Use a trusted HTTPS endpoint reachable from Home Assistant.
3. In Settings → Devices & services → Add integration, select DockMon and enter the base URL and API key. Existing entries should load automatically. Allow the first image scan to finish.
4. Pick a noncritical container. Listen for dockmon_event in Developer Tools → Events and press its Restart button. Verify the corresponding event and state in DockMon before using automation. Test one image update manually before scheduling anything.

## What to expect

Inventory refreshes every 60 seconds. CPU and memory can be unknown without DockMon stats collection. Health reads Docker's status text. Only an explicit healthy marker counts as healthy. Configure an actual Docker health check or use a separate functional probe.

Every five minutes after the previous pass, up to three concurrent requests read cached update-status results. Enable update checking in DockMon. Unchecked images can remain unavailable. Identical tags use digest suffixes when possible. A new build label means DockMon reports an update without distinct version identifiers. The Updates panel uses update.install. Only the latest candidate is supported. No force, version pin or HA backup. Check DockMon for warnings, restrictions and rollbacks. After a timeout verify the operation in DockMon before retrying.

Event history polls every 15 seconds with overlapping windows and ID deduplication. On reload the window starts fresh. Events during HA downtime are not replayed. Keep server clocks synchronized. Device triggers include started, stopped, restarted and update available. Restarted requires a successful restart action or auto-restart record. A stop/start pair stays two events because it can also mean an intentional shutdown followed by a start. Multiple records can describe one operation. Use a cooldown for notification automations.

The dockmon_event bus payload includes config_entry_id, device_id when matched, container_key, host_id, host_name, container_id, container_name, event_type, source_type, old_state, new_state, triggered_by, severity, id and timestamp. Update availability fires on a known clear-to-pending transition. Use the update entity to find already pending images. Compose replicas sharing a project and service can collide under the upstream identity scheme. Check target identity before controlling replicas.

## Example automation

Replace sample identifiers using your entity picker. For the automation editor, assign category Homelab and labels Docker and Notifications in the UI.

```yaml
alias: DockMon restart alert
triggers:
  - trigger: event
    event_type: dockmon_event
    event_data:
      event_type: restarted
actions:
  - action: persistent_notification.create
    data:
      title: DockMon restart
      message: >-
        {{ trigger.event.data.container_name }} restarted on
        {{ trigger.event.data.host_name }} ({{ trigger.event.data.triggered_by }}).
      notification_id: "dockmon_{{ trigger.event.data.container_key }}"
mode: queued
```

## Rolling update example

Use as a script in the script editor. Replace all sample IDs. Require both services to be healthy and both updates available. The first entity must come back current and healthy before the second is touched. Add a real DNS query check before the second install for production DNS. Keep Home Assistant and DockMon reachable independently of either server.

```yaml
alias: Rolling DNS updates
mode: single
sequence:
  - condition: template
    value_template: >-
      {{ is_state('sensor.dns_a_health', 'healthy') and
         is_state('sensor.dns_b_health', 'healthy') and
         is_state('update.dns_a_image_update', 'on') and
         is_state('update.dns_b_image_update', 'on') }}
  - action: update.install
    target:
      entity_id: update.dns_a_image_update
  - wait_template: >-
      {{ is_state('update.dns_a_image_update', 'off') and
         is_state('binary_sensor.dns_a_running', 'on') and
         is_state('sensor.dns_a_health', 'healthy') }}
    timeout: "00:15:00"
    continue_on_timeout: false
  - delay: "00:01:15"
  - condition: template
    value_template: >-
      {{ is_state('sensor.dns_a_health', 'healthy') and
         is_state('binary_sensor.dns_a_running', 'on') and
         is_state('sensor.dns_b_health', 'healthy') and
         is_state('update.dns_b_image_update', 'on') }}
  - action: update.install
    target:
      entity_id: update.dns_b_image_update
```

For voice control, expose a named script that calls button.press on one chosen restart button. Avoid exposing all controls. No schedules or automatic restarts are enabled by this package.

Run python test_logic.py for offline tests. Live Home Assistant and DockMon validation is still required.
