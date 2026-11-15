import { courseRequest, jsonBody } from './api'
import { readCapabilities } from '../workflow/capabilities'
import type { WorkflowDocument, WorkflowEditorService, WorkflowIssue } from '../stores/workflow'
import type { Version } from './types'
export function templateEditor(workflowId: string, editable: boolean, version?: Version): WorkflowEditorService {
  const path = `/workflows/${encodeURIComponent(workflowId)}/graph`
  function document(value: Partial<WorkflowDocument>): WorkflowDocument {
    return { ...value, schema_version: '4.0', project_id: workflowId, revision: value.revision ?? value.workflow_revision ?? 0, workflow_revision: value.workflow_revision ?? value.revision ?? 0, updated_at: value.updated_at || '', nodes: value.nodes || [], edges: value.edges || [] }
  }
  return {
    editable,
    capabilities: async () => readCapabilities(await courseRequest('/capabilities')),
    load: async () => document(version ? version.graph : await courseRequest<WorkflowDocument>(path)),
    save: async (body) => {
      if (!editable) throw new Error('Forbidden')
      return document(await courseRequest<WorkflowDocument>(path, jsonBody({ schema_version: '4.0', ...body }, 'PUT')))
    },
    validate: async (graph) => {
      if (!editable) throw new Error('Forbidden')
      return courseRequest<{valid:boolean;errors:WorkflowIssue[]}>(`/workflows/${encodeURIComponent(workflowId)}/validate`,jsonBody({schema_version:'4.0',...graph}))
    },
  }
}
