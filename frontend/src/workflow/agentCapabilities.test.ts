import { describe, expect, it } from 'vitest'
import catalog from './agentCapabilities.fixture.json'
import older from './groupCapabilities.fixture.json'
import { readCapabilities, supportsWorkflowFeatures } from './capabilities'
import { createNodeRegistry } from './nodeRegistry'
import { serializeWorkflow, parseWorkflowFile, copySelection } from './editorTransfer'
import { workflowFieldsHeight, workflowNodeSize } from '../stores/workflow'
import { libraryTypeLabel } from './nodeLibrary'
import { setLocale } from '../i18n'
import { readSettings } from '../composables/globalSettings'
const registry = () => createNodeRegistry(readCapabilities(structuredClone(catalog)))
describe('live Agent capability contract', () => {
  it('accepts the new directory and retains supported old versions', () => {
    const r = registry()
    expect(r.capabilities.schemaVersion).toBe('1.20'); expect(supportsWorkflowFeatures('1.19')).toBe(true); expect(supportsWorkflowFeatures('1.18')).toBe(true); expect(supportsWorkflowFeatures('1.21')).toBe(true); expect(supportsWorkflowFeatures('1.22')).toBe(true); expect(supportsWorkflowFeatures('1.23')).toBe(false)
    expect(readCapabilities(structuredClone(older)).schemaVersion).toBe('1.19')
    expect(r.kind('agent_translate')).toMatchObject({ agentReport: true, requiredInputPorts: ['transcript', 'llm_model'] })
    expect(r.inputPortsForNode('agent_translate')).toEqual(expect.arrayContaining(['context', 'translation_options', 'agent_options', 'group_corpus']))
    expect(r.outputPortsForNode('agent_translate')).toEqual(['transcript', 'agent_memory', 'report'])
    expect(r.kind('group_text')?.resultInput).toEqual({ kind: 'group_text', groupKey: 'group_id', selectionKey: 'selections' })
    expect(r.outputPortsForNode('group_text')).toEqual(['group_corpus', 'string'])
    expect(r.kind('group_transcript')).toMatchObject({ evaluationKind: 'processing', requiredInputPorts: ['audio', 'group_corpus'], fields: [] })
    expect(r.outputPortsForNode('group_transcript')).toEqual(['transcript'])
    expect(r.createDefaultConfig('group_transcript', true)).toEqual({})
    expect(r.portsCompatible('transcript', 'transcript')).toBe(true)
    expect(r.portsCompatible('group_corpus', 'group_corpus')).toBe(true); expect(r.portsCompatible('string', 'context')).toBe(true)
  })
  it('constructs selector arrays without exposing generic JSON controls and preserves schema 4.0', () => {
    const r = registry(); const config = r.createDefaultConfig('group_text', true)
    expect(config).toEqual({ group_id: '', selections: [] }); expect(r.validateConfig('group_text', config)).toEqual([])
    expect(workflowFieldsHeight('group_text', r, 'group')).toBe(0)
    expect(workflowNodeSize({ type: 'group_text', config }, r).width).toBeGreaterThanOrEqual(360)
    const graph = { nodes: [{ id: 'group', type: 'group_text', config: { group_id: 'g', selections: [{ audio_id: 'a', run_id: 'r', node_id: 'n', port: 'transcript', text_sha256: 'hash' }] }, position: { x: 0, y: 0 } }], edges: [] }
    const document = { ...graph, resource_snapshots: { group: { secret_corpus: 'frozen payload' } } }; const text = serializeWorkflow(document, r); expect(text).not.toContain('frozen payload'); expect(copySelection(document, ['group'], r)).not.toContain('resource_snapshots'); expect(JSON.parse(text).schema_version).toBe('4.0')
    expect(parseWorkflowFile(text, r).nodes[0]!.config).toEqual(config)
  })
  it('uses directory-declared independent options defaults in global templates', () => {
    const r = registry(); const kind = catalog.workflow.nodes.find(node => node.type === 'agent_options')!
    const config = r.createDefaultConfig('agent_options', true)
    expect(r.validateConfig('agent_options', config)).toEqual([])
    expect(Object.keys(config)).toEqual(expect.arrayContaining(['max_requests', 'max_review_rounds']))
    const settings = readSettings({ schema_version: '4.0', revision: 1, global_fields: [], global: {}, node_defaults: { agent_options: { label: kind.label, fields: kind.config.fields, config, credential_configured: false, credential_version: null } } })
    expect(settings.node_defaults.agent_options!.config).toEqual(config)
  })
  it('localizes the new library data types', () => {
    setLocale('en'); const r = registry()
    expect(libraryTypeLabel('agent_options', r)).toBe('Agent options')
    expect(libraryTypeLabel('agent_memory', r)).toBe('Story memory')
    expect(libraryTypeLabel('group_corpus', r)).toBe('Group corpus')
    setLocale('zh-CN')
  })
  it('rejects malformed result selector metadata and invalid explicit refs', () => {
    const value = structuredClone(catalog) as any; value.workflow.nodes.find((node: any) => node.type === 'group_text').presentation.result_input.selection_key = 'missing'
    expect(() => readCapabilities(value)).toThrow()
    expect(registry().validateConfig('group_text', { group_id: 'g', selections: [{ audio_id: 'a' }] })).not.toEqual([])
  })
})
