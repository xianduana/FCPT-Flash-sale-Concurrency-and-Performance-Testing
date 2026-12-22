<script setup lang="ts">
import {computed, onMounted, onUnmounted, ref} from 'vue'

type Job = {
  start_ms:number; end_ms?:number
  run_id:string; status:string; scenario:string; scale:number; planned:number
  sent:number; completed:number; created:number; sold_out:number; errors:number
  dropped:number|null; p95:number|null; reason?:string
}
const plans = ref<Record<string, [number,number][]>>({})
const names:Record<string,string> = {W01:'短时预热',P01:'阶梯负载',P02:'突发与恢复'}
const states:Record<string,string> = {RUNNING:'压测中',DRAINING:'排空中',FINISHED:'已结束',ABORTED:'已中断'}
const scenario = ref('W01')
const scale = ref(1)
const job = ref<Job|null>(null)
const sample = ref<Record<string,number|null>>({})
const live = computed(() => online.value && sample.value.sample_time &&
  Date.now() - sample.value.sample_time * 1000 < 4000)
const verdict = computed(() => {
  const j = job.value
  if (!j) return ''
  if (j.status === 'ABORTED') return j.reason === 'cancelled' ? '提前停止 · 本轮不判通过' : '运行中断 · 证据不完整'
  if (j.status !== 'FINISHED') return '等待运行结束'
  if (j.errors || j.sold_out || j.dropped || j.sent !== j.planned ||
      j.completed !== j.sent || j.created !== j.completed) return '数量或响应异常 · 请查看明细'
  return '请求数量吻合 · 待数据库对账'
})
const grafana = computed(() => {
  const j = job.value
  const from = j ? j.start_ms - 5000 : 'now-5m'
  const to = j?.end_ms ? j.end_ms + 5000 : 'now'
  return 'http://127.0.0.1:3000/d/fcpt/fcpt?from=' + from + '&to=' + to
})
const message = ref('')
const online = ref(false)
const pending = ref(false)
const active = computed(() => ['RUNNING','DRAINING'].includes(job.value?.status ?? ''))
const stages = computed(() => (plans.value[scenario.value] || []).map(([r,s]) =>
  ({rate:Math.ceil(r*scale.value), seconds:s})))
const total = computed(() => stages.value.reduce((sum,s) => sum+s.rate*s.seconds,0))
const peak = computed(() => Math.max(...stages.value.map(s=>s.rate)))
let timer:number
let reading = false
let revision = 0

async function refresh() {
  if (reading || pending.value) return
  const stamp = revision
  reading = true
  try {
    const res = await fetch('/api/load', {signal:AbortSignal.timeout(4000)})
    if (!res.ok) throw new Error()
    const data = await res.json()
    if (stamp !== revision) return
    plans.value = data.plans
    sample.value = data.monitor || {}
    job.value = data.run
    online.value = true
    if (active.value && data.run) {
      scenario.value = data.run.scenario
      scale.value = data.run.scale
    }
  } catch {
    if (stamp === revision) online.value = false
  } finally { reading = false }
}

async function control(stop:boolean) {
  pending.value = true
  message.value = ''
  revision++
  try {
    const res = await fetch(stop ? '/api/load/' + job.value?.run_id + '/stop' : '/api/load', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:stop ? undefined : JSON.stringify({scenario:scenario.value,scale:scale.value}),
      signal:AbortSignal.timeout(8000)
    })
    const data = await res.json()
    if (res.ok) job.value = data
    else message.value = String(data.detail)
  } catch { message.value = '请求结果未知，请核对最近场次。' }
  finally { pending.value = false; await refresh() }
}
onMounted(() => { refresh(); timer = window.setInterval(refresh, 1000) })
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <header><strong>FCPT</strong> 并发测试台 <a href="/">手动抢购 →</a></header>
  <main>
    <h1>压测控制台</h1>
    <section class="telemetry">
      <a :href="grafana" target="_blank" rel="noopener">Grafana · {{ job ? '本轮曲线' : '最近 5 分钟' }} ↗</a>
      <h2>实时监控</h2>
      <div v-if="live" class="meters">
        <span>在途 / 秒内峰值<b>{{sample.inflight}} / {{sample.peak}}</b></span>
        <span>每秒完成<b>{{sample.rps}}</b></span>
        <span>服务端 P95<b>{{sample.p95 == null ? '—' : sample.p95+' ms'}}</b></span>
        <span>后端 CPU<b>{{sample.cpu}}%</b></span>
        <span>后端内存<b>{{sample.rss}} MiB</b></span>
        <span>数据库锁等待<b>{{sample.db_waiting ?? '—'}}</b></span>
      </div>
      <p v-else>等待实时采样</p>
    </section>
    <p v-if="!online" role="alert">等待连接，当前数据可能已过期</p>
    <p v-if="message" role="alert">{{ message }}</p>
    <div class="grid">
      <section>
        <h2>负载计划</h2>
        <label>场景<select v-model="scenario" :disabled="active || pending">
          <option v-for="(name,id) in names" :key="id" :value="id">{{id}} · {{name}}</option>
        </select></label>
        <label>目标速率倍率<select v-model="scale" :disabled="active || pending">
          <option v-for="n in [0.5,1,2]" :value="n" :key="n">{{n}} ×</option>
        </select></label>
        <div v-for="(s,i) in stages" :key="i" class="stage">
          <span :style="{width: (s.rate/peak*100)+'%'}"></span>
          <b>{{s.rate}} 请求/秒 · {{s.seconds}} 秒</b>
        </div>
        <p>计划 {{total.toLocaleString()}} 次 · 库存 {{total.toLocaleString()}} 件</p>
        <button v-if="active" :disabled="pending || !online || job?.status==='DRAINING'" @click="control(true)">停止压测</button>
        <button v-else :disabled="pending || !online" @click="control(false)">启动压测 →</button>
      </section>
      <section>
        <h2>最近场次 <em v-if="job">{{states[job.status]}}</em></h2>
        <p v-if="!job">选择短时预热，先观察 5 秒内的请求完成情况。</p>
        <template v-else>
          <b>{{job.scenario}} · {{job.scale}} ×</b>
          <p><code>{{job.run_id}}</code></p>
          <progress :value="job.completed" :max="job.planned"></progress>
          <p>完成 {{job.completed}} / 计划 {{job.planned}} 次</p>
          <strong>{{verdict}}</strong>
          <dl>
            <dt>实际发起</dt><dd>{{job.sent}}</dd>
            <dt>购买成功</dt><dd>{{job.created}}</dd>
            <dt>正常售罄</dt><dd>{{job.sold_out}}</dd>
            <dt>异常响应或超时</dt><dd>{{job.errors}}</dd>
            <dt>丢弃迭代</dt><dd>{{job.dropped ?? '—'}}</dd>
            <dt>客户端 P95</dt><dd>{{job.p95 == null ? '—' : job.p95+' ms'}}</dd>
          </dl>
          <p v-if="job.status==='ABORTED'" role="alert">中断原因：{{job.reason}}，数据可能不完整。</p>
        </template>
      </section>
    </div>
  </main>
</template>

<style scoped>
.telemetry{margin-bottom:20px;background:#132e46;color:white}
.telemetry a{float:right;color:#92e7d4}
.meters{display:grid;grid-template-columns:repeat(auto-fit,minmax(116px,1fr));gap:12px;color:#bbd0df;font-size:14px}
.meters b{display:block;color:#fff;font-size:20px;font-variant-numeric:tabular-nums}
.stage{position:relative;background:#f2f5f9;margin:6px 0;padding:7px 12px;font-size:14px}
.stage span{position:absolute;inset:0;background:#bcebdd;border-left:3px solid #167866;box-sizing:border-box}
.stage b{position:relative}
dl{display:grid;grid-template-columns:1fr auto;line-height:2.2}
dd{text-align:right;font-weight:600;font-variant-numeric:tabular-nums}
</style>
