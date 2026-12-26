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
    namespace=dict(CONF_ALLOW_WARNINGS="allow_updates_with_warnings",ButtonEntity=object,DockmonContainerEntity=Base,UpdateEntity=object,HomeAssistantError=Failure,
        UpdateEntityFeature=NS(INSTALL=1,PROGRESS=4,RELEASE_NOTES=16),candidate=candidate,
        update_policy=update_policy,versions=versions,action_error=action_error,FORBIDDEN=403,
        API_CONTAINER_RESTART='/api/hosts/{host_id}/containers/{container_id}/restart',
        aiohttp=NS(ClientTimeout=lambda **kw:None,ClientResponseError=KeyError,ClientError=OSError))
    for file,name in [('button.py','ConfirmUpdateButton'),('update.py','ImageUpdate'),('coordinator.py','async_container_action')]:
        nodes=ast.walk(ast.parse((root/file).read_text(encoding='utf8')))
        node=next(n for n in nodes if getattr(n,'name',None)==name)
        exec(compile(ast.Module([node],[]),file,'exec',flags=__future__.annotations.compiler_flag),namespace)
    return namespace['ConfirmUpdateButton'],namespace['ImageUpdate'],namespace['async_container_action']

Button,Entity,send=load_classes()

class Policy(unittest.TestCase):
    def setUp(self):
        self.e=object.__new__(Entity)
        self.e._container={'id':self.e._container_id,'labels':{}}
        self.s=dict(current_image='web:latest',latest_image='web:latest',current_digest='a',
                    latest_digest='b',update_available=True,validation_info={'result':'warn','reason':'review'})
        self.http=Response()
        self.http.payload={'status':'success'}
        self.http.calls=[]
        self.m=NS(entry=NS(options={}),image_entities={'sample':self.e},status={'sample':(self.e._container_id,self.s)},busy=set(),previous={})
        self.change={}
        async def refresh(*args):
            self.s.update(self.change)
        self.m.refresh_one=refresh
        self.e.coordinator=NS(monitor=self.m,async_update_listeners=lambda:None,async_refresh=refresh,url='https://test',
                              _headers={},_session=lambda:self.http)
        self.e.coordinator.async_container_action=lambda *a,**kw:send(self.e.coordinator,*a,**kw)
        self.button=object.__new__(Button)
        self.button.coordinator=self.e.coordinator
    def refused(self,coro,pattern):
        with self.assertRaisesRegex(Failure,pattern):finish(coro)
        self.assertFalse(self.http.calls)
        self.assertFalse(self.m.busy)
        self.assertFalse(self.e._attr_in_progress)
    def test_option_on(self):
        self.m.entry.options['allow_updates_with_warnings']=True
        finish(self.e.async_install(None,False))
        self.assertTrue(self.http.calls[0].endswith('?force=true'))
    def test_option_is_strict(self):
        self.m.entry.options['allow_updates_with_warnings']='false'
        self.refused(self.e.async_install(None,False),'Confirmation')
    def test_option_does_not_change_custom_service(self):
        self.m.entry.options['allow_updates_with_warnings']=True
        self.refused(self.e.async_install_update(),'Confirmation')
    def test_option_block(self):
        self.s['validation_info']['result']='block'
        self.m.entry.options['allow_updates_with_warnings']=True
        self.refused(self.e.async_install(None,False),'blocked')
    def test_option_disabled_while_refreshing(self):
        self.m.entry.options['allow_updates_with_warnings']=True
        async def disable(*args):self.m.entry.options.clear()
        self.m.refresh_one=disable
        self.refused(self.e.async_install(None,False),'Confirmation')
    def test_button_approval(self):
        self.assertTrue(self.button.available)
        finish(self.button.async_press())
        self.assertTrue(self.http.calls[0].endswith('?force=true'))
        self.assertFalse(self.m.entry.options)
        self.assertFalse(self.button.available)
    def test_button_rejects_non_warning(self):
        for state in ['block','allow','unknown']:
            self.s['validation_info']['result']=state
            self.assertFalse(self.button.available)
            self.refused(self.button.async_press(),'No verified')
    def test_button_no_candidate(self):
        self.s['update_available']=False
        self.refused(self.button.async_press(),'No verified')
    def test_button_other_entity(self):
        self.button.key='other'
        self.refused(self.button.async_press(),'No verified')
    def test_button_changed_image(self):
        self.change['latest_digest']='changed'
        self.refused(self.button.async_press(),'changed')
    def test_button_changed_policy(self):
        self.change['validation_info']={'result':'block'}
        self.refused(self.button.async_press(),'blocked')
    def test_button_busy(self):
        self.m.busy.add(self.e.key)
        self.assertFalse(self.button.available)
        with self.assertRaisesRegex(Failure,'No verified'):finish(self.button.async_press())
        self.assertFalse(self.http.calls)
    def test_options_flow(self):
        import __future__
        flow_node=next(n for n in ast.parse((root/'config_flow.py').read_text(encoding='utf8')).body
                       if getattr(n,'name',None)=='DockmonOptionsFlow')
        scope=dict(config_entries=NS(OptionsFlow=object),CONF_ALLOW_WARNINGS='allow_updates_with_warnings',
                   vol=NS(Required=lambda name,default:(name,default),Schema=lambda data:data))
        exec(compile(ast.Module([flow_node],[]),'config_flow.py','exec',flags=__future__.annotations.compiler_flag),scope)
        flow=scope['DockmonOptionsFlow']()
        flow.config_entry=NS(options={'unrelated':123})
        results=[]
        flow.async_show_form=flow.async_create_entry=lambda **kw:results.append(kw)
        finish(flow.async_step_init())
        key='allow_updates_with_warnings'
        self.assertIn((key,False),results.pop()['data_schema'])
        for on in [True,False]:
            finish(flow.async_step_init({key:on}))
            flow.config_entry.options=results.pop()['data']
            self.assertEqual(flow.config_entry.options,{key:on,'unrelated':123})
            finish(flow.async_step_init())
            self.assertIn((key,on),results.pop()['data_schema'])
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
