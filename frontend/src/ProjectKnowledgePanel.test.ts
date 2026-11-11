import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, reactive } from 'vue'
import Panel from './components/ProjectKnowledgePanel.vue'
import { setLocale } from './i18n'
import { parseApiError } from './api'
const branch = { id:'b',group_id:'g',name:'Main',created_at:'2026-11-11T00:00:00Z' }
const version = (id='v') => ({ schema_version:'1.0',id,group_id:'g',branch_id:'b',parent_version_id:null,group_audio_ids:['a'],items:[],created_at:'2026-11-11T00:00:00Z',origin:'genesis',source_run_id:null,source_audio_id:null,source_node_id:null,digest:'d' })
const response = (body:unknown) => new Response(JSON.stringify(body),{status:200,headers:{'Content-Type':'application/json'}})
async function settle() { for(let i=0;i<8;i++) await new Promise(done=>setTimeout(done,0)); await nextTick() }
let dispose:(()=>void)|undefined
afterEach(()=>{dispose?.();dispose=undefined;vi.unstubAllGlobals();document.body.innerHTML=''})
function mount(props:Record<string,unknown>, choose=vi.fn()) { const host=document.createElement('div');document.body.append(host);const state=reactive(props);const app=createApp({render:()=>h(Panel,{...state,projectId:'p',groupId:state.groupId as string || 'g',onChoose:choose})});app.mount(host);dispose=()=>app.unmount();return {host,state,choose} }
function clickText(host:HTMLElement,text:string) {const button=Array.from(host.querySelectorAll('button')).find(b=>b.textContent===text);expect(button).toBeTruthy();button!.click()}
describe('knowledge labels and errors',()=>{
  it('translates known kinds in place and preserves unknown extension labels',async()=>{
    setLocale('zh-CN')
    const detail={...version(),items:['character','relationship','future_kind'].map((kind,index)=>({id:`i${index}`,kind,key:`key${index}`,value:'value',certainty:'explicit',evidence:[],supersedes:[],visibility_sequence:0}))}
    vi.stubGlobal('fetch',vi.fn(async(url:string)=>response(url.includes('/branches?')?{items:[branch],total:1}:url.includes('?')?{items:[{...version(),item_count:3,inferred_count:0}],total:1}:detail)))
    const {host}=mount({branchId:'b',versionId:'v'})
    await settle();clickText(host,'查看');await nextTick()
    const kinds=()=>Array.from(host.querySelectorAll('.knowledge-item small')).map(item=>item.textContent)
    expect(kinds()).toEqual(['人物','关系','future_kind'])
    setLocale('en');await nextTick();expect(kinds()).toEqual(['Character','Relationship','future_kind'])
    setLocale('zh-CN')
  })
  it('localizes known knowledge API failures and keeps unknown server diagnostics',async()=>{
    const codes=['VERSION_REQUIRED','SNAPSHOT_REQUIRED','PREDECESSOR_INVALID','BASELINE_MISMATCH','CHECKPOINT_REQUIRED','EVIDENCE_INVALID','PUBLICATION_FAILED']
    for(const locale of ['zh-CN','en'] as const) {
      setLocale(locale)
      for(const suffix of codes) {
        const error=await parseApiError(new Response(JSON.stringify({detail:{code:`KNOWLEDGE_${suffix}`,message:'server diagnostic'}}),{status:422}))
        expect(error.message).not.toBe('server diagnostic');expect(error.message).not.toContain('workflow.error_')
      }
    }
    const unknown=await parseApiError(new Response(JSON.stringify({detail:{code:'KNOWLEDGE_FUTURE',message:'extension diagnostic'}}),{status:422}))
    expect(unknown.message).toBe('extension diagnostic');setLocale('zh-CN')
  })
})
describe('explicit knowledge baselines',()=>{
  it('never selects latest, previews before explicitly applying a version, and respects locks',async()=>{
    setLocale('zh-CN')
    vi.stubGlobal('fetch',vi.fn(async(url:string)=>response(url.includes('/branches?')?{items:[branch],total:1}:url.includes('?')?{items:[{...version(),item_count:0,inferred_count:0}],total:1}:version())))
    const {host,choose,state}=mount({branchId:'b',versionId:'',baseline:true,locked:false})
    await settle();expect(choose).not.toHaveBeenCalled()
    const options=host.querySelectorAll('.knowledge-picker-options');(options[1]?.querySelectorAll('button')[1] as HTMLButtonElement).click()
    await settle();expect(choose).not.toHaveBeenCalled()
    ;(host.querySelector('[data-knowledge-baseline]') as HTMLButtonElement).click();expect(choose).toHaveBeenLastCalledWith('b','v')
    state.locked=true;await nextTick();expect((host.querySelector('[data-knowledge-baseline]') as HTMLButtonElement).disabled).toBe(true)
  })
  it('creates a named branch but requires choosing its genesis version',async()=>{
    const fetcher=vi.fn(async(url:string,init?:RequestInit)=>response(init?.method==='POST'?{branch,version:version()}:url.includes('/branches?')?{items:[branch],total:1}:{items:[{...version(),item_count:0,inferred_count:0}],total:1}))
    vi.stubGlobal('fetch',fetcher)
    const {host,choose}=mount({baseline:true})
    await settle();clickText(host,'查看');await nextTick()
    const input=host.querySelector('[data-knowledge-branch-name]') as HTMLInputElement;input.value='Story';input.dispatchEvent(new Event('input',{bubbles:true}))
    await nextTick();(host.querySelector('.knowledge-create') as HTMLFormElement).dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}));await settle()
    expect(fetcher.mock.calls.find(call=>call[1]?.method==='POST')?.[1]?.body).toBe(JSON.stringify({name:'Story'}))
    expect(choose).toHaveBeenCalledWith('b','');expect(choose).not.toHaveBeenCalledWith('b','v');expect(host.querySelector('[role=alert]')).toBeNull()
  })
  it('ignores delayed responses after changing groups or suspending the panel',async()=>{
    let resolve!:(value:Response)=>void
    vi.stubGlobal('fetch',vi.fn(()=>new Promise<Response>(done=>{resolve=done})))
    const {host,state}=mount({branchId:'b',versionId:'v'})
    state.suspended=true;await nextTick();resolve(response({items:[branch],total:1}));await settle()
    expect(host.textContent).not.toContain('Main');expect(host.querySelector('[data-knowledge-baseline]')).toBeNull()
  })
})
