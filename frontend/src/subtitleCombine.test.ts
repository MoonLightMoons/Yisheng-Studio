import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick, type App } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import WorkflowEditor from './components/WorkflowEditor.vue'
import catalog from './workflow/subtitleCapabilities.fixture.json'
import older from './workflow/knowledgeCapabilities.fixture.json'
import { readCapabilities, supportsWorkflowFeatures } from './workflow/capabilities'
import { createNodeRegistry } from './workflow/nodeRegistry'
import { copySelection, parseWorkflowFile, preparePaste, serializeWorkflow } from './workflow/editorTransfer'
import { emptySettings, runFixture } from './workflow/fixtures'
import { useWorkflowStore, workflowErrorLabel, workflowNodeFieldsY, workflowPortY, type WorkflowDocument, type WorkflowDocumentInput } from './stores/workflow'
import { settingsCache } from './composables/globalSettings'
import { setLocale } from './i18n'

const registry = () => createNodeRegistry(readCapabilities(structuredClone(catalog)))
const response = (value: unknown) => new Response(JSON.stringify(value), { headers: { 'Content-Type': 'application/json' } })
const bilingual = `${'日本語の字幕\nEnglish subtitles\n'.repeat(500)}<script>unsafe()</script>\n<img src=x onerror=unsafe()>`
let app: App | undefined
let root: HTMLDivElement | undefined
async function settle() { for (let i = 0; i < 50; i++) await Promise.resolve(); await nextTick() }
afterEach(() => { app?.unmount(); root?.remove(); app = undefined; root = undefined; settingsCache.value = null; vi.restoreAllMocks(); vi.unstubAllGlobals(); setLocale('zh-CN') })

describe('subtitle composition capability contract', () => {
  it('reads the real 1.22 catalog, requires both transcript inputs and derives output compatibility from inheritance', () => {
    const r = registry()
    expect(r.capabilities.schemaVersion).toBe('1.22')
    expect(supportsWorkflowFeatures('1.22')).toBe(true)
    expect(supportsWorkflowFeatures('1.23')).toBe(false)
    expect(r.kind('subtitle_combine')).toMatchObject({ inputPorts: ['first_text', 'second_text'], requiredInputPorts: ['first_text', 'second_text'], outputPorts: ['subtitle_composition'], evaluationKind: 'processing' })
    expect(r.createDefaultConfig('subtitle_combine')).toEqual({})
    expect(r.kind('subtitle_combine')?.fields).toEqual([])
    expect(r.validateConfig('subtitle_combine', {})).toEqual([])
    expect(r.validateConfig('subtitle_combine', { order: 'first_second' })).not.toEqual([])
    expect(r.validateConfig('subtitle_combine', { separator: '/' })).not.toEqual([])
    for (const port of ['first_text', 'second_text']) expect(r.portsCompatible('transcript', port)).toBe(true)
    expect(r.capabilities.dataTypes.find(type => type.id === 'subtitle_composition')?.parentTypeId).toBe('transcript')
    expect(r.portsCompatible('subtitle_composition', 'transcript')).toBe(true)
    expect(r.portsCompatible('audio', 'first_text')).toBe(false)
    expect(createNodeRegistry(readCapabilities(structuredClone(older))).has('subtitle_combine')).toBe(false)
    expect(workflowPortY('subtitle_combine', 'second_text', 'input', r)).toBeGreaterThan(workflowPortY('subtitle_combine', 'first_text', 'input', r)!)
    expect(workflowNodeFieldsY('subtitle_combine', r)).toBeGreaterThan(workflowPortY('subtitle_combine', 'second_text', 'input', r)!)
  })

  it('round trips empty config and both input edges through portable JSON and clipboard without changing the original', () => {
    const r = registry()
    const nodes = ['asr', 'asr', 'subtitle_combine', 'text_output'].map((type, index) => ({ id: `node_${index}`, type, config: r.createDefaultConfig(type), position: { x: index * 400, y: 100 } }))
    const graph: WorkflowDocumentInput = { nodes, edges: [
      { id: 'first', source: 'node_0', source_port: 'transcript', target: 'node_2', target_port: 'first_text' },
      { id: 'second', source: 'node_1', source_port: 'transcript', target: 'node_2', target_port: 'second_text' },
      { id: 'result', source: 'node_2', source_port: 'subtitle_composition', target: 'node_3', target_port: 'transcript' },
    ] }
    const before = structuredClone(graph)
    const text = serializeWorkflow(graph, r)
    expect(JSON.parse(text).schema_version).toBe('4.0')
    expect(parseWorkflowFile(text, r)).toEqual(graph)
    const pasted = preparePaste(copySelection(graph, nodes.map(node => node.id), r), graph, r)
    expect(pasted.nodes.find(node => node.type === 'subtitle_combine')?.config).toEqual({})
    expect(pasted.edges.map(edge => [edge.source_port, edge.target_port])).toEqual(graph.edges.map(edge => [edge.source_port, edge.target_port]))
    expect(pasted.nodes.every(node => !nodes.some(original => original.id === node.id))).toBe(true)
    expect(graph).toEqual(before)
    const swapped = structuredClone(graph)
    swapped.edges[0]!.source = 'node_1'
    swapped.edges[1]!.source = 'node_0'
    const imported = parseWorkflowFile(serializeWorkflow(swapped, r), r)
    expect(imported.nodes[2]!.config).toEqual({})
    expect(imported.edges.filter(edge => edge.target === 'node_2').map(edge => [edge.target_port, edge.source])).toEqual([['first_text', 'node_1'], ['second_text', 'node_0']])
  })

  it('keeps future node names and transcript subtypes compatible through the same registry', () => {
    const value = structuredClone(catalog)
    value.workflow.nodes.find(node => node.type === 'subtitle_combine')!.type = 'future_composer'
    const r = createNodeRegistry(readCapabilities(value))
    expect(r.createDefaultConfig('future_composer')).toEqual({})
    expect(r.portsCompatible('subtitle_composition', 'transcript')).toBe(true)
    expect(workflowErrorLabel({ code: 'FUTURE_SUBTITLE_ERROR', message: 'extension error' })).toBe('extension error')
  })

  it.each(['SUBTITLE_SOURCE_MISMATCH', 'SUBTITLE_INPUT_EMPTY', 'SUBTITLE_SEGMENTS_MISMATCH', 'SUBTITLE_TIMESTAMPS_MISMATCH', 'SUBTITLE_TEXT_LIMIT_EXCEEDED'])('localizes %s while preserving unknown error fallback', code => {
    const error = { code, message: 'backend diagnostic' }
    const chinese = workflowErrorLabel(error)
    setLocale('en')
    const english = workflowErrorLabel(error)
    expect(chinese).not.toBe(error.message)
    expect(english).not.toBe(error.message)
    expect(english).not.toBe(chinese)
  })
})

function setup() {
  const pinia = createPinia(); setActivePinia(pinia)
  let savedDocument = { schema_version: '4.0', ...structuredClone(catalog.workflow.default_graph), project_id: 'p1', revision: 1, workflow_revision: 1, updated_at: '' } as WorkflowDocument
  let count = 0
  const saves: unknown[] = []
  const fetcher = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    if (path.endsWith('/capabilities')) return response(catalog)
    if (path.endsWith('/settings')) return response(emptySettings())
    if (path.endsWith('/workflow')) {
      if (init?.method === 'PUT') { const body = JSON.parse(String(init.body)); saves.push(body); savedDocument = { ...savedDocument, nodes: body.nodes, edges: body.edges, revision: savedDocument.revision + 1, workflow_revision: savedDocument.workflow_revision + 1 } }
      return response(savedDocument)
    }
    if (path.endsWith('/workflow-runs/plan')) return response({ valid: true, execute_node_ids: savedDocument.nodes.filter(node => ['subtitle_combine', 'text_preview', 'text_output'].includes(node.type)).map(node => node.id), reuse_node_ids: savedDocument.nodes.filter(node => node.type === 'asr').map(node => node.id), skipped_node_ids: ['input'], issues: [] })
    if (path.endsWith('/workflow-runs') && init?.method === 'POST') return response(runFixture({ id: `run-${++count}`, project_id: 'p1', audio_id: 'a1', source_node_id: 'input', workflow_revision: savedDocument.workflow_revision, status: 'completed', created_at: '', started_at: null, finished_at: null, cancel_requested: false, error: null, workflow: savedDocument, nodes: savedDocument.nodes.map(node => ({ node_id: node.id, node_type: node.type, config: node.config, status: 'completed', started_at: null, finished_at: null, error: null, artifact: null, ...(node.type === 'text_preview' ? { preview: { renderer: 'text', content_url: '/api/v1/subtitle/preview/content', media_type: 'text/plain' } } : {}) })) }))
    if (path.endsWith('/preview/content')) return new Response(bilingual)
    return response({ items: [], total: 0, limit: 30, offset: 0 })
  })
  vi.stubGlobal('fetch', fetcher); vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1)); vi.stubGlobal('cancelAnimationFrame', vi.fn())
  root = document.createElement('div'); document.body.append(root)
  app = createApp(WorkflowEditor, { projectId: 'p1', audioId: 'a1', audioName: 'voice.wav', audios: [{ id: 'a1', source: { original_name: 'voice.wav', language: 'ja', size_bytes: 12 } }] }).use(pinia)
  app.mount(root)
  return { store: useWorkflowStore(), fetcher, saves }
}

describe('catalog-driven subtitle combine editor', () => {
  it('uses port wiring for order, reverse-connects each input and reuses text preview and rerun UI', async () => {
    const { store, fetcher, saves } = setup(); await settle()
    store.removeNode('output')
    const add = (type: string) => { store.addNode(type); return store.selectedNodeId! }
    const first = add('asr'), second = add('asr'), combine = add('subtitle_combine'), preview = add('text_preview'), output = add('text_output')
    await settle()
    const view = root!.querySelector(`[data-node-id="${combine}"]`)!
    expect(view.querySelector('[data-field=order]')).toBeNull()
    expect(view.querySelector('.node-config-fields')).toBeNull()
    expect(view.querySelectorAll('[data-port-direction=input]')).toHaveLength(2)
    expect(view.textContent).toContain('第一路字幕')
    expect(view.textContent).toContain('第二路字幕')
    expect(view.textContent).toContain('组合字幕')
    setLocale('en'); await settle()
    expect(view.textContent).toContain('Subtitle combine')
    expect(view.textContent).not.toContain('Display order')
    expect(view.textContent).toContain('First subtitles')
    expect(view.textContent).toContain('Second subtitles')
    expect(view.textContent).toContain('Combined subtitles')
    expect(view.textContent).not.toContain('第一路字幕')
    const connect = vi.spyOn(store, 'connect')
    for (const [port, upstream] of [['first_text', first], ['second_text', second]]) {
      view.querySelector(`[data-port-id="${port}"]`)!.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, button: 0 }))
      root!.querySelector(`[data-node-id="${upstream}"] [data-port-direction=output]`)!.dispatchEvent(new MouseEvent('pointerup', { bubbles: true, button: 0 }))
      expect(connect).toHaveBeenLastCalledWith(upstream, combine, 'transcript', port)
    }
    expect(store.draft.edges.filter(edge => edge.target === combine).map(edge => edge.target_port)).toEqual(['first_text', 'second_text'])
    // Changing which upstream enters each socket is the only display-order operation.
    for (const [port, upstream] of [['first_text', second], ['second_text', first]]) {
      view.querySelector(`[data-port-id="${port}"]`)!.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, button: 0 }))
      root!.querySelector(`[data-node-id="${upstream}"] [data-port-direction=output]`)!.dispatchEvent(new MouseEvent('pointerup', { bubbles: true, button: 0 }))
    }
    expect(store.draft.edges.filter(edge => edge.target === combine).map(edge => [edge.target_port, edge.source])).toEqual([['first_text', second], ['second_text', first]])
    for (const id of [first, second]) expect(store.connect('input', id, 'audio', 'audio')).toBe(true)
    for (const id of [preview, output]) expect(store.connect(combine, id, 'subtitle_composition', 'transcript')).toBe(true)
    await store.save(); await store.startRun(); await settle()
    expect(store.run, store.error + JSON.stringify(store.validationIssues)).not.toBeNull()
    expect((saves[0] as WorkflowDocumentInput).nodes.find(node => node.id === combine)?.config).toEqual({})
    expect((saves[0] as WorkflowDocumentInput).edges.filter(edge => edge.target === combine).map(edge => [edge.target_port, edge.source])).toEqual([['first_text', second], ['second_text', first]])
    const previewView = root!.querySelector(`[data-node-id="${preview}"] .node-preview`)!
    expect(previewView.querySelector('pre')?.textContent).toBe(bilingual)
    expect(previewView.querySelector('script, img')).toBeNull()
    const sourceRunId = store.run!.id
    view.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 150, clientY: 150 })); await settle()
    root!.querySelector<HTMLButtonElement>('[data-rerun-node]')!.click(); await settle()
    const planRequest = fetcher.mock.calls.find(([url]) => String(url).endsWith('/plan'))!
    expect(JSON.parse(String(planRequest[1]!.body))).toEqual({ workflow_revision: store.document!.workflow_revision, rerun: { source_run_id: sourceRunId, from_node_id: combine } })
    root!.querySelector<HTMLButtonElement>('[data-rerun-submit]')!.click(); await settle()
    const runs = fetcher.mock.calls.filter(([url, init]) => String(url).endsWith('/workflow-runs') && init?.method === 'POST')
    expect(JSON.parse(String(runs[runs.length - 1]![1]!.body))).toEqual({ workflow_revision: store.document!.workflow_revision, request_id: expect.any(String), rerun: { source_run_id: sourceRunId, from_node_id: combine } })
  })
})
