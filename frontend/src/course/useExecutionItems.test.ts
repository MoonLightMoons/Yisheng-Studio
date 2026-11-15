import { describe, it, expect, vi, afterEach } from 'vitest'
import { useExecutionItems } from './useExecutionItems'
import { courseRequest } from './api'
vi.mock('./api',()=>({courseRequest:vi.fn()}))
const request=vi.mocked(courseRequest)
const page=(offset:number,name='audio')=>({items:[{audio_id:name,audio_name:name,run_id:null,status:'completed',index:offset}],total:240,limit:100,offset})
const deferred=()=>{let resolve!:(value:unknown)=>void;let reject!:(reason:unknown)=>void;const promise=new Promise((res,rej)=>{resolve=res;reject=rej});return{promise,resolve,reject}}
afterEach(()=>vi.resetAllMocks())
describe('execution item pagination',()=>{
 it('requests at most 100 rows and polling retains the selected page',async()=>{
  request.mockResolvedValueOnce(page(0)).mockResolvedValueOnce(page(100)).mockResolvedValueOnce(page(100))
  const items=useExecutionItems('/projects/p/executions',vi.fn());items.select('execution')
  await items.load();await items.load(100);await items.load()
  expect(request.mock.calls.map(call=>call[0])).toEqual(['/projects/p/executions/execution/items?limit=100&offset=0','/projects/p/executions/execution/items?limit=100&offset=100','/projects/p/executions/execution/items?limit=100&offset=100'])
  expect(items.page.value.offset).toBe(100);expect(items.page.value.total).toBe(240)
 })
 it('resets to the first page when execution changes and ignores old successes and errors',async()=>{
  const old=deferred(),current=deferred(),oldError=deferred(),error=vi.fn()
  request.mockReturnValueOnce(old.promise).mockReturnValueOnce(current.promise).mockReturnValueOnce(oldError.promise).mockResolvedValueOnce(page(0,'newest'))
  const items=useExecutionItems('/projects/p/executions',error);items.select('old');const oldLoad=items.load(100)
  items.select('new');expect(items.page.value.offset).toBe(0);expect(items.page.value.items).toEqual([])
  const newLoad=items.load();current.resolve(page(0,'new'));await newLoad;old.resolve(page(100,'old'));await oldLoad
  expect(items.page.value.items[0]?.audio_id).toBe('new')
  const oldFailure=items.load(100);items.select('newest');await items.load();oldError.reject(new Error('old failure'));await oldFailure
  expect(error).not.toHaveBeenCalled();expect(items.page.value.items[0]?.audio_id).toBe('newest')
 })
 it('does not let an earlier page response replace a later selection and preserves pending page for polls',async()=>{
  const first=deferred(),second=deferred();request.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise).mockResolvedValueOnce(page(200,'polled'))
  const items=useExecutionItems('/executions',vi.fn());items.select('id');const initial=items.load(0),later=items.load(200)
  await items.load();second.resolve(page(200,'later'));await later;first.resolve(page(0,'initial'));await initial
  expect(request.mock.calls[2]?.[0]).toBe('/executions/id/items?limit=100&offset=200');expect(items.page.value.items[0]?.audio_id).toBe('polled')
 })
 it('ignores responses after disposal',async()=>{
  const pending=deferred();request.mockReturnValue(pending.promise);const items=useExecutionItems('/executions',vi.fn());items.select('id');const loading=items.load();items.dispose();pending.resolve(page(0));await loading;expect(items.page.value.items).toEqual([])
 })
})
