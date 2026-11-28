import { createI18n } from 'vue-i18n'
import { isEmbed } from '../embed'
import languages from '../../../locales/languages.json'

const localeFiles = import.meta.glob('../../../locales/!(languages).json', { eager: true })

const messages = {}
const availableLocales = []

for (const path in localeFiles) {
  const key = path.match(/\/([^/]+)\.json$/)[1]
  if (languages[key]) {
    messages[key] = localeFiles[path].default
    availableLocales.push({ key, label: languages[key].label })
  }
}

// Embed mode is always English and never reads or writes the stored locale.
const savedLocale = isEmbed ? 'en' : (localStorage.getItem('locale') || 'zh')

const i18n = createI18n({
  legacy: false,
  locale: savedLocale,
  fallbackLocale: isEmbed ? 'en' : 'zh',
  messages
})

export { availableLocales }
export default i18n
