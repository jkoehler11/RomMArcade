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
import { changesSince } from '@/lib/changes'

const status = useStatusStore()
const dismissed = defineModel<boolean>('dismissed', { default: false })

const lock = computed(() => status.status.value?.lock ?? status.status.value?.kiosk)
const bigPicture = computed(() => Boolean(lock.value?.enabled))

/**
 * The bullets come from `lib/changes`, which selects every release newer than
 * the version this home was last on — so a 0.20.5 home sees 0.20.6's and
 * 0.21.0's lines in one card instead of only the latest (#325).  An empty list
 * means "nothing you can see", and draws nothing.
 */
const bullets = computed(() =>
  changesSince({
    previous: status.status.value?.previous_version ?? '',
    current: status.status.value?.version ?? '',
    bigPicture: bigPicture.value,
  }),
)

const show = computed(() => bullets.value.length > 0 && !dismissed.value)
</script>

<template>
  <section v-if="show" class="whats-new" role="status" aria-live="polite">
    <div class="wn-head">
      <AppIcon name="check" :size="16" />
      <strong>What's new in {{ status.status.value?.version }}</strong>
    </div>
    <ul>
      <li v-for="line in bullets" :key="line.text">{{ line.text }}</li>
    </ul>
    <div class="wn-actions">
      <!-- Quiet on purpose: on a not-connected home this card shares the page
           with the zero state's `Server settings`, and a changelog must never
           out-shout the control that gets a server connected (ux). -->
      <button class="btn small" type="button" @click="dismissed = true">Got it</button>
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
