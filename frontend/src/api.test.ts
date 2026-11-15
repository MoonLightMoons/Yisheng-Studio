import { afterEach, expect, it } from 'vitest'
import { parseApiError } from './api'
import { setLocale, t } from './i18n'
const response = (code: string, message: string) => ({ status: 503, json: async () => ({ detail: { error: { code, message } } }) }) as Response
afterEach(() => setLocale('zh-CN'))
it('localizes every execution log error code in Chinese and English', async () => {
  const codes = ['UNSAFE_PATH', 'CORRUPT', 'UNAVAILABLE', 'IO_ERROR', 'CURSOR_CONFLICT', 'EVENT_NOT_FOUND']
  for (const language of ['zh-CN', 'en']) {
    setLocale(language)
    for (const code of codes) {
      const error = await parseApiError(response(`RUN_LOG_${code}`, '后端诊断'))
      expect(error.message).toBe(t(`workflow.error_RUN_LOG_${code}`)); expect(error.message).not.toContain('后端诊断'); expect((error as { code?: string }).code).toBe(`RUN_LOG_${code}`)
      if (language === 'en') expect(error.message).not.toMatch(/[\u4e00-\u9fff]/)
    }
  }
})
it('preserves unknown extension errors without inventing a translation', async () => {
  for (const language of ['zh-CN', 'en']) { setLocale(language); const error = await parseApiError(response('RUN_LOG_EXTENSION_NEW', 'extension details')); expect(error.message).toBe('extension details') }
})
