import { createApp } from 'vue'
import { isEmbed } from './embed'
import App from './App.vue'
import router from './router'
import i18n from './i18n'
import './styles/embed.css'

const app = createApp(App)

app.use(router)
app.use(i18n)

if (isEmbed) {
  document.title = i18n.global.t('embed.pageTitle')
}

app.mount('#app')
