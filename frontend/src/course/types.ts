import type { WorkflowDocument, WorkflowNode, WorkflowEdge, AgentReport } from '../stores/workflow'
export interface Page<T> { items: T[]; total: number; limit: number; offset: number }
export const emptyPage = <T>(): Page<T> => ({ items: [], total: 0, limit: 20, offset: 0 })
export interface Project { id: string; name: string; description: string; revision: number }
export interface Asset { id: string; projectId: string; filename: string; sourceLanguage: string; size: number; mediaType: string }
export interface AudioGroup { id: string; projectId: string; name: string; background: string; mode: string; assetIds: string[]; revision: number }
export interface Workflow { id: string; name: string; description: string; revision: number; enabled: boolean; latestVersion: number }
export interface Binding { node_id: string; kind: string; declaration: Record<string, unknown>; keys: string[] }
export interface Version { workflowId: string; version: number; graph: Partial<WorkflowDocument> & { nodes: WorkflowNode[]; edges: WorkflowEdge[] }; bindings: Binding[]; createdAt: string }
export interface Execution { id: string; projectId: string; workflowId: string; version: number; status: string; execution: Record<string, unknown>; createdAt?: string }
export interface CourseArtifact { id: string; filename: string }
export interface CourseRunNode { node_id: string; agent_report?: AgentReport; [key: string]: unknown }
