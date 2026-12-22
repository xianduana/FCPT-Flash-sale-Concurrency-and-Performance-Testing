import http from 'k6/http'
import exec from 'k6/execution'

const config = JSON.parse(__ENV.FCPT_CONFIG)
const scenarios = {}
let offset = 0
config.stages.forEach(({rate, seconds}, i) => {
  scenarios['stage_' + (i + 1)] = {
    executor: 'constant-arrival-rate', rate, timeUnit: '1s',
    duration: seconds + 's', startTime: offset + 's',
    preAllocatedVUs: Math.min(rate, 16), maxVUs: 64, gracefulStop: '10s',
  }
  offset += seconds
})
export const options = { scenarios }

export default function () {
  const stage = exec.scenario.name
  const index = exec.scenario.iterationInTest
  // k6 may schedule an extra iteration exactly at the stage boundary.
  const plan = config.stages[Number(stage.slice(6)) - 1]
  if (index >= plan.rate * plan.seconds) return
  const user_id = stage + '_' + index
  const request_id = config.run_id.slice(0, 24) + stage.slice(6) + index.toString(16).padStart(11, '0')
  const started = Date.now()
  console.log(JSON.stringify({type:'start', stage, started, user_id, request_id}))
  const res = http.post(config.url, JSON.stringify({user_id, request_id}), {
    headers: {'Content-Type':'application/json', 'X-FCPT-Load': __ENV.FCPT_KEY},
    timeout:'8s', redirects:0,
  })
  const ended = Date.now()
  let body = {}
  try { body = res.json() || {} } catch { /* transport or non-JSON error */ }
  console.log(JSON.stringify({
    type:'end', stage, user_id, request_id, started, ended, ms:ended-started,
    status:res.status, code:body.code || 'ERROR', purchase_id:body.purchase_id,
  }))
}

export function handleSummary(data) {
  const dropped = data.metrics.dropped_iterations
  return { stdout: JSON.stringify({type:'summary', dropped:dropped ? dropped.values.count : 0}) + '\n' }
}
