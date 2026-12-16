import feedbackPage from '../../backend/app/video_feedback.html'

const CHUNK_SIZE = 768 * 1024
const MAX_VIDEO = 50 * 1024 * 1024
const MAX_INBOX = 256 * 1024 * 1024
const PUBLIC = '/api/public/video-feedback'
const PRIVATE = '/api/feedback-sync'
const PHOTOS = '/api/feedback-photos'
const PHOTO_LIFETIME = 90 * 24 * 60 * 60 * 1000
const UUID = '[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}'
const publicPath = new RegExp(`^${PUBLIC}/(${UUID})/(finish|chunks/(\\d+))$`)
const privatePath = new RegExp(`^${PRIVATE}/(${UUID})/(ack|chunks/(\\d+))$`)
const headers = { 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' }

class BadRequest extends Error {}

function json(value, status = 200) {
  return Response.json(value, { status, headers })
}

async function readText(request, maxLength) {
  if (!request.body) throw new BadRequest('Missing request body.')
  const reader = request.body.getReader()
  const bytes = new Uint8Array(maxLength)
  let count = 0
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      if (count + value.length > bytes.length) throw new BadRequest('Request is too large.')
      bytes.set(value, count)
      count += value.length
    }
  } finally {
    await reader.cancel()
  }
  return new TextDecoder().decode(bytes.subarray(0, count))
}

async function uploadPhoto(request, env) {
  if ((env.FEEDBACK_PHOTO_TOKEN?.length || 0) < 32) return json({ detail: 'Photo hosting is unavailable.' }, 503)
  const encoder = new TextEncoder()
  const expected = encoder.encode('Bearer ' + env.FEEDBACK_PHOTO_TOKEN)
  const provided = encoder.encode(request.headers.get('Authorization') || '')
  if (expected.length !== provided.length || !crypto.subtle.timingSafeEqual(expected, provided)) {
    return json({ detail: 'Unauthorized.' }, 401)
  }
  const encoded = await readText(request, 860000)
  if (encoded.length % 4 || !/^\/9j\/[A-Za-z0-9+/]+={0,2}$/.test(encoded)) {
    throw new BadRequest('Expected a JPEG photo.')
  }
  const id = crypto.randomUUID()
  const now = Date.now()
  const result = await env.INBOX.prepare(`
    INSERT INTO feedback_photos (id, expires_at, encoded)
    SELECT ?, ?, ? WHERE (SELECT COUNT(*) FROM feedback_photos WHERE expires_at > ?) < 2000
  `).bind(id, now + PHOTO_LIFETIME, encoded, now).run()
  if (!result.meta.changes) return json({ detail: 'Photo storage is full.' }, 503)
  return json({ id }, 201)
}

async function getPhoto(db, id) {
  const row = await db.prepare('SELECT encoded FROM feedback_photos WHERE id = ? AND expires_at > ?').bind(id, Date.now()).first()
  if (!row) return json({ detail: 'Photo unavailable.' }, 404)
  return new Response(Uint8Array.from(atob(row.encoded), char => char.charCodeAt(0)), {
    headers: { ...headers, 'Content-Type': 'image/jpeg' }
  })
}

function videoSupported(encoded) {
  const head = atob(encoded.slice(0, 5460))
  if (head.startsWith('\x1a\x45\xdf\xa3') && head.includes('\x42\x82\x84webm')) return true
  return head.length >= 16 && head.slice(4, 8) === 'ftyp' &&
    ['qt  ', 'isom', 'iso2', 'iso4', 'iso5', 'iso6', 'mp41', 'mp42', 'avc1', 'M4V '].includes(head.slice(8, 12))
}

async function beginUpload(request, db) {
  let data
  try {
    data = JSON.parse(await readText(request, 16384))
  } catch {
    throw new BadRequest('Invalid feedback form.')
  }
  const field = (name) => typeof data?.[name] === 'string' ? data[name].trim() : ''
  const id = field('submission_id')
  const name = field('name')
  const division = field('division')
  const job = field('job_card')
  const rating = field('rating')
  const comments = field('comments')
  const suggestions = field('suggestions')
  const size = data?.size
  if (!new RegExp(`^${UUID}$`).test(id) || !name || name.length > 150 || job.length > 100 ||
      !['Interior', 'Exterior', 'Signage'].includes(division) || (rating && !/^[1-5]$/.test(rating)) ||
      comments.length > 1000 || suggestions.length > 1000 || !Number.isInteger(size) || size < 1 || size > MAX_VIDEO) {
    throw new BadRequest('Check your feedback details and choose a video up to 50 MB.')
  }
  const previous = await db.prepare('SELECT state, size FROM submissions WHERE submission_id = ?').bind(id).first()
  if (previous) {
    if (previous.state === 'uploading' && previous.size !== size) throw new BadRequest('Choose your video again.')
    return json({ received: previous.state !== 'uploading' })
  }
  const now = new Date()
  const cutoff = new Date(now.getTime() - 600_000).toISOString()
  const uploader = request.headers.get('CF-Connecting-IP') || 'unknown'
  const saved = await db.prepare(`
    INSERT OR IGNORE INTO submissions
      (submission_id, received_at, uploader, name, division, job_card, rating, comments, suggestions, size, state)
    SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'uploading'
    WHERE (SELECT COUNT(*) FROM submissions WHERE uploader = ? AND received_at >= ?) < 8
      AND (SELECT COALESCE(SUM(size), 0) FROM submissions WHERE state <> 'imported') + ? <= ?
  `).bind(id, now.toISOString(), uploader, name, division, job, rating ? Number(rating) : null,
    comments, suggestions, size, uploader, cutoff, size, MAX_INBOX).run()
  if (!saved.meta.changes) return json({ detail: 'The feedback inbox is busy. Please try again later.' }, 503)
  return json({ received: false })
}

async function uploadPart(request, db, id, part) {
  const row = await db.prepare('SELECT size, state FROM submissions WHERE submission_id = ?').bind(id).first()
  if (!row) return json({ detail: 'The upload expired. Please choose your video again.' }, 404)
  if (row.state !== 'uploading') return new Response(null, { status: 204, headers })
  const expected = Math.min(CHUNK_SIZE, row.size - part * CHUNK_SIZE)
  if (!Number.isInteger(part) || part < 0 || expected <= 0) throw new BadRequest('Invalid video part.')
  const encodedLength = Math.ceil(expected / 3) * 4
  const encoded = await readText(request, encodedLength)
  const padding = (3 - expected % 3) % 3
  const bodyLength = encodedLength - padding
  if (encoded.length !== encodedLength || encoded.slice(bodyLength) !== '='.repeat(padding) ||
      !/^[A-Za-z0-9+/]+$/.test(encoded.slice(0, bodyLength)) || (part === 0 && !videoSupported(encoded))) {
    throw new BadRequest('Choose an MP4, MOV, or WebM video.')
  }
  await db.prepare(`
    INSERT OR IGNORE INTO chunks (submission_id, part, encoded)
    SELECT submission_id, ?, ? FROM submissions WHERE submission_id = ? AND state = 'uploading'
  `).bind(part, encoded, id).run()
  return new Response(null, { status: 204, headers })
}

async function finishUpload(db, id) {
  const result = await db.prepare(`
    UPDATE submissions SET state = 'pending' WHERE submission_id = ? AND state = 'uploading'
      AND (SELECT COUNT(*) FROM chunks WHERE submission_id = ?) = CAST((size - 1) / ? AS INTEGER) + 1
  `).bind(id, id, CHUNK_SIZE).run()
  if (!result.meta.changes) {
    const row = await db.prepare('SELECT state FROM submissions WHERE submission_id = ?').bind(id).first()
    if (!row || row.state === 'uploading') return json({ detail: 'Upload incomplete. Please retry.' }, 409)
  }
  return json({ received: true })
}

async function officeRequest(request, env, path) {
  if ((env.VIDEO_FEEDBACK_SYNC_TOKEN?.length || 0) < 32) return json({ detail: 'Inbox unavailable.' }, 503)
  const encoder = new TextEncoder()
  const token = encoder.encode(`Bearer ${env.VIDEO_FEEDBACK_SYNC_TOKEN}`)
  const provided = encoder.encode(request.headers.get('Authorization') || '')
  if (token.length !== provided.length || !crypto.subtle.timingSafeEqual(token, provided)) {
    return json({ detail: 'Unauthorized.' }, 401)
  }
  const db = env.INBOX
  if (request.method === 'GET' && path === `${PRIVATE}/pending`) {
    const after = new URL(request.url).searchParams.get('after') || ''
    const batch = await db.prepare(`
      SELECT submission_id, received_at, name, division, job_card, rating, comments, suggestions, size,
             CAST((size - 1) / ? AS INTEGER) + 1 AS chunk_count
      FROM submissions WHERE state = 'pending' AND submission_id > ? ORDER BY submission_id LIMIT 8
    `).bind(CHUNK_SIZE, after).all()
    return json(batch.results)
  }
  const match = privatePath.exec(path)
  if (!match) return json({ detail: 'Not found.' }, 404)
  const [, id, action, part] = match
  if (request.method === 'GET' && part !== undefined) {
    const row = await db.prepare(`
      SELECT chunks.encoded FROM chunks JOIN submissions USING (submission_id)
      WHERE submission_id = ? AND part = ? AND state = 'pending'
    `).bind(id, Number(part)).first()
    return row ? new Response(row.encoded, { headers }) : json({ detail: 'Part not found.' }, 404)
  }
  if (request.method === 'POST' && action === 'ack') {
    await db.batch([
      db.prepare("DELETE FROM chunks WHERE submission_id = ? AND EXISTS (SELECT 1 FROM submissions WHERE submission_id = ? AND state = 'pending')").bind(id, id),
      db.prepare(`UPDATE submissions SET state = 'imported', uploader = NULL, name = NULL, division = NULL,
        job_card = NULL, rating = NULL, comments = NULL, suggestions = NULL
        WHERE submission_id = ? AND state = 'pending'`).bind(id),
    ])
    return new Response(null, { status: 204, headers })
  }
  return json({ detail: 'Not found.' }, 404)
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url)
    if (url.protocol !== 'https:') {
      if (request.method !== 'GET' && request.method !== 'HEAD') return json({ detail: 'Use HTTPS.' }, 400)
      url.protocol = 'https:'
      return Response.redirect(url.toString(), 308)
    }
    const path = url.pathname
    try {
      if (request.method === 'GET' && path === '/') {
        return new Response(feedbackPage.replace('<body>', `<body data-chunk-size="${CHUNK_SIZE}">`), {
          headers: { ...headers, 'Content-Type': 'text/html; charset=utf-8', 'Referrer-Policy': 'no-referrer',
            'Content-Security-Policy': "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; media-src blob:; img-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'" },
        })
      }
      if (request.method === 'POST' && path === PHOTOS) return await uploadPhoto(request, env)
      if (request.method === 'GET' && path.startsWith(PHOTOS + '/')) {
        const id = path.slice(PHOTOS.length + 1)
        if (new RegExp('^' + UUID + '$').test(id)) return await getPhoto(env.INBOX, id)
      }
      if (path.startsWith(`${PRIVATE}/`)) return await officeRequest(request, env, path)
      if (request.method === 'POST' && path === `${PUBLIC}/init`) {
        if ((env.VIDEO_FEEDBACK_SYNC_TOKEN?.length || 0) < 32) return json({ detail: 'Inbox unavailable.' }, 503)
        return await beginUpload(request, env.INBOX)
      }
      const match = publicPath.exec(path)
      if (match) {
        const [, id, action, part] = match
        if (request.method === 'PUT' && part !== undefined) return await uploadPart(request, env.INBOX, id, Number(part))
        if (request.method === 'POST' && action === 'finish') return await finishUpload(env.INBOX, id)
      }
      return json({ detail: 'Not found.' }, 404)
    } catch (error) {
      if (error instanceof BadRequest) return json({ detail: error.message }, 422)
      console.error('Feedback inbox operation failed', error.name)
      return json({ detail: 'The feedback inbox is temporarily unavailable. Please try again.' }, 503)
    }
  },
  async scheduled(_event, env) {
    await env.INBOX.prepare('DELETE FROM feedback_photos WHERE expires_at <= ?').bind(Date.now()).run()
    const cutoff = new Date(Date.now() - 24 * 60 * 60 * 1000).toISOString()
    await env.INBOX.prepare("DELETE FROM submissions WHERE state = 'uploading' AND received_at < ?").bind(cutoff).run()
  },
}
