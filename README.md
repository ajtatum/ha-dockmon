<p align="center">
  <img src="custom_components/dockmon/brand/icon.png" width="96" height="96" alt="DockMon">
</p>

<h1 align="center">DockMon for Home Assistant</h1>

<p align="center">Monitor Docker hosts, restart containers and install image updates from Home Assistant.</p>

<p align="center">
  <a href="https://my.home-assistant.io/redirect/config_flow_start/?domain=dockmon"><img src="docs/add-to-home-assistant.svg" alt="Add DockMon to Home Assistant" height="40"></a>
</p>

<p align="center"><a href="#installation">Installation</a> · <a href="#permissions">Permissions</a> · <a href="#automations">Automations</a> · <a href="#troubleshooting">Troubleshooting</a></p>

**First time here?** [Install the component](#installation) and restart Home Assistant before clicking the button. It opens the setup form for DockMon. It does not download the integration.

## What you can do

Connect Home Assistant to [DockMon](https://github.com/darthnorse/dockmon) with one API key per instance. DockMon handles the Docker connections. Home Assistant discovers the hosts and containers visible to your key.

| Feature | In Home Assistant |
| --- | --- |
| Host overview | See how many containers are running on each Docker host. |
| Container monitoring | Track CPU usage, memory usage, memory percentage, state and Docker health. |
| Container controls | Start or stop a container with a switch. Restart it with a button. |
| Image updates | Review available images in the Updates panel and install the latest candidate with `update.install`. |
| Event history | Catch logged restarts even when a container is running at both inventory polls. |
| Device triggers | Build automations for starts, stops, successful restarts and newly available updates. |
| Key rotation | Replace a key in place with **Reconfigure**. Keep the existing entry, URL and TLS settings. |

### Running and healthy are different signals

A container can be running while its application is still starting or failing checks. Use the **Running** binary sensor for process state and **Health** for readiness.

| Health state | Meaning |
| --- | --- |
| `healthy` | The Docker health check passed. |
| `starting` | Docker is waiting for the initial checks. |
| `unhealthy` | Docker reports a failing health check. |
| `no_healthcheck` | The container has no active Docker health check. |
| `stopped` | The container is not running. |
| `unknown` | The integration could not determine health. |

For redundant services, require an explicit `healthy` result and a successful service probe before updating the next instance.

## Installation

1. [Download the repository ZIP](https://github.com/ajtatum/ha-dockmon/archive/refs/heads/main.zip) or use a packaged release. Extract it.
2. Copy the entire `custom_components/dockmon` directory into your Home Assistant configuration directory. Check that `/config/custom_components/dockmon/manifest.json` exists.
3. Restart Home Assistant. Local light and dark icons require Home Assistant 2026.3 or later.
4. In DockMon, open **Settings → API Keys** and create a dedicated key with the [permissions below](#permissions).
5. [Open the DockMon setup form](https://my.home-assistant.io/redirect/config_flow_start/?domain=dockmon) or go to **Settings → Devices & services → Add integration → DockMon**.
6. Enter the DockMon base URL, such as `https://dockmon.example.com:8001`, and the API key. Use an address reachable from Home Assistant and keep certificate verification enabled with a trusted certificate.

**Upgrading?** Back up the existing component folder, replace it with the new version and restart Home Assistant. Keep the existing integration entry. Allow a few minutes for the first image scan.

## Host names and new entity IDs

During setup, fill in **Local Docker host name** to give the host and its containers a machine name from the start. For example, enter `JolteonLXC` to get **JolteonLXC kutt**. Home Assistant generates IDs using its own naming settings, including any area prefix. The health sensor is called **DockMon Health** to distinguish it from other monitoring integrations.

If the field is blank and the base URL uses a literal IP, setup checks loaded Tailscale sensors for one matching device. It stores the matched name once. No Tailscale installation is required. If there is no unique match, DockMon's hostname or configured name is used. Enter the name explicitly for proxies or DNS URLs.

On an existing installation, a Home Assistant display name on the parent Docker host takes priority for new containers. To change it, rename that host device and reload the integration. Existing entity IDs and manual device names are preserved. Host names in DockMon events follow the resolved display name. Use host IDs in automations when names might change.

## Permissions

| DockMon capability | Used for |
| --- | --- |
| `hosts.view` | Host discovery |
| `containers.view` | Inventory, health inspection and image status |
| `containers.operate` | Start, stop and restart |
| `events.view` | Polling DockMon event history |
| `containers.update` | Installing image updates |

The first three capabilities are required at setup when DockMon reports permissions. Choose the least privileged group that supports the features you need. An Operators key can restart containers while lacking permission to install updates. Restrict the key to the source IP DockMon sees for Home Assistant where possible.

### Replace an API key

Open **Settings → Devices & services → DockMon**. Select **⋮ → Reconfigure** on the existing entry. Enter the replacement key and leave **Verify container update permission** enabled for image installs.

Validation uses read-only requests. A failed check leaves the previous key in place. After a successful change, Home Assistant reloads the entry. Verify that the new key can see the same hosts before revoking the old key.

## Automations

### Get one daily list of pending updates

Paste this example into the automation editor in YAML mode. It finds pending DockMon updates dynamically and stays silent when the list is empty. The notification appears inside Home Assistant. Suggested category **Maintenance** and labels **Docker**, **Notifications**.

```yaml
alias: DockMon daily update digest
triggers:
  - trigger: time
    at: "09:00:00"
variables:
  pending: >-
    {{ expand(integration_entities('dockmon'))
       | selectattr('entity_id', 'match', '^update[.]')
       | selectattr('state', 'eq', 'on')
       | map(attribute='name') | sort | list }}
conditions:
  - condition: template
    value_template: "{{ pending | count > 0 }}"
actions:
  - action: persistent_notification.create
    data:
      notification_id: dockmon_pending_images
      title: "DockMon • {{ pending | count }} pending image update(s)"
      message: "{{ '- ' ~ (pending | join('\\n- ')) }}"
mode: single
```

### Restart a container or install an image

Use these as separate actions. Replace the sample IDs with entities from your own container device.

```yaml
- action: button.press
  target:
    entity_id: button.example_web_restart
```

```yaml
- action: update.install
  target:
    entity_id: update.example_web_image_update
```

The update action installs DockMon’s latest candidate. It cannot override a block, pin a version or create a backup. Check DockMon after a timeout before trying again.

### Choose how to handle warnings

**Default: review one image at a time.** Open the container device, read the image update release notes, then press **Confirm and install update**. One press starts installation immediately. The button is unavailable unless that container has a pending image with a verified warning and its update entity is enabled. Target only the specific button in dashboards or scripts. A device-wide button press can also target Restart.

**Optional: approve warnings for standard installs.** Open **Settings → Devices & services → DockMon**. Select the gear on the entry, enable **Allow installation of updates with warnings** and save. This affects all containers on that entry, including automated `update.install` calls. It takes effect without restarting Home Assistant. Enabling the option itself installs nothing. Turn it off to require individual approval again.

The option does not change Docker labels. The separate `dockmon.install_update` action still requires its own explicit approval. Neither path overrides a block. The `native_warning_approval` attribute shows the entry setting. The `requires_confirmation` attribute describes DockMon’s underlying policy.

### Approve a warning for one update

Check the image update entity’s **Release notes** before approving an update. The attributes `effective_update_policy`, `update_policy_reason` and `requires_confirmation` show the current decision. The original `update_policy` attribute is the saved override and can be empty even when a Docker label requires confirmation.

| Policy | Standard Install or `update.install` | `dockmon.install_update` with explicit approval |
| --- | --- | --- |
| `allow` | Normal install | Normal install |
| `warn` | Stops unless the entry option is enabled | Approves the verified warning for this call |
| `block` | Stops | Stops |
| `unknown` | DockMon decides | DockMon decides without a forced request |

For a one-time approval, open **Developer Tools → Actions**, select **DockMon: Install container update**, choose a single update entity and enable **Confirm warning**. In YAML mode use your own entity ID.

```yaml
action: dockmon.install_update
target:
  entity_id: update.example_web_image_update
data:
  confirm_warning: true
```

The action checks the image and policy again before sending the request. If they changed, review the new details. Only a verified warning can send `force=true`. The Docker label stays unchanged. A confirmation applies to every target in that call. Saving this example in a recurring automation approves future warnings on each run. For manual review, run it once from Actions.

### React to a restart

Choose the container device and **Container restarted** in the automation editor. For more control, listen for `dockmon_event` in **Developer Tools → Events**. A successful restart action or auto-restart record produces `restarted`. Separate stop and start records remain separate events.

```yaml
triggers:
  - trigger: event
    event_type: dockmon_event
    event_data:
      event_type: restarted
      container_name: example-web
```

Use `trigger.event.data.host_name` and `trigger.event.data.container_name` in messages. Payloads also include IDs, source type, timestamp, old and new state, severity and initiator when available. Filter by host ID if several hosts use the same container name.

## Refresh intervals

| Data | Interval | Behavior |
| --- | --- | --- |
| Event history | 15 seconds | Overlapping windows catch late records. Event IDs prevent repeat delivery within a window. |
| Inventory and health | 60 seconds | Uses container inspection when summary status lacks health details. |
| Image status | 5 minutes | Reads cached DockMon results with up to three requests at a time. |

Event polling starts fresh on reload. Events from Home Assistant downtime are not replayed. The update trigger fires on a transition from current to pending. Use the update entity to find images already pending at startup.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Setup button cannot find DockMon | Confirm the component directory, restart Home Assistant and try manual setup. |
| HTTP 401 | Check whether the API key expired or was revoked. |
| HTTP 403 during installation | Check `containers.update` and the key’s IP allowlist. Use **Reconfigure** to change keys. |
| Image update unavailable | Enable image checks in DockMon and wait for a completed check. Floating tags may show digest suffixes to distinguish builds. |
| CPU or memory unknown | Confirm that DockMon is collecting statistics for the host. |
| Health unknown | Check access to container inspection and confirm the host is reachable. |
| A Compose replica is missing | Replicas with the same host, project and service can share an identifier. Verify the target before issuing commands. |

[Report an issue](https://github.com/ajtatum/ha-dockmon/issues) with the Home Assistant, DockMon and integration versions. Remove credentials and private addresses from logs.

## License

[MIT](LICENSE)
