import { createApp } from 'vue'
import Setup from './pages/Setup.vue'

import Load from './pages/Load.vue'

createApp(new URLSearchParams(location.search).has('load') ? Load : Setup).mount('#app')
