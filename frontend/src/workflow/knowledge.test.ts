import { describe, expect, it } from 'vitest'
import catalog from './knowledgeCapabilities.fixture.json'
import older from './agentCapabilities.fixture.json'
import { readCapabilities } from './capabilities'
import { createNodeRegistry } from './nodeRegistry'
import { copySelection, parseWorkflowFile, serializeWorkflow } from './editorTransfer'
import { itemStatus, readKnowledgeSummary, readKnowledgeVersion, type KnowledgeItem } from './knowledge'
import { workflowFieldsHeight, workflowNodeSize } from '../stores/workflow'
const registry = () => createNodeRegistry(readCapabilities(structuredClone(catalog)))
describe('knowledge capability and portable bindings', () => {
  it('reads real 1.21 catalog and retains old Agent graph contracts', () => {
    const r = registry()
    expect(r.capabilities.schemaVersion).toBe('1.21')
    expect(r.kind('group_knowledge')?.memoryInput).toEqual({ groupKey:'group_id', branchKey:'branch_id', versionKey:'version_id' })
    expect(r.validateConfig('group_knowledge', { group_id:'', branch_id:'', version_id:'' })).toEqual([])
    expect(r.inputPortsForNode('agent_translate')).toContain('group_knowledge')
    expect(r.outputPortsForNode('agent_translate')).toContain('knowledge_draft')
    expect(r.createDefaultConfig('agent_options', true).max_tool_steps).toBe(8)
    expect(r.createDefaultConfig('agent_options', false).max_tool_steps).toBe(2)
    expect(r.kind('agent_options')?.fields.find(field => field.key === 'max_tool_steps')?.maximum).toBe(64)
    expect(workflowFieldsHeight('group_knowledge', r)).toBe(0)
    expect(workflowNodeSize({ type:'group_knowledge' }, r).width).toBeGreaterThanOrEqual(360)
    const old = createNodeRegistry(readCapabilities(structuredClone(older)))
    expect(old.kind('group_text')?.resultInput).toBeTruthy()
    expect(old.kind('agent_translate')?.agentReport).toBe(true)
  })
  it('strips every resource ref without leaking knowledge data or changing source graph', () => {
    const r = registry(), graph = { nodes:[{ id:'knowledge_1', type:'group_knowledge', config:{ group_id:'g', branch_id:'b', version_id:'v' }, position:{x:0,y:0} }], edges:[] }
    for (const text of [serializeWorkflow(graph,r), copySelection(graph,['knowledge_1'],r)]) {
      expect(JSON.parse(text).nodes[0].config).toEqual({ group_id:'', branch_id:'', version_id:'' })
      expect(JSON.parse(text).schema_version).toBe('4.0')
    }
    expect(parseWorkflowFile(serializeWorkflow(graph,r),r).nodes[0]!.config.version_id).toBe('')
    expect(graph.nodes[0]!.config.version_id).toBe('v')
  })
  it('accepts a resource extension under another node type through metadata alone', () => {
    const value = structuredClone(catalog)
    const node = value.workflow.nodes.find(node => node.type === 'group_knowledge')!
    node.type = 'future_knowledge_source'
    const r = createNodeRegistry(readCapabilities(value))
    expect(r.kind('future_knowledge_source')?.memoryInput?.versionKey).toBe('version_id')
    expect(workflowFieldsHeight('future_knowledge_source', r)).toBe(0)
    expect(r.validateConfig('future_knowledge_source', { group_id:'', branch_id:'', version_id:'' })).toEqual([])
  })
  it('rejects broken metadata instead of assuming field purposes', () => {
    const value = structuredClone(catalog)
    const node = value.workflow.nodes.find(node => node.type === 'group_knowledge')!
    ;(node.presentation as unknown as {memory_input:{version_key:string}}).memory_input.version_key = 'missing'
    expect(() => readCapabilities(value)).toThrow()
  })
})
const item = (id:string, value:string, supersedes:string[]=[]):KnowledgeItem => ({id,kind:'term',key:'name',value,certainty:'explicit',evidence:[],supersedes,visibility_sequence:0})
describe('knowledge evidence status', () => {
  it('shows conflicting active statements, revised entries and inferred entries separately', () => {
    const a=item('a','A'), b=item('b','B'), c=item('c','C',['a','b']), d={...item('d','D'),key:'other',certainty:'inferred' as const}
    expect(itemStatus(a,[a,b])).toBe('conflict')
    expect(itemStatus(a,[a,b,c,d])).toBe('revised')
    expect(itemStatus(c,[a,b,c,d])).toBe('explicit')
    expect(itemStatus(d,[a,b,c,d])).toBe('inferred')
  })
  it('rejects cross-group and malformed evidence responses', () => {
    expect(() => readKnowledgeVersion({group_id:'other'},'g','b')).toThrow()
    expect(() => readKnowledgeSummary({schema_version:'1.0',id:'v',group_id:'g',branch_id:'b',created_at:'2026-11-11',parent_version_id:null,item_count:1,inferred_count:2},'g','b')).toThrow()
  })
})
