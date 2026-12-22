<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import './sale.css'

type Run = { run_id:string; stock:number; remaining:number; status:string; mode:string }
type Receipt = { request_id:string; code:string; purchase_id?:string }
const run = ref<Run|null>(null)
const stock = ref(100)
const user = ref('A')
const users = Array.from({length: 101}, (_, i) => i < 26 ? String.fromCharCode(65+i) : 'user_' + (i+1))
const busy = ref(false)
const error = ref('')
const online = ref(false)
const base = '/api/runs'
const running = computed(() => run.value?.status === 'RUNNING')
const labels: Record<string,string> = {
  CREATED:'抢购成功', REPLAY:'已确认原购买', ALREADY_BOUGHT:'每人限购一件',
  SOLD_OUT:'已售罄', UNKNOWN:'结果待确认，请重试原请求', READY:'待启动',
  RUNNING:'抢购中', FINISHED:'已结束'
}
const receipts = ref<Record<string,Receipt>>({})
const key = computed(() => run.value?.run_id + '/' + user.value)
const receipt = computed(() => receipts.value[key.value])

async function sync(id?:string) {
  const res = await fetch(id ? base + '/' + id : base + '/active', {signal:AbortSignal.timeout(8000)})
  if (!res.ok) throw new Error()
  const data = await res.json()
  run.value = id ? data : data.run
  online.value = true
}

async function act(action:string, retry=false) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  const id = run.value?.run_id
  try {
    if (action !== 'refresh') {
      const path = action === 'create' ? base : base + '/' + id + '/' + action
      let body
      if (action === 'create') body = {stock:stock.value}
      if (action === 'buy') {
        const request_id = retry ? receipt.value.request_id : crypto.randomUUID()
        body = {user_id:user.value, request_id}
        receipts.value[key.value] = {request_id, code:'UNKNOWN'}
      }
      const res = await fetch(path, {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify(body), signal:AbortSignal.timeout(8000)
      })
      const data = await res.json()
      if (!res.ok) {
        error.value = typeof data.detail === 'string' ? data.detail : '请检查输入'
        if (action === 'buy' && res.status < 500) delete receipts.value[key.value]
      } else if (action === 'buy') receipts.value[key.value] = data
    }
    await sync(action === 'stop' ? id : undefined)
  } catch {
    error.value = '连接中断，请刷新核对场次状态。'
    online.value = false
  } finally {
    busy.value = false
  }
}
onMounted(() => act('refresh'))
</script>

<template>
  <header><strong>FCPT</strong> 并发测试台 <a href="/?load">压测控制台 →</a></header>
  <main>
    <button class="quiet right" :disabled="busy" @click="act('refresh')">刷新 ↻</button>
    <h1>限量抢购</h1>
    <p v-if="error" role="alert">{{ error }}</p>
    <section v-if="!online">等待连接</section>
    <section v-else-if="!run">
      <h2>创建场次</h2>
      <form @submit.prevent="act('create')">
        <label>初始库存（件）<input v-model.number="stock" type="number" min="0" max="1000000" required></label>
        <button :disabled="busy">创建场次 →</button>
      </form>
    </section>
    <section v-else-if="run.mode === 'load'">自动压测进行中，<a href="/?load">查看进度</a></section>
    <template v-else>
      <p>场次 ID　<code>{{ run.run_id }}</code></p>
      <div class="grid">
        <section>
          <div class="art"><div class="ticket">FCPT <b>01</b><span>LIMITED PASS</span></div></div>
          <h2>限量体验券 <em>{{ labels[run.status] }}</em></h2>
          <p>剩余库存 <strong>{{ run.remaining }}</strong> / {{ run.stock }}　·　每人限购 1 件</p>
          <progress :value="run.remaining" :max="run.stock || 1"></progress>
        </section>
        <section>
          <h2>场次控制</h2>
          <div v-if="run.status === 'READY'">
            <p>初始库存 {{ run.stock }} 件，启动后可切换用户抢购。</p>
            <button :disabled="busy" @click="act('start')">启动场次</button>
            <button class="quiet" :disabled="busy" @click="act('cancel')">取消场次</button>
          </div>
          <template v-if="running">
            <label>测试用户<select v-model="user" :disabled="busy">
              <option v-for="u in users" :key="u">{{ u }}</option>
            </select></label>
            <button :disabled="busy || receipt?.code === 'UNKNOWN'" @click="act('buy')">立即抢购</button>
            <button class="quiet" :disabled="busy || !receipt" @click="act('buy',true)">重试原请求</button>
          </template>
          <div v-if="receipt" class="result" aria-live="polite">
            <strong>{{ labels[receipt.code] }} · {{ receipt.code }}</strong>
            <p>请求 ID<br><code>{{ receipt.request_id }}</code></p>
            <p v-if="receipt.purchase_id">购买 ID<br><code>{{ receipt.purchase_id }}</code></p>
          </div>
          <button v-if="running" class="end" :disabled="busy" @click="act('stop')">结束场次</button>
          <template v-if="run.status === 'FINISHED'">
            <p>本轮已扣减 {{ run.stock - run.remaining }} 件</p>
            <button :disabled="busy" @click="act('refresh')">返回场次准备</button>
          </template>
        </section>
      </div>
    </template>
  </main>
</template>
