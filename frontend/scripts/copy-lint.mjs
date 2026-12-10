#!/usr/bin/env node
/**
 * Copy lint: the mechanical half of docs/voice.md.
 *
 * It checks two things a reviewer should never have to:
 *   1. banned phrases (sentence-level, case-insensitive),
 *   2. mechanical tells: em dashes and curly quotes in user-facing source.
 *
 * It is deliberately NOT a vocabulary filter. `key`, `core`, `platform` and
 * `enhance` are domain words here; a generic "AI word" list would flag half the
 * settings page and teach nobody anything.
 *
 * Usage:
 *   node scripts/copy-lint.mjs                  check frontend/src
 *   node scripts/copy-lint.mjs --self-test      prove the rules can fail
 *   node scripts/copy-lint.mjs a.vue b.vue      check specific files
 *
 * A line that genuinely needs a banned phrase (a parser message quoted back at
 * the user, a test fixture) carries `copy-lint-ignore` in a comment on that
 * line. Every one of those is a review question, which is the point.
 */
import { readFileSync, readdirSync, statSync, existsSync } from 'node:fs'
import { join, relative, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { execFileSync } from 'node:child_process'

const here = dirname(fileURLToPath(import.meta.url))
const root = join(here, '..')
const srcRoot = join(root, 'src')

const PHRASES = [
  'something went wrong',
  'an error occurred',
  'please try again later',
  'please try again',
  'successfully',
  'oops',
  'uh oh',
  'seamlessly',
  'effortless',
  'in order to',
  'make sure to',
  'note that',
  'simply',
]

// Punctuation cosplay. Both are AI tells in prose and both are invisible in a diff.
const TELLS = [
  { re: /\u2014/g, name: 'em dash', fix: 'a full stop, a comma, or a colon' },
  { re: /\u2018|\u2019/g, name: 'curly single quote', fix: "an apostrophe (')" },
  { re: /\u201c|\u201d/g, name: 'curly double quote', fix: 'a straight quote (")' },
]

const EXT = new Set(['.vue', '.ts', '.js'])

// A lone em dash is this app's "no value" glyph, not prose: a table cell with
// nothing in it, a missing install path. Prose is where an em dash joins two
// clauses. Strip only the exact standalone forms so the rule keeps firing on
// `Patch applied — retry` and on `>— back</div>`.
const NULL_VALUE = /(?:return\s+|=>\s*|[=|,:?(]\s*)['"`]\u2014['"`](?=\s*(?:[)\]};,<]|$))/g
const NULL_NODE = />\s*\u2014\s*</g

function withoutNullGlyph(line) {
  return line.replace(NULL_VALUE, '$1X').replace(NULL_NODE, '><')
}

/** Remove comments so a rule never fires on the notes we write for each other. */
function stripComments(text) {
  return text
    .replace(/<!--[\s\S]*?-->/g, (m) => m.replace(/[^\n]/g, ' '))
    .replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ' '))
    .replace(/(^|[^:])\/\/[^\n]*/g, (m, lead) => lead + ' '.repeat(m.length - lead.length))
}

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    if (name === 'node_modules' || name.startsWith('.')) continue
    const full = join(dir, name)
    const st = statSync(full)
    if (st.isDirectory()) walk(full, out)
    else if (EXT.has(full.slice(full.lastIndexOf('.')))) out.push(full)
  }
  return out
}

export function lintText(raw, file) {
  const bare = stripComments(raw)
  const findings = []
  const rawLines = raw.split('\n')
  bare.split('\n').forEach((line, i) => {
    if (rawLines[i]?.includes('copy-lint-ignore')) return
    const lower = line.toLowerCase()
    for (const phrase of PHRASES) {
      if (lower.includes(phrase)) {
        findings.push({ file, line: i + 1, rule: 'phrase', detail: `"${phrase}"`, fix: 'say the thing (docs/voice.md rule 3)' })
      }
    }
    for (const tell of TELLS) {
      tell.re.lastIndex = 0
      const subject = tell.name === 'em dash' ? withoutNullGlyph(line) : line
      if (tell.re.test(subject)) {
        findings.push({ file, line: i + 1, rule: 'tell', detail: tell.name, fix: tell.fix })
      }
    }
  })
  return findings
}

function selfTest() {
  const good = `<template><p>Your library didn't load. Try again.</p></template>\n`
  const bad = `<template><p>Something went wrong — please try again later.</p></template>\n`
  const ignored = `<template><p>Something went wrong.</p><!-- copy-lint-ignore: quoted from {@link X} --></template>\n`
  // The null glyph is a value, not a sentence: it must pass in both shapes and
  // must not become a blanket licence for a prose em dash.
  const glyph = [
    `const label = fmtPlaytime(total) || '—'`,
    `if (!total) return '—'`,
    `<div class="v">{{ rom.target || '—' }}</div>`,
    `<div class="state-shot empty">—</div>`,
  ]
  const glyphProse = `<p>— back to the library</p>\n`
  const failures = []
  if (lintText(good, 'good.vue').length) failures.push('the positive fixture was flagged')
  const badHits = lintText(bad, 'bad.vue')
  if (!badHits.some((h) => h.rule === 'phrase')) failures.push('the banned phrase was not flagged')
  if (!badHits.some((h) => h.detail === 'em dash')) failures.push('the em dash was not flagged')
  if (lintText(ignored, 'ignored.vue').length) failures.push('copy-lint-ignore did not suppress the line')
  for (const line of glyph) {
    if (lintText(`${line}\n`, 'glyph.vue').length) failures.push(`the null glyph was flagged: ${line}`)
  }
  if (!lintText(glyphProse, 'glyphprose.vue').some((h) => h.detail === 'em dash')) {
    failures.push('a prose em dash next to a tag was not flagged')
  }
  if (failures.length) {
    console.error('copy-lint self-test FAILED: ' + failures.join('; '))
    process.exit(1)
  }
  console.log(`copy-lint self-test ok: 5 fixtures, ${badHits.length} expected hits, null glyph allowed`)
}

const args = process.argv.slice(2)
if (args.includes('--self-test')) {
  selfTest()
} else if (args.includes('--changed')) {
  // Gate what this branch touches, not the whole tree: each copy wave cleans its
  // own files, and a wave cannot "fix" its count by leaving an exemption behind.
  const refArg = args[args.indexOf('--changed') + 1]
  const base = refArg && !refArg.startsWith('--') ? refArg : 'origin/main'
  // Compare the base against the working tree, not base...HEAD: a wave is
  // reviewed as uncommitted edits as often as a branch, and a lint that only
  // looks at commits passes the tree it is standing in.
  const changed = execFileSync('git', ['diff', '--name-only', '--diff-filter=ACMR', base], {
    cwd: root,
    encoding: 'utf8',
  })
    .split('\n')
    .map((p) => p.trim())
    .filter((p) => p.startsWith('frontend/src/') && EXT.has(p.slice(p.lastIndexOf('.'))))
  if (!changed.length) {
    console.log(`copy-lint: no frontend/src files changed against ${base}`)
    process.exit(0)
  }
  const repoRoot = execFileSync('git', ['rev-parse', '--show-toplevel'], { cwd: root, encoding: 'utf8' }).trim()
  const findings = changed.flatMap((p) => lintText(readFileSync(join(repoRoot, p), 'utf8'), p))
  for (const f of findings) {
    console.log(`${f.file}:${f.line}  ${f.rule}: ${f.detail} -> ${f.fix}`)
  }
  if (findings.length) {
    console.error(`copy-lint: ${findings.length} finding(s) in ${changed.length} changed file(s) against ${base}`)
    process.exit(1)
  }
  console.log(`copy-lint: ${changed.length} changed file(s) clean against ${base}`)
} else {
  const explicit = args.filter((a) => !a.startsWith('--'))
  const files = explicit.length ? explicit : walk(srcRoot)
  const findings = files.flatMap((f) => {
    if (!existsSync(f)) return []
    return lintText(readFileSync(f, 'utf8'), relative(root, f))
  })
  for (const f of findings) {
    console.log(`${f.file}:${f.line}  ${f.rule}: ${f.detail} -> ${f.fix}`)
  }
  const summary = `${findings.length} finding${findings.length === 1 ? '' : 's'} in ${files.length} files`
  if (findings.length) {
    console.error(`copy-lint: ${summary}`)
    process.exit(1)
  }
  console.log(`copy-lint: ${summary}`)
}
