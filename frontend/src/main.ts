import { createApp } from 'vue'
import App from './App.vue'
import LcscQueue from './LcscQueue.vue'
import './style.css'

const marketplaceQueue = new URLSearchParams(location.search).has('lcsc-queue')
createApp(marketplaceQueue ? LcscQueue : App).mount('#app')
