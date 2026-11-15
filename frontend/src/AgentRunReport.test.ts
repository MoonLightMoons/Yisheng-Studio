import { afterEach, expect, it } from 'vitest'
import { createApp, h, nextTick, type App } from 'vue'
import AgentRunReport from './components/AgentRunReport.vue'
import type { AgentReport } from './stores/workflow'
import { setLocale } from './i18n'
let app: App | undefined, host: HTMLElement | undefined
const report: AgentReport = { stage: 'completed', request_count: 2, review_rounds: 1, issues_found: 0, memory_version: 'v1', memory_item_count: 0, source_refs: [] }
function mount(value: AgentReport) { host = document.createElement('div'); document.body.append(host); app = createApp({ render: () => h(AgentRunReport, { report: value }) }); app.mount(host) }
afterEach(() => { app?.unmount(); host?.remove(); setLocale('zh-CN') })
it('keeps legacy reports usable without inventing suggestions', () => { mount(report); expect(host!.textContent).toContain('审校通过'); expect(host!.querySelector('.agent-suggestions')).toBeNull(); expect(host!.textContent).not.toContain('润色建议') })
it('renders passed review and advisory suggestions safely in both languages with explicit truncation counts', async () => {
  mount({ ...report, suggestion_count: 12, suggestions_truncated: true, suggestions: [{ id: '<img src=x>', reason: '<script>alert(1)</script>', category: 'style' }, { id: 'segment-2', reason: 'Equivalent wording', category: 'extension_style' }] })
  host!.querySelector<HTMLDetailsElement>('.agent-run-report')!.open = true; host!.querySelector<HTMLDetailsElement>('.agent-suggestions')!.open = true
  expect(host!.textContent).toContain('审校通过'); expect(host!.textContent).toContain('润色建议 12'); expect(host!.textContent).toContain('已展示 2 / 共 12'); expect(host!.textContent).toContain('<script>alert(1)</script>'); expect(host!.textContent).toContain('<img src=x>'); expect(host!.querySelector('img, script')).toBeNull(); expect(host!.textContent).toContain('extension_style')
  setLocale('en'); await nextTick(); expect(host!.textContent).toContain('Review passed'); expect(host!.textContent).toContain('Polishing suggestions: 12'); expect(host!.textContent).toContain('2 shown / 12 total'); expect(host!.textContent).toContain('Style'); expect(host!.querySelector<HTMLDetailsElement>('.agent-suggestions')!.open).toBe(true)
})
