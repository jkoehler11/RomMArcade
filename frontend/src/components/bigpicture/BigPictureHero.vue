<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { InstalledRom, Rom } from '@/api/types'
import { useRomQuery } from '@/composables/queries'
import GameHeroStats from '@/components/game/GameHeroStats.vue'
import StockBanner from '@/components/game/StockBanner.vue'
import PlatformNameIcon from '@/components/ui/PlatformNameIcon.vue'

/**
 * The game under the ring, told large enough to read from a couch (#267).
 *
 * The name and platform come with the installed list, so they follow the ring
 * at once.  The rest is a read of its own: `detailId` trails the ring, so
 * crossing the wall does not ask RomM about every game on the way.
 */
const props = defineProps<{
  game: Rom
  detailId: number
  busy: boolean
}>()

const { rom: loaded } = useRomQuery(() => props.detailId)
/** The last answer may still be the previous game's. */
const detail = computed(() => (loaded.value && Number(loaded.value.id) === Number(props.game.id) ? loaded.value : null))

const artFailed = ref(false)
watch(() => props.game.id, () => { artFailed.value = false })
const art = computed(() => (detail.value?.hero && !artFailed.value ? detail.value.hero : ''))

const slug = computed(() => props.game.platform_fs_slug || props.game.platform_slug || '')
const facts = computed(() => [
  detail.value?.release_year,
  (detail.value?.developers || [])[0],
  ((detail.value?.genres || (props.game as unknown as InstalledRom).genres) || []).slice(0, 2).join(', '),
].map((fact) => String(fact || '').trim()).filter(Boolean))
</script>

<template>
  <section class="bp-hero" :aria-label="game.name">
    <img v-if="art" class="bp-hero-art" :src="art" alt="" @error="artFailed = true">
    <StockBanner v-else-if="detail" class="bp-hero-art bp-hero-stock" :rom="detail" />
    <div class="bp-hero-body">
      <p class="bp-hero-platform">
        <PlatformNameIcon :slug="slug" :size="20" />
        <span>{{ detail?.platform_name || slug }}</span>
      </p>
      <h2>{{ game.name }}</h2>
      <p v-if="busy" class="bp-hero-starting" role="status"><span class="spinner" /> Starting…</p>
      <template v-else>
        <p v-if="facts.length" class="bp-hero-facts">{{ facts.join(' · ') }}</p>
        <GameHeroStats v-if="detail" :rom="detail" not-played />
        <p v-if="detail?.summary" class="bp-hero-summary">{{ detail.summary }}</p>
      </template>
    </div>
  </section>
</template>

<style scoped>
.bp-hero {
  position: relative;
  flex: none;
  height: clamp(200px, 28vh, 320px);
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--panel);
}
.bp-hero-art {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
/* The words sit on the art, so the scrim stays dark past the text column at
   every width (the column is capped to 72% below, so the edge lands at about
   70% where alpha is still .92). */
.bp-hero-art + .bp-hero-body {
  background: linear-gradient(90deg, color-mix(in srgb, var(--bg) 95%, transparent) 0%, color-mix(in srgb, var(--bg) 92%, transparent) 75%, color-mix(in srgb, var(--bg) 10%, transparent) 100%);
}
/* The stock banner is dim already and keeps its console right of the text
   column, so its scrim is lighter and ends before the console. */
.bp-hero-stock { --console-x: 87%; }
.bp-hero-stock + .bp-hero-body {
  background: linear-gradient(90deg, color-mix(in srgb, var(--bg) 78%, transparent) 0%, color-mix(in srgb, var(--bg) 66%, transparent) 68%, color-mix(in srgb, var(--bg) 0%, transparent) 80%);
}
.bp-hero-body {
  position: relative;
  height: 100%;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 8px;
  padding: 20px 28px;
}
.bp-hero-body > * {
  /* The column narrows with the hero so the text never runs out of scrim. */
  max-width: min(62ch, 72%);
  margin: 0;
}
.bp-hero-platform {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--muted);
  font-size: 16px;
}
.bp-hero h2 {
  max-width: 24ch;
  font-size: clamp(24px, 3vw, 44px);
  font-weight: 800;
  line-height: 1.08;
  /* The clamp cuts at the box, so leave room for a g or a y. */
  padding-bottom: .14em;
  letter-spacing: -.02em;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.bp-hero-facts,
.bp-hero-starting {
  font-size: 17px;
}
.bp-hero-starting {
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--cyan);
}
.bp-hero-summary {
  color: var(--muted);
  font-size: 16px;
  line-height: 1.45;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
@media (max-height: 860px) {
  .bp-hero-summary { display: none; }
}
</style>
