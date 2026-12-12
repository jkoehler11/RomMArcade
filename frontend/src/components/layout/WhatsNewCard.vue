<script setup lang="ts">
/**
 * #311: the layout changed under people, and notes only reach the people who
 * read them.  This is the one card that says so, on the first launch after an
 * upgrade — and it is a card, not a dialog: no focus trap, no scrim, so it
 * cannot fight the update banner for a click or become a second modal.
 *
 * Precedence (`fatal` > update banner > this) lives at the mount site, because
 * only the shell knows whether the app is apologising.
 */
import { computed } from 'vue'
import AppIcon from '@/components/ui/AppIcon.vue'
import { useStatusStore } from '@/composables/useStatus'

const status = useStatusStore()
const dismissed = defineModel<boolean>('dismissed', { default: false })

const lock = computed(() => status.status.value?.lock ?? status.status.value?.kiosk)
const bigPicture = computed(() => Boolean(lock.value?.enabled))

/**
 * Bullets are filtered by the install: telling someone about a mode they never
 * turned on, with a PIN they do not have, is two-thirds noise on a card whose
 * budget is three lines.  The layout bullet is for everyone.
 */
const bullets = computed(() => {
  const lines = [
    'A new layout: a sidebar, a cover grid, and a facts panel on the game page.',
  ]
  if (bigPicture.value) {
    lines.push(
      'Kiosk mode is now Big Picture, with a proper 10-foot layout.',
      'Big Picture asks for your PIN again when it has been left alone.',
    )
  }
  return lines
})

/** The proven path: a fresh install has nothing to have changed. */
const upgraded = computed(() => {
  const previous = status.status.value?.previous_version ?? ''
  const current = status.status.value?.version ?? ''
  return previous !== '' && previous !== current
})

const show = computed(() => upgraded.value && !dismissed.value)
</script>

<template>
  <section v-if="show" class="whats-new" role="status" aria-live="polite">
    <div class="wn-head">
      <AppIcon name="check" :size="16" />
      <strong>What's new in {{ status.status.value?.version }}</strong>
    </div>
    <ul>
      <li v-for="line in bullets" :key="line">{{ line }}</li>
    </ul>
    <div class="wn-actions">
      <button class="btn small primary" type="button" @click="dismissed = true">Got it</button>
      <!-- A plain link: offline it opens nothing, and a changelog must never be
           the thing standing between a person and their library. -->
      <a class="wn-link" :href="`https://github.com/jkoehler11/RomMArcade/releases/tag/v${status.status.value?.version}`" target="_blank" rel="noreferrer">
        Read the notes
      </a>
    </div>
  </section>
</template>

<style scoped>
/* Anchored above the library grid: a band, not a modal. */
.whats-new {
  max-width: 860px;
  margin: 0 auto 14px;
  padding: 14px 16px;
  border: 1px solid var(--line);
  border-left: 3px solid var(--cyan);
  border-radius: 10px;
  background: rgba(16, 21, 40, 0.9);
  display: grid;
  gap: 8px;
}
.wn-head { display: flex; align-items: center; gap: 8px; }
.whats-new ul { margin: 0; padding-left: 18px; display: grid; gap: 4px; color: var(--muted); }
.whats-new li { line-height: 1.45; }
.wn-actions { display: flex; align-items: center; gap: 14px; }
.wn-link { font-size: 13px; color: var(--cyan); }
</style>
