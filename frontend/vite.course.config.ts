import { defineConfig, mergeConfig } from 'vite'
import base from './vite.config'

export default mergeConfig(base, defineConfig({
  define: { 'import.meta.env.VITE_APP_MODE': JSON.stringify('course') },
}))
