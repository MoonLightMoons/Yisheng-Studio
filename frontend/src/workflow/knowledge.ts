import { message } from '../i18n'
import { API_BASE_URL, parseApiError } from '../api'
export interface KnowledgeEvidence { source_id: string; segment_id: string; quote: string }
export interface KnowledgeItem { id: string; kind: string; key: string; value: string; certainty: 'explicit' | 'inferred'; evidence: KnowledgeEvidence[]; supersedes: string[]; visibility_sequence: number }
export interface KnowledgeBranch { id: string; group_id: string; name: string; created_at: string }
export interface KnowledgeVersion { schema_version: '1.0'; id: string; group_id: string; branch_id: string; parent_version_id: string | null; group_audio_ids: string[]; items: KnowledgeItem[]; created_at: string; origin: 'genesis' | 'agent'; source_run_id: string | null; source_audio_id: string | null; source_node_id: string | null; digest: string }
export type KnowledgeVersionSummary = Omit<KnowledgeVersion, 'items'> & { item_count: number; inferred_count: number }
export function readKnowledgeSummary(value: unknown, groupId: string, branchId: string): KnowledgeVersionSummary {
  const v = value as KnowledgeVersionSummary
  readKnowledgeVersion({ ...v, items: [] }, groupId, branchId)
  if (!Number.isInteger(v.item_count) || v.item_count < 0 || !Number.isInteger(v.inferred_count) || v.inferred_count < 0 || v.inferred_count > v.item_count) throw message('workflow.error_KNOWLEDGE_RESPONSE_INVALID')
  return v
}
export function knowledgeBase(projectId: string, groupId: string) { return `${API_BASE_URL}/projects/${encodeURIComponent(projectId)}/audio-groups/${encodeURIComponent(groupId)}/knowledge` }
export async function knowledgeRequest<T>(url: string, signal: AbortSignal, body?: unknown): Promise<T> {
  const response = await fetch(url, { signal, ...(body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }) })
  if (!response.ok) throw await parseApiError(response)
  return response.json()
}
export function readBranches(value: unknown, groupId: string): KnowledgeBranch[] {
  const page = value as { items?: KnowledgeBranch[]; total?: number }
  if (!page || !Array.isArray(page.items) || !Number.isInteger(page.total) || page.items.some(item => !item || item.group_id !== groupId || !['id', 'name', 'created_at'].every(key => typeof item[key as keyof KnowledgeBranch] === 'string'))) throw message('workflow.error_KNOWLEDGE_RESPONSE_INVALID')
  return page.items
}
export function readKnowledgeVersion(value: unknown, groupId: string, branchId: string): KnowledgeVersion {
  const v = value as KnowledgeVersion
  if (!v || v.schema_version !== '1.0' || v.group_id !== groupId || v.branch_id !== branchId || typeof v.id !== 'string' || typeof v.created_at !== 'string' || !(v.parent_version_id === null || typeof v.parent_version_id === 'string') || !Array.isArray(v.items) || v.items.some(item => !item || !['id', 'kind', 'key', 'value'].every(key => typeof item[key as keyof KnowledgeItem] === 'string') || !['explicit', 'inferred'].includes(item.certainty) || !Array.isArray(item.supersedes) || item.supersedes.some(id => typeof id !== 'string') || !Array.isArray(item.evidence) || item.evidence.some(e => !e || !['source_id', 'segment_id', 'quote'].every(key => typeof e[key as keyof KnowledgeEvidence] === 'string')))) throw message('workflow.error_KNOWLEDGE_RESPONSE_INVALID')
  return v
}
export function itemStatus(item: KnowledgeItem, items: readonly KnowledgeItem[]): 'revised' | 'conflict' | 'explicit' | 'inferred' {
  const revised = new Set(items.flatMap(entry => entry.supersedes))
  if (revised.has(item.id)) return 'revised'
  if (items.some(other => other.id !== item.id && !revised.has(other.id) && other.kind === item.kind && other.key === item.key && other.value !== item.value)) return 'conflict'
  return item.certainty
}
