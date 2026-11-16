import { afterEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { createApp, defineComponent, h, nextTick, ref, type App } from 'vue'
import { login, register, courseRequest, courseDownload, clearCourseSession, courseUser, COURSE_API_BASE, onCourseReset } from './api'
import { bindingFields, completeBindings } from './bindings'
import { courseMessages } from '../i18n/messages/course'
import { readCapabilities } from '../workflow/capabilities'
import { useWorkflowStore, type WorkflowDocument, type WorkflowEditorService } from '../stores/workflow'
import WorkflowEditor from '../components/WorkflowEditor.vue'
import type { Version } from './types'
import { templateEditor } from './editor'
const user={id:1,username:'test_user',displayName:'Test',role:'USER',status:'ACTIVE'}
const ok=(data:unknown)=>new Response(JSON.stringify({code:'OK',message:'成功',data}),{headers:{'Content-Type':'application/json'}})
let app:App|undefined,host:HTMLDivElement|undefined
import catalog from '../workflow/groupCapabilities.fixture.json'
const capabilities=readCapabilities(catalog)
const graph:WorkflowDocument={schema_version:'4.0',project_id:'template',revision:1,workflow_revision:1,updated_at:'',nodes:[{id:'input',type:'audio_input',config:{},position:{x:20,y:40}},{id:'output',type:'audio_output',config:{filename_stem:'output'},position:{x:340,y:40}}],edges:[{id:'edge',source:'input',source_port:'audio',target:'output',target_port:'audio'}]}
async function settle(){for(let i=0;i<8;i++){await nextTick();await new Promise(resolve=>setTimeout(resolve,0))}}
afterEach(()=>{app?.unmount();app=undefined;host?.remove();host=undefined;clearCourseSession();vi.restoreAllMocks();vi.unstubAllGlobals();localStorage.clear()})
describe('course session transport',()=>{
 it('isolates the course base from standalone settings and unwraps Java success',async()=>{
  localStorage.setItem('voicetransl.backendAddress','https://untrusted.example/api/v1')
  const mock=vi.fn().mockResolvedValueOnce(ok({accessToken:'private-token',user})).mockResolvedValueOnce(ok(user)).mockResolvedValueOnce(ok({items:[]}))
  vi.stubGlobal('fetch',mock)
  await login('test_user','password-123')
  await expect(courseRequest('/projects')).resolves.toEqual({items:[]})
  expect(courseUser.value).toEqual(user)
  expect(mock.mock.calls[0]![0]).toBe(`${COURSE_API_BASE}/auth/login`)
  for(const [url,init] of mock.mock.calls){expect(String(url)).not.toContain('untrusted');expect(String(url)).not.toContain('private-token');expect(init.redirect).toBe('error')}
  expect(new Headers(mock.mock.calls[1]![1].headers).get('Authorization')).toBe('Bearer private-token')
  expect(new Headers(mock.mock.calls[0]![1].headers).has('Authorization')).toBe(false)
 })
 it('registers without role fields and does not invent a session',async()=>{
  const mock=vi.fn().mockResolvedValue(ok(user));vi.stubGlobal('fetch',mock)
  await register('test_user','password-123','Name')
  expect(JSON.parse(mock.mock.calls[0]![1].body)).toEqual({username:'test_user',password:'password-123',displayName:'Name'})
  expect(courseUser.value).toBeNull()
 })
 it('clears user state and notifies consumers on an authenticated 401',async()=>{
  const mock=vi.fn().mockResolvedValueOnce(ok({accessToken:'token',user})).mockResolvedValueOnce(ok(user)).mockResolvedValueOnce(new Response('{}',{status:401}));vi.stubGlobal('fetch',mock)
  await login('test_user','password-123');const reset=vi.fn(),off=onCourseReset(reset)
  await expect(courseRequest('/projects')).rejects.toThrow()
  expect(courseUser.value).toBeNull();expect(reset).toHaveBeenCalledTimes(1)
  const count=mock.mock.calls.length;await expect(courseRequest('/projects')).rejects.toThrow();expect(mock).toHaveBeenCalledTimes(count);off()
 })
 it('rejects data completing after logout rather than restoring private state',async()=>{
  let resolveBody:(value:unknown)=>void=()=>{}
  const mock=vi.fn().mockResolvedValueOnce(ok({accessToken:'token',user})).mockResolvedValueOnce(ok(user)).mockResolvedValueOnce({ok:true,status:200,json:()=>new Promise(resolve=>{resolveBody=resolve})});vi.stubGlobal('fetch',mock)
  await login('test_user','password-123');const request=courseRequest('/projects');await settle();clearCourseSession();resolveBody({code:'OK',data:['private']});await expect(request).rejects.toThrow('Session changed')
 })
 it('downloads via authenticated fetch and a temporary blob URL',async()=>{
  const mock=vi.fn().mockResolvedValueOnce(ok({accessToken:'token',user})).mockResolvedValueOnce(ok(user)).mockResolvedValueOnce(new Response('audio'));vi.stubGlobal('fetch',mock)
  const create=vi.fn().mockReturnValue('blob:course-artifact');Object.defineProperty(URL,'createObjectURL',{configurable:true,value:create});Object.defineProperty(URL,'revokeObjectURL',{configurable:true,value:vi.fn()})
  const click=vi.spyOn(HTMLAnchorElement.prototype,'click').mockImplementation(()=>{})
  await login('test_user','password-123');await courseDownload('/projects/p/assets/a/source','audio.wav')
  expect(new Headers(mock.mock.calls[2]![1].headers).get('Authorization')).toBe('Bearer token');expect(create).toHaveBeenCalled();expect(click).toHaveBeenCalled()
 })
})
describe('published resource forms',()=>{
 it('only exposes descriptor resource keys and reports unsupported corpus instead of silently dropping it',()=>{
  const version={bindings:[{node_id:'source',kind:'resource_input',declaration:{group_key:'group_id',resource_type:'audio'},keys:['group_id']},{node_id:'audio',kind:'resource_input',declaration:{config_key:'audio_id',resource_type:'audio'},keys:['audio_id']},{node_id:'memory',kind:'memory_input',declaration:{group_key:'group_id'},keys:['group_id','branch_id']},{node_id:'injected',kind:'resource_input',declaration:{group_key:'context'},keys:['audio_id']}]} satisfies Pick<Version, 'bindings'>
  const result=bindingFields(version)
  expect(result.fields.map(field=>[field.nodeId,field.key,field.resource])).toEqual([['source','group_id','group'],['audio','audio_id','audio']])
  expect(result.unsupported.map(item=>item.node_id)).toEqual(['memory','injected'])
  expect(completeBindings(result.fields,{source:{group_id:'own-group'},audio:{audio_id:'own-audio'}})).toBe(true)
  expect(completeBindings(result.fields,{source:{group_id:'own-group'}})).toBe(false)
 })
 it('has the same Chinese and English keys and placeholders',()=>{
  expect(Object.keys(courseMessages.en).sort()).toEqual(Object.keys(courseMessages['zh-CN']).sort())
  for(const [key,value] of Object.entries(courseMessages.en)){const chinese=courseMessages['zh-CN'][key as keyof typeof courseMessages.en];expect([...value.matchAll(/\{(\w+)\}/g)].map(v=>v[1])).toEqual([...chinese.matchAll(/\{(\w+)\}/g)].map(v=>v[1]))}
 })
})
describe('course native editor permissions',()=>{
 it('preserves authenticated services and permissions when keyed editors switch draft to published and back',async()=>{
  const fetchMock=vi.fn(async(url:unknown,init?:RequestInit)=>{
   const path=String(url)
   if(path.endsWith('/auth/login'))return ok({accessToken:'editor-token',user:{...user,role:'ADMIN'}})
   expect(new Headers(init?.headers).get('Authorization')).toBe('Bearer editor-token')
   if(path.endsWith('/users/me'))return ok({...user,role:'ADMIN'})
   if(path.endsWith('/capabilities'))return ok(catalog)
   if(path.endsWith('/workflows/template/graph'))return ok(graph)
   throw new Error(`Unexpected request: ${path}`)
  })
  vi.stubGlobal('fetch',fetchMock)
  await login('test_user','password-123')
  const draft=templateEditor('template',true)
  const published=templateEditor('template',false,{graph:structuredClone(graph)} as Version)
  const services=[draft,published,templateEditor('template',true)]
  const selected=ref(0)
  const pinia=createPinia();setActivePinia(pinia)
  host=document.createElement('div');document.body.append(host)
  app=createApp(defineComponent({setup:()=>()=>h('div',{key:selected.value},[h(WorkflowEditor,{projectId:'template',audioId:null,audioName:'',editorService:services[selected.value]})])}))
  app.use(pinia);app.mount(host)
  const store=useWorkflowStore()
  for(let index=0;index<services.length;index++){
   selected.value=index;await settle()
   expect(store.editorService).toBe(services[index])
   expect(store.document?.project_id).toBe('template')
   expect(store.capabilitiesError).toBe('')
   expect(store.error).toBe('')
   expect(store.canEditWorkflow).toBe(index!==1)
   expect((host.querySelector('[data-add-node]') as HTMLButtonElement).disabled).toBe(index===1)
   store.updateNodeConfig('output',{filename_stem:'changed'})
   expect(store.draft.nodes.find(node=>node.id==='output')?.config.filename_stem).toBe(index===1?'output':'changed')
  }
  expect(fetchMock.mock.calls.filter(([url])=>String(url).endsWith('/capabilities'))).toHaveLength(3)
 })

 it('loads through the explicit Java service with no standalone HTTP calls and blocks every graph mutation for USER',async()=>{
  setActivePinia(createPinia());const store=useWorkflowStore();const fetchMock=vi.fn();vi.stubGlobal('fetch',fetchMock)
  const service:WorkflowEditorService={editable:false,capabilities:async()=>capabilities,load:async()=>structuredClone(graph),save:vi.fn(),validate:vi.fn()}
  store.setEditorService(service);await store.load('template',null)
  const before=JSON.stringify(store.draft)
  store.updateNodeConfig('output',{filename_stem:'hacked'});store.updateNodeUi('output',{position:{x:999,y:999}});store.addNode('audio_output');store.removeNode('output');store.disconnect('edge');store.connect('output','input');store.setDraft({nodes:[],edges:[]});store.setCleanBaseline({nodes:[],edges:[]});store.setSelection(['output']);store.deleteSelection();store.replaceGraph({nodes:[],edges:[]});store.applyPastedGraph({nodes:[],edges:[]});store.undo();store.redo();await store.save();await store.validate();await store.startRun()
  expect(JSON.stringify(store.draft)).toBe(before);expect(service.save).not.toHaveBeenCalled();expect(service.validate).not.toHaveBeenCalled();expect(fetchMock).not.toHaveBeenCalled();store.stop()
 })
 it('keeps readonly pan and zoom while keyboard, import and field writes cannot change the graph',async()=>{
  setActivePinia(createPinia());const fetchMock=vi.fn();vi.stubGlobal('fetch',fetchMock)
  const service:WorkflowEditorService={editable:false,capabilities:async()=>capabilities,load:async()=>structuredClone(graph),save:vi.fn(),validate:vi.fn()}
  host=document.createElement('div');document.body.append(host);app=createApp(WorkflowEditor,{projectId:'template',audioId:null,audioName:'',editorService:service});app.use(createPinia());app.mount(host);await settle()
  const store=useWorkflowStore(),before=JSON.stringify(store.draft)
  const stage=host.querySelector('svg.workflow-svg')!;stage.dispatchEvent(new KeyboardEvent('keydown',{key:'Delete',bubbles:true}));stage.dispatchEvent(new KeyboardEvent('keydown',{key:'v',ctrlKey:true,bubbles:true}));
  expect((host.querySelector('[data-add-node]') as HTMLButtonElement).disabled).toBe(true);expect((host.querySelector('[data-editor-menu]') as HTMLButtonElement).disabled).toBe(true)
  const pan=store.pan.x
  stage.dispatchEvent(new MouseEvent('pointerdown',{button:0,clientX:10,clientY:10,bubbles:true}));stage.dispatchEvent(new MouseEvent('pointermove',{button:0,clientX:50,clientY:20,bubbles:true}));stage.dispatchEvent(new MouseEvent('pointerup',{button:0,bubbles:true}));
  expect(store.pan.x).toBe(pan+40);expect(JSON.stringify(store.draft)).toBe(before);expect(fetchMock).not.toHaveBeenCalled()
 })
})
