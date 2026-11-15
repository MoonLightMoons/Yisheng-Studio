import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import CourseApp from './course/CourseApp.vue'
import { i18n, initializeLocale } from './i18n'
import './style.css'

initializeLocale()
createApp(import.meta.env.VITE_APP_MODE === 'course' ? CourseApp : App).use(createPinia()).use(i18n).mount('#app')
