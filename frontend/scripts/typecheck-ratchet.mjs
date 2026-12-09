#!/usr/bin/env node
/**
 * Typecheck with a ratchet.
 *
 * `vue-tsc --noEmit` against this repo's root tsconfig checks NOTHING: the file
 * has `"files": []` plus project references, and without `-b` or `-p` tsc
 * type-checks zero files. It has been exiting 0 for a long time while the real
 * project held 95 errors.
 *
 * Turning the real check on today would block the release on pre-existing work,
 * so this counts instead: the count may not go UP. Lower the baseline whenever
 * someone fixes a batch; never raise it to make a build pass.
 *
 * Deliberate type errors must make this fail. That is the control.
 */
import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const baselinePath = join(here, '..', 'typecheck-baseline.txt')
const baseline = Number(readFileSync(baselinePath, 'utf8').trim())

let out = ''
try {
  out = execFileSync('npx', ['vue-tsc', '-b', '--noEmit'], {
    cwd: join(here, '..'),
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'pipe'],
  })
} catch (error) {
  out = `${error.stdout || ''}${error.stderr || ''}`
}

const errors = out.split('\n').filter((line) => /error TS\d+/.test(line))
const count = errors.length

if (count === 0) {
  console.log(`typecheck: clean (baseline ${baseline})`)
  process.exit(0)
}

if (count > baseline) {
  console.error(`typecheck: ${count} errors, baseline is ${baseline} — this change added ${count - baseline}.`)
  // Print every one. A cap hid a deliberate error under tests/ during the
  // control run, which is the opposite of what a control is for.
  console.error(errors.join('\n'))
  process.exit(1)
}

console.log(`typecheck: ${count} known errors (baseline ${baseline}); no new ones.`)
if (count < baseline) {
  console.log(`typecheck: ${baseline - count} fixed — lower typecheck-baseline.txt to ${count} to lock it in.`)
}
