"""Offline policy, service and HTTP tests. Run python test_policy.py."""
import ast
from pathlib import Path
from types import SimpleNamespace as NS
import sys,unittest
from test_reconfigure import finish
root=Path(__file__).parent / 'custom_components/dockmon'
sys.path.insert(0,str(root))
from logic import action_error, update_policy, candidate, versions

class Base:
    available=True
    key='sample'
    _host_id='host'
    _container_id='123456789abc'
    _attr_in_progress=False
    def async_write_ha_state(self): pass

class Response:
    status=200
    async def __aenter__(self): return self
    async def __aexit__(self,*args): pass
    def raise_for_status(self): pass
    async def json(self): return self.payload
    def post(self,url,**kw):
        self.calls.append(url)
        return self

class Failure(Exception): pass

def load_classes():
    import __future__
    namespace=dict(DockmonContainerEntity=Base,UpdateEntity=object,HomeAssistantError=Failure,
        UpdateEntityFeature=NS(INSTALL=1,PROGRESS=4,RELEASE_NOTES=16),candidate=candidate,
        update_policy=update_policy,versions=versions,action_error=action_error,FORBIDDEN=403,
        API_CONTAINER_RESTART='/api/hosts/{host_id}/containers/{container_id}/restart',
        aiohttp=NS(ClientTimeout=lambda **kw:None,ClientResponseError=KeyError,ClientError=OSError))
    for file,name in [('update.py','ImageUpdate'),('coordinator.py','async_container_action')]:
        nodes=ast.walk(ast.parse((root/file).read_text(encoding='utf8')))
        node=next(n for n in nodes if getattr(n,'name',None)==name)
        exec(compile(ast.Module([node],[]),file,'exec',flags=__future__.annotations.compiler_flag),namespace)
    return namespace['ImageUpdate'],namespace['async_container_action']

Entity,send=load_classes()

class Policy(unittest.TestCase):
    def setUp(self):
        self.e=object.__new__(Entity)
        self.e._container={'id':self.e._container_id,'labels':{}}
        self.s=dict(current_image='web:latest',latest_image='web:latest',current_digest='a',
                    latest_digest='b',update_available=True,validation_info={'result':'warn','reason':'review'})
        self.http=Response()
        self.http.payload={'status':'success'}
        self.http.calls=[]
        self.m=NS(status={'sample':(self.e._container_id,self.s)},busy=set(),previous={})
        self.change={}
        async def refresh(*args):
            self.s.update(self.change)
        self.m.refresh_one=refresh
        self.e.coordinator=NS(monitor=self.m,async_refresh=refresh,url='https://test',
                              _headers={},_session=lambda:self.http)
        self.e.coordinator.async_container_action=lambda *a,**kw:send(self.e.coordinator,*a,**kw)
    def refused(self,coro,pattern):
        with self.assertRaisesRegex(Failure,pattern):finish(coro)
        self.assertFalse(self.http.calls)
        self.assertFalse(self.m.busy)
        self.assertFalse(self.e._attr_in_progress)
    def test_native(self):self.refused(self.e.async_install(None,False,confirm_warning=True),'Confirmation')
    def test_default(self):self.refused(self.e.async_install_update(),'Confirmation')
    def test_text_false(self):self.refused(self.e.async_install_update('false'),'Confirmation')
    def test_confirmed(self):
        finish(self.e.async_install_update(True))
        self.assertEqual(self.http.calls,['https://test/api/hosts/host/containers/123456789abc/execute-update?force=true'])
        self.assertFalse(self.m.busy)
        self.assertFalse(self.e._attr_in_progress)
    def test_block(self):
        self.s['validation_info']['result']='block'
        self.refused(self.e.async_install_update(True),'blocked')
    def test_label_block(self):
        self.e._container['labels']['com.dockmon.update.policy']='block'
        self.refused(self.e.async_install_update(True),'blocked')
    def test_changed_digest(self):
        self.change['latest_digest']='c'
        self.refused(self.e.async_install_update(True),'changed')
    def test_changed_reason(self):
        self.change['validation_info']=dict(result='warn',reason='different')
        self.refused(self.e.async_install_update(True),'changed')
    def test_no_validation(self):
        self.s['validation_info']=None
        self.e._container['labels']['com.dockmon.update.policy']='warn'
        self.refused(self.e.async_install_update(True),'did not verify')
    def test_unknown_no_force(self):
        self.s.pop('validation_info')
        finish(self.e.async_install_update(True))
        self.assertNotIn('force',self.http.calls[0])
    def test_allow_no_force(self):
        self.s['validation_info']['result']='allow'
        finish(self.e.async_install_update(True))
        self.assertNotIn('force',self.http.calls[0])
    def test_declined(self):
        self.http.payload=dict(status='blocked',reason='protected')
        with self.assertRaisesRegex(Failure,'protected'):finish(self.e.async_install_update(True))
        self.assertEqual(len(self.http.calls),1)
        self.assertFalse(self.m.busy)
    def test_native_allow(self):
        self.s['validation_info']['result']='allow'
        finish(self.e.async_install(None,False))
        self.assertNotIn('force',self.http.calls[0])
    def test_metadata(self):
        self.assertEqual(self.e.extra_state_attributes['effective_update_policy'],'warn')
        self.assertIn('review',self.e.release_summary)
        notes=self.e.async_release_notes()
        try:notes.send(None)
        except StopIteration as done:self.assertIn('confirm_warning: true',done.value)
    def test_no_update(self):
        self.s['update_available']=False
        self.refused(self.e.async_install_update(True),'No pending')

if __name__=='__main__':unittest.main()
