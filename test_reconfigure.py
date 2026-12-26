"""Offline tests for the entry update using simulated Home Assistant and DockMon."""
import ast
from pathlib import Path
from types import SimpleNamespace as NS
import logging

def finish(coro):
    try:
        coro.send(None)
    except StopIteration as done:
        return done.value
    raise AssertionError("Unexpected network operation")

class HTTPError(Exception):
    def __init__(self, status):
        self.status = status

class MockClient:
    def __init__(self, hass, url, api_key, verify_ssl):
        assert url == "https://example.test" and verify_ssl is False
        self.key = api_key
        self.granted_capabilities = None
    async def async_validate_connection(self):
        if self.key in ("401", "403"):
            raise HTTPError(int(self.key))
        if self.key == "timeout":
            raise TimeoutError()
        return [{"id": "host", "name": "Docker"}]
    async def async_missing_capabilities(self):
        if self.key == "readonly":
            return ("containers.operate",)
        if self.key != "legacy":
            self.granted_capabilities = {"containers.update"} if self.key == "admin" else set()
        return ()

def run():
    path = Path(__file__).parent / "custom_components/dockmon/config_flow.py"
    module = ast.parse(path.read_text(encoding="utf8"))
    funcs = [node for node in ast.walk(module) if isinstance(node, ast.AsyncFunctionDef)
             and node.name in ("async_validate", "async_step_reconfigure")]
    scope = dict(DockmonCoordinator=MockClient, CONF_API_KEY="api_key", CONF_URL="url",
                 CONF_VERIFY_SSL="verify_ssl", DEFAULT_VERIFY_SSL=True, FORBIDDEN=403, UNAUTHORIZED=401,
                 _LOGGER=logging.getLogger("test"), STEP_RECONFIGURE_DATA_SCHEMA=None,
                 aiohttp=NS(ClientResponseError=HTTPError, ClientSSLError=ValueError, ClientError=OSError))
    import __future__
    exec(compile(ast.Module(body=funcs, type_ignores=[]), str(path), "exec",
                 flags=__future__.annotations.compiler_flag), scope)
    entry = NS(data={"url":"https://example.test", "api_key":"old", "verify_ssl":False})
    writes = []
    flow = NS(hass=None, _get_reconfigure_entry=lambda: entry, async_show_form=lambda **kw: kw,
              async_update_reload_and_abort=lambda e, data_updates: writes.append((e, data_updates)))
    def submit(data):
        return finish(scope["async_step_reconfigure"](flow, data))
    assert submit(None)["step_id"] == "reconfigure"
    for key, expected in [("401","invalid_auth"), ("403","insufficient_permissions"),
                          ("timeout","cannot_connect"), ("readonly","insufficient_permissions"),
                          ("operator","missing_update"), ("legacy","permissions_unknown"),
                          (" ","invalid_auth")]:
        assert submit({"api_key":key})["errors"]["base"] == expected
    assert not writes and entry.data["api_key"] == "old"
    submit({"api_key":" admin "})
    submit({"api_key":"operator","require_update":False})
    assert writes == [(entry, {"api_key":"admin"}), (entry, {"api_key":"operator"})]
    print("10 reconfigure scenarios passed")

if __name__ == "__main__":
    run()
