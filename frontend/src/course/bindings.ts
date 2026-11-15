import type { Binding, Version } from './types'
export interface BindingField { nodeId: string; key: string; resource: 'group'|'audio'; label: string }
export function bindingFields(version: Pick<Version, 'bindings'>): { fields: BindingField[]; unsupported: Binding[] } {
  const fields: BindingField[] = [], unsupported: Binding[] = []
  for (const binding of version.bindings) {
    const declaration = binding.declaration
    const groupKey = typeof declaration.group_key === 'string' ? declaration.group_key
      : declaration.resource_type === 'audio_group' && typeof declaration.config_key === 'string' ? declaration.config_key : undefined
    const audioKey = declaration.resource_type === 'audio' && typeof declaration.config_key === 'string' ? declaration.config_key : undefined
    const key = groupKey || audioKey
    if (binding.kind !== 'resource_input' || !key || !binding.keys.includes(key)) { unsupported.push(binding); continue }
    fields.push({ nodeId: binding.node_id, key, resource: groupKey ? 'group' : 'audio', label: binding.node_id })
  }
  return { fields, unsupported }
}
export function completeBindings(fields: BindingField[], values: Record<string, Record<string, string>>): boolean {
  return fields.length > 0 && fields.every(field => !!values[field.nodeId]?.[field.key])
}
