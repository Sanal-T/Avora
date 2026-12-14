import assert from 'node:assert/strict'
import { randomUUID, timingSafeEqual } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { registerHooks } from 'node:module'
import { DatabaseSync } from 'node:sqlite'
import { test } from 'node:test'

registerHooks({
  load(url, context, nextLoad) {
    if (url.endsWith('/video_feedback.html')) {
      const html = readFileSync(new URL(url), 'utf8')
      return { format: 'module', source: `export default ${JSON.stringify(html)}`, shortCircuit: true }
    }
    return nextLoad(url, context)
  },
})

const { default: worker } = await import('./video-feedback.js')
crypto.subtle.timingSafeEqual ??= timingSafeEqual

test('accepts complete videos, protects the inbox and keeps a receipt after import', async () => {
  const db = new DatabaseSync(':memory:')
  db.exec(readFileSync(new URL('./migrations/0001_inbox.sql', import.meta.url), 'utf8'))
  const prepare = (sql) => ({
    bind: (...args) => ({
      first: async () => db.prepare(sql).get(...args) ?? null,
      all: async () => ({ results: db.prepare(sql).all(...args) }),
      run: async () => ({ meta: db.prepare(sql).run(...args) }),
    }),
  })
  const env = {
    VIDEO_FEEDBACK_SYNC_TOKEN: 'avora-local-test-only-00000000000000000000',
    INBOX: { prepare, batch: async (statements) => Promise.all(statements.map((statement) => statement.run())) },
  }
  const auth = { Authorization: `Bearer ${env.VIDEO_FEEDBACK_SYNC_TOKEN}` }
  const request = (path, options) => worker.fetch(new Request(`https://feedback.example.test${path}`, options), env)
  const upload = '/api/public/video-feedback'
  const pending = '/api/feedback-sync/pending'
  const id = randomUUID()
  const page = await (await request('/')).text()
  const chunkSize = Number(/data-chunk-size="(\d+)"/.exec(page)[1])
  const clip = Buffer.alloc(chunkSize + 17)
  clip.write('\x00\x00\x00\x18ftypmp42', 0, 'latin1')
  const data = { submission_id: id, size: clip.length, name: 'Test', division: 'Interior', rating: '5' }
  const init = () => request(`${upload}/init`, { method: 'POST', body: JSON.stringify(data) })
  const put = (part, body) => request(`${upload}/${id}/chunks/${part}`, { method: 'PUT', body })
  const finish = () => request(`${upload}/${id}/finish`, { method: 'POST' })
  assert.equal((await request(pending)).status, 401)
  assert.deepEqual(await (await init()).json(), { received: false })
  const first = clip.subarray(0, chunkSize).toString('base64')
  const second = clip.subarray(chunkSize).toString('base64')
  assert.equal((await put(0, 'invalid')).status, 422)
  assert.equal((await put(0, first)).status, 204)
  assert.equal((await put(0, first)).status, 204)
  assert.equal((await finish()).status, 409)
  assert.deepEqual(await (await request(pending, { headers: auth })).json(), [])
  assert.equal((await put(1, second)).status, 204)
  assert.deepEqual(await (await finish()).json(), { received: true })
  const [entry] = await (await request(pending, { headers: auth })).json()
  assert.equal(entry.rating, 5)
  assert.equal(entry.chunk_count, 2)
  assert.deepEqual(await (await request(`${pending}?after=${id}`, { headers: auth })).json(), [])
  const path = `/api/feedback-sync/${id}`
  const insecurePage = await worker.fetch(new Request('http://feedback.example.test/'), env)
  assert.equal(insecurePage.status, 308)
  assert.equal(insecurePage.headers.get('Location'), 'https://feedback.example.test/')
  assert.equal((await request(`${path}/chunks/0`)).status, 401)
  assert.equal(await (await request(`${path}/chunks/0`, { headers: auth })).text(), first)
  assert.equal(await (await request(`${path}/chunks/1`, { headers: auth })).text(), second)
  assert.equal((await request(`${path}/ack`, { method: 'POST' })).status, 401)
  assert.equal((await request(`${path}/ack`, { method: 'POST', headers: auth })).status, 204)
  assert.deepEqual(await (await request(pending, { headers: auth })).json(), [])
  assert.equal((await request(`${path}/chunks/0`, { headers: auth })).status, 404)
  assert.deepEqual(await (await init()).json(), { received: true })
  db.close()
})
