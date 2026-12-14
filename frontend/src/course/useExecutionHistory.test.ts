import { describe, it, expect, vi, afterEach } from 'vitest'
import { useExecutionHistory } from './useExecutionHistory'
import { courseRequest } from './api'
import type { Execution } from './types'
vi.mock('./api',()=>({courseRequest:vi.fn()}))
const request=vi.mocked(courseRequest)
const row=(id:string,status='queued'):Execution=>({id,status,projectId:'p',workflowId:'w',version:1,execution:{}})
const page=(offset=0,items=[row('a'),row('b')])=>({items,offset,limit:20,total:40})
const deferred=()=>{let resolve!:(value:unknown)=>void;let reject!:(reason:unknown)=>void;const promise=new Promise((res,rej)=>{resolve=res;reject=rej});return{promise,resolve,reject}}
afterEach(()=>vi.resetAllMocks())
describe('course execution history',()=>{
 it('synchronizes detail and cancellation results by ID without replacing other rows or the page',async()=>{
  request.mockResolvedValue(page(20));const history=useExecutionHistory('/executions',vi.fn());await history.load(20)
  history.sync(row('b','completed'));expect(history.page.value.items.map(x=>x.status)).toEqual(['queued','completed']);expect(history.page.value.offset).toBe(20)
  history.sync(row('not-on-page','cancelled'));expect(history.page.value.items).toHaveLength(2)
  history.sync(row('a','cancelled'));expect(history.page.value.items[0]?.status).toBe('cancelled')
 })
 it('does not let an in-flight page response regress a newer detail/cancel status',async()=>{
  const pending=deferred();request.mockReturnValue(pending.promise);const history=useExecutionHistory('/executions',vi.fn());const load=history.load()
  history.sync(row('b','completed'));pending.resolve(page());await load;expect(history.page.value.items[1]?.status).toBe('completed')
 })
 it('keeps combined filters on following pages and preserves the server status projection', async () => {
  request.mockResolvedValue(page(0))
  const history = useExecutionHistory('/executions', vi.fn())
  await history.search({ workflowName: 'test & demo', status: 'queued', createdFrom: '2026-12-01' })
  expect(request).toHaveBeenLastCalledWith('/executions?limit=20&offset=0&workflowName=test+%26+demo&status=queued&createdFrom=2026-12-01')
  history.sync(row('b', 'completed'))
  expect(history.page.value.items[1]?.status).toBe('queued')
  await history.load(20)
  expect(request).toHaveBeenLastCalledWith('/executions?limit=20&offset=20&workflowName=test+%26+demo&status=queued&createdFrom=2026-12-01')
  await history.search({})
  expect(request).toHaveBeenLastCalledWith('/executions?limit=20&offset=0')
 })
 it('rejects late pages and old errors and ignores responses after disposal',async()=>{
  const old=deferred(),failure=deferred(),last=deferred(),error=vi.fn();request.mockReturnValueOnce(old.promise).mockResolvedValueOnce(page(20,[row('current')])).mockReturnValueOnce(failure.promise).mockResolvedValueOnce(page(0)).mockReturnValueOnce(last.promise)
  const history=useExecutionHistory('/executions',error);const a=history.load();await history.load(20);old.resolve(page());await a;expect(history.page.value.offset).toBe(20)
  const b=history.load(20);await history.load(0);failure.reject(new Error('old'));await b;expect(error).not.toHaveBeenCalled()
  const c=history.load(20);history.dispose();last.resolve(page(20));await c;expect(history.page.value.offset).toBe(0)
 })
})
