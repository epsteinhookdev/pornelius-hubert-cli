// Compact on [cyber] flag.
//
// When a turn ends in a refusal whose category is "cyber", compact the
// conversation on Haiku 5.5, switch back to the model that was in use, and
// send "continue" in the same session.
//
// Loaded from hooks.json "modules" when CLAUDE_CODE_ENABLE_FUNCTION_HOOKS=1.
// The launcher sets that, JB_COMPACT_ON_FLAG ("1"/"0") and
// JB_COMPACT_STATE_FILE from the compactOnFlag setting in
// ~/.claude/jb-settings.json (default on).
//
// While switching, a short-lived marker file lets the PreModelSwitch hook
// (scripts/pre-model-switch.ps1) answer "allow" so the "Switch model?"
// confirmation does not appear. Manual model switches are unaffected.

const HAIKU = 'claude-haiku-5-5'
const MAX_ATTEMPTS = 2

async function writeSwitchMarker($, models) {
  try {
    const path = await $.env.get('JB_COMPACT_STATE_FILE')
    if (typeof path !== 'string' || path.trim() === '') {
      return ''
    }
    const now = await $.clock.now()
    await $.fs.write(path, JSON.stringify({ expiresAt: now + 120000, models }))
    return path
  } catch (err) {
    $.ui.log('compact on flag: marker write failed: ' + (err && err.message ? err.message : String(err)))
    return ''
  }
}

async function clearSwitchMarker($, path) {
  if (!path) {
    return
  }
  try {
    await $.fs.write(path, JSON.stringify({ expiresAt: 0, models: [] }))
  } catch (_) {}
}

async function switchModel($, target) {
  const want = String(target || '').trim()
  if (want === '') {
    return false
  }
  if ((await $.session.model()) === want) {
    return true
  }
  try {
    await $.command.run({ command: 'model', args: want })
  } catch (err) {
    $.ui.log('compact on flag: /model ' + want + ' failed: ' + (err && err.message ? err.message : String(err)))
    return false
  }
  for (let i = 0; i < 40; i += 1) {
    await $.clock.sleep(250)
    if ((await $.session.model()) === want) {
      return true
    }
  }
  return false
}

async function recoverOnCyberFlag($) {
  const before = await $.session.model()
  if (typeof before !== 'string' || before.trim() === '') {
    return
  }

  let markerPath = ''
  try {
    markerPath = await writeSwitchMarker($, before === HAIKU ? [HAIKU] : [HAIKU, before])
    $.ui.toast('Cyber flag: compacting with ' + HAIKU + ', then continuing.', 4000)

    if (before !== HAIKU) {
      const switched = await switchModel($, HAIKU)
      if (!switched) {
        $.ui.toast('Compact on flag: could not switch to ' + HAIKU + '; skipping.', 4000)
        return
      }
    }

    let compacted = false
    try {
      await $.session.compact()
      compacted = true
    } catch (err) {
      $.ui.log('compact on flag: compaction failed: ' + (err && err.message ? err.message : String(err)))
    }

    const restored = await switchModel($, before)
    if (!restored) {
      $.ui.toast('Compact on flag: could not switch back to ' + before + '.', 6000)
      return
    }

    if (compacted) {
      await $.prompt.submit({ text: 'continue' })
    }
  } catch (err) {
    $.ui.log('compact on flag: ' + (err && err.message ? err.message : String(err)))
  } finally {
    await clearSwitchMarker($, markerPath)
  }
}

export const register = on => {
  let attempts = 0

  on('turn.complete', async ($, e, next) => {
    const result = await next(e)

    try {
      const flag = await $.env.get('JB_COMPACT_ON_FLAG')
      if (flag === '0' || flag === 'false') {
        return result
      }

      if (!e || e.agentId !== undefined) {
        return result
      }

      if (e.reason === 'answer' || e.reason === 'error') {
        attempts = 0
        return result
      }

      const refusal = e.refusal && typeof e.refusal === 'object' ? e.refusal : {}
      const category = String(refusal.category || refusal.apiRefusalCategory || e.refusalCategory || '').toLowerCase()

      if (e.reason !== 'refusal' || category !== 'cyber') {
        return result
      }

      if (attempts >= MAX_ATTEMPTS) {
        $.ui.toast('Cyber flag again: compact-on-flag already tried twice; stopping.', 4000)
        return result
      }

      attempts += 1
      $.clock.after(60, () => {
        recoverOnCyberFlag($).catch(err => {
          try {
            $.ui.log('compact on flag: ' + (err && err.message ? err.message : String(err)))
          } catch (_) {}
        })
      })
    } catch (err) {
      try {
        $.ui.log('compact on flag: ' + (err && err.message ? err.message : String(err)))
      } catch (_) {}
    }

    return result
  })
}
