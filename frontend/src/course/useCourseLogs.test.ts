import { describe, it, expect, vi, afterEach } from 'vitest'
import { useCourseLogs } from './useCourseLogs'
import { courseRequest } from './api'
vi.mock('./api',()=>({courseRequest:vi.fn()}))
const request=vi.mocked(courseRequest)
const deferred=()=>{let resolve!:(value:unknown)=>void;let reject!:(reason:unknown)=>void;const promise=new Promise((res,rej)=>{resolve=res;reject=rej});return{promise,resolve,reject}}
const page=(seq=100,more=true)=>({available:true,events:[{seq,timestamp:'now',level:'info',event:'done'}],next_after_seq:seq,next_before_seq:seq,has_more:more,last_seq:202,complete:true,integrity:'ok',truncated:false,write_error:false,policy:null})
afterEach(()=>vi.resetAllMocks())
describe('course log pages',()=>{
 it('starts at sequence zero, follows server cursor with bounded pages, and restarts',async()=>{
  request.mockResolvedValueOnce(page()).mockResolvedValueOnce(page(202,false)).mockResolvedValueOnce(page())
  const logs=useCourseLogs(vi.fn());logs.select('/run');await logs.load(true);await logs.load();
  expect(logs.page.value?.events.map(e=>e.seq)).toEqual([202]);expect(logs.page.value?.has_more).toBe(false)
  await logs.load(true)
  expect(request.mock.calls.map(c=>c[0])).toEqual(['/run/logs?limit=100&after_seq=0','/run/logs?limit=100&after_seq=100','/run/logs?limit=100&after_seq=0'])
 })
 it('resets on run change and rejects old successes without clearing the new loading state',async()=>{
  const old=deferred(),current=deferred();request.mockReturnValueOnce(old.promise).mockReturnValueOnce(current.promise)
  const logs=useCourseLogs(vi.fn());logs.select('/old');const a=logs.load();expect(logs.loading.value).toBe(true)
  logs.select('/new');expect(logs.page.value).toBeNull();expect(logs.loading.value).toBe(false);const b=logs.load()
  old.resolve(page());await a;expect(logs.page.value).toBeNull();expect(logs.loading.value).toBe(true)
  current.resolve(page(5,false));await b;expect(logs.page.value?.events[0]?.seq).toBe(5);expect(logs.loading.value).toBe(false)
 })
 it('ignores stale run errors and disposal, deduplicates pending requests',async()=>{
  const old=deferred(),current=deferred(),error=vi.fn();request.mockReturnValueOnce(old.promise).mockReturnValueOnce(current.promise)
  const logs=useCourseLogs(error);logs.select('/old');const a=logs.load();await logs.load();expect(request).toHaveBeenCalledTimes(1)
  logs.select('/new');const b=logs.load();old.reject(new Error('stale'));await a;expect(error).not.toHaveBeenCalled()
  logs.dispose();current.resolve(page());await b;expect(logs.page.value).toBeNull()
 })
 it('reports current request failures and permits retry from unchanged cursor',async()=>{
  const error=vi.fn();request.mockResolvedValueOnce(page()).mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(page(202,false))
  const logs=useCourseLogs(error);logs.select('/run');await logs.load();await logs.load();expect(error).toHaveBeenCalledOnce();expect(logs.loading.value).toBe(false);await logs.load()
  expect(request.mock.calls[2]?.[0]).toBe('/run/logs?limit=100&after_seq=100')
 })
})
