// Phantom Phone — live phone mirror + goal console pane for Hermes Desktop
// Polls this plugin's backend (which proxies your Phantom Phone gateway).

import { jsx, jsxs } from 'react/jsx-runtime'
import { useState, useEffect, useCallback, useRef } from 'react'

let REST = null

const INK = 'var(--ui-text-primary, #e2e8f0)'
const SUB = 'var(--ui-text-secondary, #94a3b8)'
const MUT = 'var(--ui-text-tertiary, #64748b)'
const PANEL = 'var(--ui-surface, #0d1426)'

function fmtAction(a) {
  if (!a) return ''
  if (a.type === 'tap') return `tap ${a.params && a.params.x !== undefined ? a.params.x + ',' + a.params.y : ''}`
  if (a.type === 'text') return `type "${a.params && a.params.text || ''}"`
  if (a.type === 'swipe') return 'swipe'
  if (a.type === 'key') return `key ${a.params && a.params.key || ''}`
  return a.type
}

function shortSlug(slug) {
  return slug ? slug.split('/')[1] || slug : ''
}

function modelOptionLabel(m) {
  const cost = m.cost_usd_per_m !== null && m.cost_usd_per_m !== undefined ? ` · ~$${m.cost_usd_per_m}/M` : ''
  const lat = m.latency_s ? ` · ${m.latency_s}s` : ''
  return `${m.label}${lat}${cost}`
}

// Vision-model picker: fed by GET /models (measured latency + listed cost per
// entry). Empty selection = the gateway's default (PHANTOM_PHONE_VISION_MODEL
// on the gateway). Choice persists in localStorage and rides on every goal.
function ModelPicker({ models, model, setModel }) {
  const set = value => {
    setModel(value)
    try { localStorage.setItem('pp-model', value) } catch (e) { /* best-effort */ }
  }
  if (!models || !Array.isArray(models.models) || !models.models.length) return null
  return jsxs('div', {
    style: { display: 'flex', alignItems: 'center', gap: '6px', fontSize: '11px' },
    children: [
      jsx('span', { style: { color: MUT, flexShrink: 0 }, children: 'vision model' }),
      jsx('select', {
        value: model || '',
        onChange: e => set(e.target.value),
        title: 'Per-goal vision model — measured latency and listed cost per option',
        style: { flex: 1, minWidth: 0, background: PANEL, border: '1px solid rgba(148,163,184,0.25)',
                 borderRadius: '8px', padding: '5px 6px', fontSize: '11px', color: INK, outline: 'none' },
        children: [
          jsx('option', { value: '', children: `Default (${shortSlug(models.default)})` }, 'default'),
          ...models.models.map(m => jsx('option', {
            value: m.slug,
            title: `${m.tested || ''}${m.note ? ' — ' + m.note : ''}`,
            children: modelOptionLabel(m)
          }, m.slug))
        ]
      })
    ]
  })
}

function GoalConsole({ state, running, paused, last, onSend, onControl }) {
  const [text, setText] = useState('')
  const busy = running || paused
  const send = () => {
    const g = text.trim()
    if (!g || busy) return
    setText('')
    onSend(g)
  }
  const steps = last && Array.isArray(last.steps) ? last.steps : []
  const goalText = last && last.goal ? String(last.goal) : ''
  const btn = (label, cmd, color) => jsx('button', {
    onClick: () => onControl(cmd),
    style: { background: color, color: '#0b1220', border: 'none', borderRadius: '8px',
             padding: '7px 10px', fontSize: '12px', fontWeight: 600, cursor: 'pointer', flexShrink: 0 },
    children: label
  })
  return jsxs('div', {
    style: { display: 'flex', flexDirection: 'column', gap: '6px' },
    children: [
      // the submitted goal, pinned above its step log — always visible while
      // the goal runs and kept afterwards so the steps stay in context.
      goalText && jsx('div', {
        style: { background: PANEL, borderRadius: '8px', padding: '6px 8px', fontSize: '11px',
                 border: '1px solid rgba(148,163,184,0.18)' },
        children: jsxs('span', {
          style: { display: 'flex', gap: '6px', alignItems: 'flex-start' },
          children: [
            jsx('span', { style: { color: MUT, flexShrink: 0 }, children: 'goal' }),
            jsx('span', { style: { color: INK, wordBreak: 'break-word' }, children: goalText })
          ]
        })
      }, 'goal-line'),
      steps.length > 0 && jsx('div', {
        style: { background: PANEL, borderRadius: '8px', padding: '6px 8px', fontSize: '11px', maxHeight: '110px', overflowY: 'auto' },
        children: steps.map((s, i) => jsxs('div', {
          style: { color: s.ok === false ? '#f87171' : s.thought === 'paused' ? '#fbbf24' : s.thought === 'done' ? '#4ade80' : SUB,
                   padding: '1px 0', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' },
          children: [
            jsx('span', { style: { color: MUT, marginRight: '6px' }, children: `${s.step}.` }),
            s.thought === 'done' ? (s.ok ? '✓ ' : '✗ ') + (s.answer || '')
              : s.thought === 'paused' ? '⏸ ' + (s.answer || '')
              : (s.thought || '') + (s.action ? ' → ' + fmtAction(s.action) : '')
          ]
        }, i))
      }),
      jsxs('div', {
        style: { display: 'flex', gap: '6px', alignItems: 'center' },
        children: [
          jsx('input', {
            value: text,
            onChange: e => setText(e.target.value),
            onKeyDown: e => { if (e.key === 'Enter') send() },
            placeholder: paused ? 'paused — resume or discard…' : running ? 'goal running…' : 'goal for the phone…',
            disabled: busy,
            style: { flex: 1, background: PANEL, border: '1px solid rgba(148,163,184,0.25)', borderRadius: '8px',
                     padding: '7px 10px', fontSize: '12px', color: INK, outline: 'none', opacity: busy ? 0.5 : 1 }
          }),
          jsx('button', {
            onClick: send,
            disabled: busy || !text.trim(),
            style: { background: busy || !text.trim() ? 'rgba(56,189,248,0.2)' : '#38bdf8',
                     color: busy || !text.trim() ? SUB : '#06202e', border: 'none', borderRadius: '8px',
                     padding: '7px 14px', fontSize: '12px', fontWeight: 600, cursor: busy ? 'default' : 'pointer', flexShrink: 0 },
            children: running ? '…' : 'GO'
          }),
          running && btn('■ STOP', 'cancel', '#f87171'),
          paused && btn('▶', 'resume', '#4ade80'),
          paused && btn('✕', 'cancel', '#94a3b8')
        ]
      })
    ]
  })
}

function PhonePane() {
  const [img, setImg] = useState(null)
  const [state, setState] = useState('connecting')
  const [updated, setUpdated] = useState(null)
  const [last, setLast] = useState(null)
  const [running, setRunning] = useState(false)
  const [paused, setPaused] = useState(false)
  const [models, setModels] = useState(null)
  const [model, setModel] = useState(() => {
    try { return localStorage.getItem('pp-model') || '' } catch (e) { return '' }
  })
  const sentRef = useRef(false)
  const [refreshing, setRefreshing] = useState(false)
  const [errDetail, setErrDetail] = useState(null)

  // Inject the spin animation once (the pane host has no stylesheet hook).
  useEffect(() => {
    if (document.getElementById('pp-spin-style')) return
    const s = document.createElement('style')
    s.id = 'pp-spin-style'
    s.textContent = '@keyframes pp-spin { to { transform: rotate(360deg) } } .pp-spin { display: inline-block; animation: pp-spin 0.7s linear infinite }'
    document.head.appendChild(s)
  }, [])

  const refresh = useCallback(async () => {
    try {
      const shot = await REST('/screenshot')
      if (shot && shot.ok && shot.dataUrl) {
        setImg(shot.dataUrl)
        setState('live')
        setUpdated(new Date().toLocaleTimeString())
        setErrDetail(null)
      } else {
        setState('phone offline')
        setErrDetail(shot && shot.error ? String(shot.error) : null)
      }
    } catch (e) {
      setState('gateway unreachable')
      setErrDetail(e && e.message ? e.message : String(e))
    }
    try {
      const gs = await REST('/goal/status')
      if (gs && typeof gs.running === 'boolean') {
        setLast(gs)
        setRunning(gs.running)
        setPaused(!!gs.paused)
        if (sentRef.current && gs.steps && gs.steps.length) sentRef.current = false
      }
    } catch (e) { /* status is best-effort */ }
  }, [])

  // Manual refresh: shows the spin + "refreshing…" feedback. The 2s auto-poll
  // keeps using bare refresh() so the icon doesn't spin constantly.
  const manualRefresh = useCallback(async () => {
    if (refreshing) return
    setRefreshing(true)
    try { await refresh() } finally { setRefreshing(false) }
  }, [refresh, refreshing])

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, 2000)
    return () => clearInterval(timer)
  }, [])

  useEffect(() => {
    REST('/models')
      .then(m => { if (m && m.models) setModels(m) })
      .catch(() => { /* picker hides itself if the catalog can't load */ })
  }, [])

  const sendGoal = useCallback(async (goal) => {
    sentRef.current = true
    setLast({ running: true, goal, steps: [] })
    setRunning(true)
    try {
      const res = await REST('/goal', {
        method: 'POST',
        body: { goal, autonomy: 'autonomous', max_steps: 15, ...(model ? { model } : {}) }
      })
      if (res && res.ok === false) {
        setLast({ running: false, ok: false, steps: [], answer: '✗ rejected: ' + (res.detail || res.error || 'gateway refused') })
        setRunning(false)
        return
      }
    } catch (e) {
      setLast({ running: false, ok: false, steps: [], answer: 'send failed: ' + e })
      setRunning(false)
    }
  }, [model])

  const controlGoal = useCallback(async (cmd) => {
    try {
      await REST('/goal/' + cmd, { method: 'POST' })
      if (cmd === 'cancel') setRunning(false) // optimistic; the 2s poll confirms
    } catch (e) { /* best-effort; the poll will surface the real state */ }
  }, [])

  const dot = state === 'live' ? '#4ade80' : state === 'connecting' ? '#eab308' : '#f87171'
  const activeModel = model || (models && models.default) || ''

  return jsxs('div', {
    style: { display: 'flex', flexDirection: 'column', height: '100%', padding: '10px', gap: '8px', boxSizing: 'border-box' },
    children: [
      jsxs('div', {
        style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', fontSize: '12px' },
        children: [
          jsxs('span', { style: { color: SUB, display: 'flex', alignItems: 'center', gap: '6px' },
            children: [
              jsx('span', { style: { width: '8px', height: '8px', borderRadius: '8px', background: dot, display: 'inline-block' } }),
              `Phantom Phone · ${state}`
            ] }),
          jsxs('span', {
            style: { color: MUT, cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '4px' },
            onClick: manualRefresh,
            children: [
              jsx('span', { className: refreshing ? 'pp-spin' : undefined, children: '↻' }),
              refreshing ? 'refreshing…' : (updated ? `upd ${updated}` : 'refresh')
            ]
          })
        ]
      }),
      jsxs('div', {
        style: { flex: 1, minHeight: 0, background: PANEL, borderRadius: '10px', display: 'flex', alignItems: 'center', justifyContent: 'center', overflow: 'hidden', position: 'relative' },
        children: img
          ? [jsx('img', {
              src: img, alt: 'phone screen',
              key: 'frame',
              style: { maxWidth: '100%', maxHeight: '100%', objectFit: 'contain', opacity: state === 'live' ? 1 : 0.3, transition: 'opacity .3s' }
            })].concat(state !== 'live' ? [jsxs('div', {
              key: 'overlay',
              style: { position: 'absolute', inset: 0, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: '5px', textAlign: 'center', padding: '12px' },
              children: [
                jsx('span', { style: { color: SUB, fontSize: '13px', fontWeight: 600 }, children: state === 'connecting' ? 'connecting…' : state + ' — last frame' }),
                state === 'phone offline'
                  ? jsx('span', { style: { color: MUT, fontSize: '11px' }, children: 'check Wireless debugging on the phone, then tap ↻' })
                  : null,
                errDetail
                  ? jsx('span', { style: { color: MUT, fontSize: '10px', maxWidth: '95%', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }, children: errDetail })
                  : null
              ]
            })] : [])
          : jsx('span', { style: { color: MUT, fontSize: '13px' }, children: 'waiting for first frame…' })
      }),
      jsx(ModelPicker, { models, model, setModel }),
      jsx(GoalConsole, { state, running, paused, last, onSend: sendGoal, onControl: controlGoal }),
      jsxs('div', {
        style: { fontSize: '11px', color: MUT, textAlign: 'center', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' },
        children: [
          'mirrored from Samsung via Phantom Phone gateway · 2s poll',
          activeModel && ` · ${shortSlug(activeModel)}`
        ]
      })
    ]
  })
}

export default {
  id: 'phantom-phone-view',
  name: 'Phantom Phone',
  version: '1.3.0',
  description: 'Live phone mirror + goal console: watch your AI agent drive your Android phone in real time, with a per-goal vision-model picker.',
  register(ctx) {
    REST = ctx.rest
    ctx.register({
      id: 'pane',
      area: 'panes',
      title: 'Phantom Phone',
      data: { placement: 'right', width: '340px' },
      render: () => jsx(PhonePane, {})
    })
  }
}
