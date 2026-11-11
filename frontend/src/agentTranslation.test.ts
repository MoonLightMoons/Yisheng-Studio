import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, reactive, type App } from 'vue'
import NodeGroupTextInput, { type ResultSelection } from './components/NodeGroupTextInput.vue'
import AgentRunReport from './components/AgentRunReport.vue'
import { setLocale } from './i18n'
let app: App | undefined
let root: HTMLDivElement
async function settle() { for (let i = 0; i < 30; i++) await Promise.resolve(); await nextTick() }
function ref(audio_id: string): ResultSelection { return { audio_id, run_id: `run-${audio_id}`, node_id: 'recognize', port: 'transcript', text_sha256: 'abc' } }
const candidate = (audio: string) => ({ ...ref(audio), node_label: 'Recognition', completed_at: null, source_node_id: 'input', language: 'ja' })
const payload = () => ({ group_id: 'g', group_revision: 3, audio_ids: ['b', 'a'], total_members: 2, members: ['b', 'a'].map(audio_id => ({ audio_id, display_name: audio_id, candidates: [candidate(audio_id)], reason: null })) })
function mount() {
  const props = reactive({ projectId: 'p', groups: {}, groupId: 'g', selections: [] as ResultSelection[], locked: false })
  root = document.createElement('div'); document.body.append(root)
  const update = vi.fn((groupId: string, selections: ResultSelection[]) => { props.groupId = groupId; props.selections = selections })
  app = createApp({ render: () => h(NodeGroupTextInput, { ...props, onUpdate: update }) }); app.mount(root)
  return { props, update }
}
afterEach(() => { app?.unmount(); root?.remove(); vi.unstubAllGlobals(); setLocale('zh-CN') })
describe('explicit group historical results', () => {
  it('never selects latest and persists explicit references in group order', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify(payload())))
    vi.stubGlobal('fetch', fetcher); const { props, update } = mount(); await settle()
    expect(update).not.toHaveBeenCalled(); expect(fetcher).toHaveBeenCalledTimes(1)
    expect(String(fetcher.mock.calls[0]![0])).toContain('/audio-groups/g/result-candidates?type_id=transcript')
    for (const audio of ['a', 'b']) { const select = root.querySelector<HTMLSelectElement>(`[data-result-audio="${audio}"]`)!; select.value = select.options[1]!.value; select.dispatchEvent(new Event('change', { bubbles: true })); await settle() }
    expect(props.selections).toEqual([ref('b'), ref('a')]); expect(fetcher).toHaveBeenCalledTimes(1)
  })
  it('localizes known candidate node types and preserves extensions and old DTO labels', async () => {
    const value = payload()
    Object.assign(value.members[0]!.candidates[0]!, { node_type: 'asr', node_label: '语音识别（Mock）' })
    Object.assign(value.members[1]!.candidates[0]!, { node_type: 'custom_extension', node_label: 'Extension label' })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(value)))); mount(); await settle()
    setLocale('en'); await settle()
    expect(root.querySelector('[data-result-audio="b"]')!.textContent).toContain('Mock speech recognition')
    expect(root.querySelector('[data-result-audio="a"]')!.textContent).toContain('Extension label')
    expect(root.textContent).not.toContain('语音识别（Mock）')
  })
  it('shows request failure without changing frozen selections or starting work', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response('', { status: 503 })); vi.stubGlobal('fetch', fetcher)
    const { props, update } = mount(); props.selections = [ref('a')]; await settle()
    expect(root.querySelector('[role="alert"]')).not.toBeNull(); expect(update).not.toHaveBeenCalled(); expect(props.selections).toEqual([ref('a')]); expect(fetcher).toHaveBeenCalledTimes(1)
  })
  it('keeps stale references visible and blocks editing while locked', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(payload())))); const { props, update } = mount()
    props.selections = [{ ...ref('a'), run_id: 'old-run' }]; props.locked = true; await settle()
    expect(root.textContent).toContain('old-run'); expect(root.querySelector<HTMLSelectElement>('[data-result-audio="a"]')!.disabled).toBe(true); expect(update).not.toHaveBeenCalled()
  })
  it('pages historical runs without dropping saved references', async () => {
    const first = payload(); first.members.forEach(member => Object.assign(member, { total_runs: 201 }))
    const second = { ...payload(), members: payload().members.map(member => ({ ...member, candidates: [], total_runs: 201 })) }
    const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify(first))).mockResolvedValueOnce(new Response(JSON.stringify(second)))
    vi.stubGlobal('fetch', fetcher); const { props, update } = mount(); props.selections = [ref('a')]; await settle()
    const buttons = root.querySelectorAll<HTMLButtonElement>('.node-group-actions button'); buttons[1]!.click(); await settle()
    expect(String(fetcher.mock.calls[1]![0])).toContain('offset=20'); expect(props.selections).toEqual([ref('a')]); expect(update).not.toHaveBeenCalled(); expect(root.textContent).toContain('run-a')
  })
  it('preserves choices across member pages and orders them by the complete group', async () => {
    const audio_ids = Array.from({ length: 21 }, (_, index) => `audio-${index}`)
    const page = (audio: string) => ({ group_id: 'g', group_revision: 1, audio_ids, total_members: 21, members: [{ audio_id: audio, display_name: audio, candidates: [candidate(audio)], reason: null }] })
    const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify(page('audio-0')))).mockResolvedValueOnce(new Response(JSON.stringify(page('audio-20'))))
    vi.stubGlobal('fetch', fetcher); const { props } = mount(); props.selections = [ref('audio-0')]; await settle()
    const next = [...root.querySelectorAll<HTMLButtonElement>('.node-group-actions button')].find(button => button.textContent === '下一组成员')!; next.click(); await settle()
    const select = root.querySelector<HTMLSelectElement>('[data-result-audio="audio-20"]')!; select.value = select.options[1]!.value; select.dispatchEvent(new Event('change', { bubbles: true })); await settle()
    expect(props.selections).toEqual([ref('audio-0'), ref('audio-20')]); expect(String(fetcher.mock.calls[1]![0])).toContain('member_offset=20')
  })
  it('recovers from oversized candidate pages through an explicit smaller page', async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ detail: { code: 'RESULT_CANDIDATES_TOO_LARGE', message: 'oversized' } }), { status: 422 })).mockResolvedValueOnce(new Response(JSON.stringify(payload())))
    vi.stubGlobal('fetch', fetcher); const { update } = mount(); await settle()
    expect(root.textContent).toContain('结果过多'); expect(String(fetcher.mock.calls[0]![0])).toContain('limit=20')
    const size = root.querySelector<HTMLSelectElement>('[data-result-page-size]')!; size.value = '5'; size.dispatchEvent(new Event('change', { bubbles: true })); await settle()
    expect(fetcher).toHaveBeenCalledTimes(2); expect(String(fetcher.mock.calls[1]![0])).toContain('limit=5'); expect(root.querySelector('[role="alert"]')).toBeNull(); expect(update).not.toHaveBeenCalled()
  })
  it('identifies a missing member without starting recognition', async () => {
    const value = payload(); value.members[0]!.candidates = []; value.members[0]!.reason = 'NO_COMPLETED_TRANSCRIPT' as any
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify(value))); vi.stubGlobal('fetch', fetcher)
    mount(); await settle(); expect(root.textContent).toContain('本页无已完成文本结果'); expect(root.querySelector('[data-result-audio="b"]')).not.toBeNull(); expect(fetcher).toHaveBeenCalledTimes(1)
  })
  it('isolates late responses after changing groups', async () => {
    let resolve!: (value: Response) => void
    vi.stubGlobal('fetch', vi.fn().mockImplementationOnce(() => new Promise<Response>(done => { resolve = done })).mockResolvedValueOnce(new Response(JSON.stringify({ group_id: 'new', group_revision: 1, audio_ids: [], total_members: 0, members: [] }))))
    const { props } = mount(); props.groupId = 'new'; await settle(); resolve(new Response(JSON.stringify(payload()))); await settle()
    expect(root.querySelector('[data-result-audio]')).toBeNull()
  })
})
describe('agent report presentation', () => {
  it('summarizes bounded stages and keeps sources collapsed through locale changes', async () => {
    root = document.createElement('div'); document.body.append(root)
    app = createApp({ render: () => h(AgentRunReport, { report: { stage: 'review', request_count: 4, review_rounds: 1, issues_found: 2, memory_version: 'v3', memory_item_count: 5, memory_items: [{ kind: 'term', key: 'name', value: '译名', evidence: [{ source_id: 'a', segment_id: 's1', quote: '原文证据' }] }], tool_steps: 1, retrieved_characters: 20, usage: { tokens: 4 }, source_refs: [{ run_id: 'frozen-run' }] } }) }); app.mount(root)
    expect(root.textContent).toContain('原文证据'); expect(root.textContent).toContain('记忆条目 1 / 5'); expect(root.querySelector('details')!.open).toBe(false); expect(root.querySelector('summary')!.textContent).toContain('请求 4')
    setLocale('en'); await settle(); expect(root.querySelector('summary')!.textContent).toContain('4 requests'); expect(root.textContent).toContain('frozen-run')
  })
})
