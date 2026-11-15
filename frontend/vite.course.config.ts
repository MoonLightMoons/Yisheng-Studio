import { defineConfig, mergeConfig } from 'vite'
import base from './vite.config'
import { courseMessages } from './src/i18n/messages/course'

export default mergeConfig(base, defineConfig({
  plugins: [{
    name: 'course-page-title',
    transformIndexHtml(html) {
      return html.replace(/<title>.*?<\/title>/, `<title>${courseMessages['zh-CN'].appTitle}</title>`)
    },
  }],
  define: { 'import.meta.env.VITE_APP_MODE': JSON.stringify('course') },
}))
