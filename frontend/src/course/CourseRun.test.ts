import { describe, it, expect, vi, afterEach } from 'vitest'
import { createApp, nextTick, type App } from 'vue'
import CourseRun from './CourseRun.vue'
import { courseRequest } from './api'
import type { Execution } from './types'
vi.mock('./api',()=>({courseRequest:vi.fn(),courseDownload:vi.fn(),jsonBody:(body:unknown)=>({method:'POST',body:JSON.stringify(body)})}))
vi.mock('../components/WorkflowEditor.vue',()=>({default:{template:'<div />'}}))
const request=vi.mocked(courseRequest)
const row=(id:string,status='queued'):Execution=>({id,status,projectId:'p',workflowId:'w',version:1,execution:{},createdAt:'2026-11-15'})
const page=(items:unknown[]=[])=>({items,total:items.length,limit:20,offset:0})
const deferred=()=>{let resolve!:(value:unknown)=>void;const promise=new Promise(res=>{resolve=res});return{promise,resolve}}
let app:App,host:HTMLDivElement
async function settle(){for(let i=0;i<12;i++)await nextTick()}
async function mount(handle:(url:string)=>unknown){
 request.mockImplementation(async path=>await handle(path) as never)
 host=document.createElement('div');document.body.append(host);app=createApp(CourseRun,{projectId:'p'});app.mount(host);await settle()
}
function defaults(url:string){if(url==='/projects/p/executions?limit=20&offset=0')return page([row('a'),row('b')]);return page()}
function button(text:string){return Array.from(host.querySelectorAll('button')).find(el=>el.textContent?.trim()===text)!}
afterEach(()=>{app?.unmount();host?.remove();vi.resetAllMocks()})
describe('course execution state integration',()=>{
 it('updates the history row after detail refresh and cancellation',async()=>{
  let cancelled=false
  await mount(url=>{if(url.endsWith('/a/cancel')){cancelled=true;return row('a','cancelled')}if(url==='/projects/p/executions/a')return row('a',cancelled?'cancelled':'running');return defaults(url)})
  ;(host.querySelector('.course-history-button') as HTMLButtonElement).click();await settle()
  expect(host.querySelector('.course-history-button')?.textContent).toContain('运行中')
  button('取消运行').click();await settle()
  expect(host.querySelector('.course-history-button')?.textContent).toContain('已取消')
  expect(host.querySelectorAll('.course-history-button')[1]?.textContent).toContain('排队')
 })
 it('ignores a late detail response after selecting another execution',async()=>{
  const old=deferred()
  await mount(url=>url==='/projects/p/executions/a'?old.promise:url==='/projects/p/executions/b'?row('b','completed'):defaults(url))
  const buttons=host.querySelectorAll<HTMLButtonElement>('.course-history-button');buttons[0]!.click();await settle();buttons[1]!.click();await settle()
  old.resolve(row('a','failed'));await settle()
  expect(host.querySelector('.course-section.course-card h2')?.textContent).toContain('完成')
  expect(host.querySelectorAll('.course-history-button')[1]?.textContent).toContain('完成')
  expect(host.querySelectorAll('.course-history-button')[0]?.textContent).toContain('排队')
 })
 it('ignores cancellation completion for a previously selected execution',async()=>{
  const cancel=deferred()
  await mount(url=>url.endsWith('/a/cancel')?cancel.promise:url==='/projects/p/executions/a'?row('a','running'):url==='/projects/p/executions/b'?row('b','completed'):defaults(url))
  host.querySelector<HTMLButtonElement>('.course-history-button')!.click();await settle();button('取消运行').click();await settle()
  host.querySelectorAll<HTMLButtonElement>('.course-history-button')[1]!.click();await settle();cancel.resolve(row('a','cancelled'));await settle()
  expect(host.querySelector('.course-section.course-card h2')?.textContent).toContain('完成')
  expect(host.querySelectorAll('.course-history-button')[1]?.textContent).toContain('完成')
 })
})
