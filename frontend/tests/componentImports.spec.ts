/**
 * A component used in a template but never imported renders as an unknown,
 * empty element, and nothing fails: vue-tsc and the build both pass.  The
 * Jukebox lost its title and Refresh button that way.  The compiler knows: a
 * name it cannot bind in the script becomes a runtime `resolveComponent`.
 */
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { compileScript, parse } from 'vue/compiler-sfc'

/** Registered on the app itself, so no file imports them. */
const GLOBAL = new Set(['RouterLink', 'RouterView'])
const root = path.resolve(process.cwd(), 'src')
const files = readdirSync(root, { recursive: true, encoding: 'utf8' }).filter((file) => file.endsWith('.vue'))

function unresolved(source: string, filename: string): string[] {
  const { descriptor } = parse(source, { filename })
  if (!descriptor.scriptSetup || !descriptor.template) return []
  const { content } = compileScript(descriptor, { id: 'test', inlineTemplate: true })
  return [...content.matchAll(/_resolveComponent\("([^"]+)"/g)].map((hit) => hit[1]!).filter((name) => !GLOBAL.has(name))
}

describe('template components', () => {
  it('notices one that was never imported', () => {
    expect(unresolved('<script setup lang="ts">const a = 1</script><template><PageHeader :a="a" /></template>', 'X.vue'))
      .toEqual(['PageHeader'])
  })

  it('are all imported by the file that uses them', () => {
    expect(files.length).toBeGreaterThan(50)
    const missing = files.flatMap((file) => unresolved(readFileSync(path.join(root, file), 'utf8'), file).map((name) => `${file}: ${name}`))
    expect(missing).toEqual([])
    // It compiles every component, which takes a while on a busy machine.
  }, 30_000)
})
