"""Offline tests for host resolution and Tailscale lookup."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).parent/'custom_components/dockmon'))
from naming import resolve_host, named_hosts, tailscale_name

class Naming(unittest.TestCase):
    def setUp(self):
        self.host={'id':'abc','name':'Local Docker'}
        self.devices={'one':NS(id='one',name='machine',name_by_user='JolteonLXC')}
        self.entries={'a':NS(device_id='one',entity_id='sensor.machine_ip_address',platform='tailscale')}
        self.hass=NS(states=NS(get=lambda e:NS(state='100.64.0.5')))
        dr=NS(async_get=lambda h:NS(async_get=self.devices.get,async_get_device=lambda identifiers:self.devices.get('one')))
        er=NS(async_get=lambda h:NS(entities=self.entries))
        modules=patch.dict(sys.modules,{'homeassistant':NS(),'homeassistant.helpers':NS(device_registry=dr,entity_registry=er)})
        modules.start()
        self.addCleanup(modules.stop)
    def test_fresh(self):
        self.assertEqual(resolve_host(self.host,local_name=' JolteonLXC ')['name'],'JolteonLXC')
        self.assertEqual(self.host['name'],'Local Docker')
    def test_existing(self):
        self.assertEqual(named_hosts(self.hass,[self.host],'old')['abc']['name'],'JolteonLXC')
    def test_fallback(self):
        self.assertEqual(resolve_host(self.host),self.host)
    def test_remote(self):
        self.assertEqual(resolve_host(dict(self.host,name='Remote'),local_name='Other')['name'],'Remote')
    def test_agent(self):
        self.assertEqual(resolve_host(dict(self.host,connection_type='agent'),local_name='Other')['name'],'Local Docker')
    def test_matching(self):
        self.assertEqual(tailscale_name(self.hass,'https://100.64.0.5:8005'),'JolteonLXC')
    def test_no_match(self):
        self.assertFalse(tailscale_name(self.hass,'https://100.64.0.6'))
    def test_domain(self):
        self.assertFalse(tailscale_name(self.hass,'https://dockmon.example.com'))
    def test_ambiguous(self):
        self.entries['b']=NS(device_id='two',entity_id='sensor.other_ip',platform='tailscale')
        self.devices['two']=NS(id='two',name='other',name_by_user=None)
        self.assertFalse(tailscale_name(self.hass,'https://100.64.0.5'))
    def test_wrong_integration(self):
        self.entries['a'].platform='another_platform'
        self.assertFalse(tailscale_name(self.hass,'https://100.64.0.5'))

if __name__=='__main__':unittest.main()
