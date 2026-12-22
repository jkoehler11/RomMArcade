<script setup lang="ts">
import { computed, reactive, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useQuery } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { IgdbCard, RomDetail } from '@/api/types'
import { useSimilarSource } from '@/lib/storage'
import { toast } from '@/composables/useToasts'
import AppIcon from '@/components/ui/AppIcon.vue'
import PlatformNameIcon from '@/components/ui/PlatformNameIcon.vue'

const props = defineProps<{ rom: RomDetail }>()
const router = useRouter()
const source = useSimilarSource()

// A cover that fails to load must fall back to the name, like every other
// shelf tile; the browser's broken-image glyph is not a card.
const brokenCovers = reactive(new Set<string>())
watch(() => props.rom.id, () => brokenCovers.clear())

function coverFailed(key: string): void {
  brokenCovers.add(key)
}

function igdbKey(card: IgdbCard): string {
  return `igdb:${card.igdb_id || card.id || card.name}`
}

const rommQuery = useQuery({
  queryKey: computed(() => keys.romSimilar(props.rom.id)),
  queryFn: () => api.romSimilar(props.rom.id),
  enabled: computed(() => source.value === 'romm'),
  staleTime: 300_000,
})

const rommItems = computed(() => rommQuery.data.value?.items || [])
const igdbItems = computed<IgdbCard[]>(() => props.rom.similar_igdb || [])
const items = computed(() => (source.value === 'igdb' ? igdbItems.value.length : rommItems.value.length))
const loading = computed(() => source.value === 'romm' && rommQuery.isPending.value)

function reasonText(reason: { facet?: string; value?: string } | undefined): string {
  if (!reason) return ''
  if (reason.facet === 'igdb') return 'Similar on IGDB'
  if (reason.facet === 'decade') return `${reason.value}s`
  if (reason.facet === 'top_rated') return 'Highly rated'
  return reason.value || ''
}

function openRomm(id: number): void {
  void router.push(`/game/${id}`)
}

async function openIgdb(card: IgdbCard): Promise<void> {
  const id = Number(card.igdb_id || card.id || 0)
  if (id) {
    try {
      const local = await api.romByIgdb(id)
      if (local?.id) {
        openRomm(local.id)
        return
      }
    } catch {
      /* the local lookup is best effort */
    }
  }
  const url = card.slug ? `https://www.igdb.com/games/${card.slug}` : ''
  if (url) window.open(url, '_blank', 'noopener,noreferrer')
  else toast('That game is not in this library and has no IGDB page.', 'info')
}
</script>

<template>
  <section v-if="loading || items || rommQuery.data.value?.unsupported === false" class="similar-block">
    <div class="section-head">
      <h2 class="section-title"><AppIcon name="controller" /> Similar games</h2>
      <div class="chip-row">
        <button class="chip-btn" :class="{ active: source === 'romm' }" type="button" @click="source = 'romm'">RomM</button>
        <button class="chip-btn" :class="{ active: source === 'igdb' }" type="button" @click="source = 'igdb'">IGDB</button>
      </div>
    </div>

    <p v-if="loading" class="note">Looking through the library…</p>
    <p v-else-if="!items" class="note">
      {{ source === 'igdb'
        ? 'RomM has no IGDB similar-games list for this title.'
        : 'No game in this library resembles this one yet.' }}
    </p>

    <div v-else-if="source === 'romm'" class="similar-grid">
      <button v-for="item in rommItems" :key="item.id" class="similar-card" type="button" @click="openRomm(item.id)">
        <div class="similar-art">
          <img
            v-if="item.cover && !brokenCovers.has(`rom:${item.id}`)"
            :src="`/api/cover/${item.id}?size=small`"
            alt=""
            loading="lazy"
            @error="coverFailed(`rom:${item.id}`)"
          >
          <span v-else class="similar-fallback">{{ item.name }}</span>
        </div>
        <span class="similar-name">{{ item.name }}</span>
        <span class="similar-sub name-line">
          <PlatformNameIcon :slug="item.platform_slug" :size="14" />
          <span>{{ item.platform_name }}</span>
        </span>
        <span v-if="item.reasons.length" class="similar-why">{{ reasonText(item.reasons[0]) }}</span>
      </button>
    </div>

    <div v-else class="similar-grid">
      <button v-for="item in igdbItems" :key="item.igdb_id" class="similar-card" type="button" @click="openIgdb(item)">
        <div class="similar-art">
          <img
            v-if="item.cover_url && !brokenCovers.has(igdbKey(item))"
            :src="item.cover_url"
            alt=""
            loading="lazy"
            @error="coverFailed(igdbKey(item))"
          >
          <span v-else class="similar-fallback">{{ item.name }}</span>
        </div>
        <span class="similar-name">{{ item.name }}</span>
        <span class="similar-sub">IGDB</span>
        <span class="similar-why">Not necessarily in your library</span>
      </button>
    </div>
  </section>
</template>

<style scoped>
.section-head { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; margin-bottom: 10px; }
.section-head .section-title { margin: 0; }
.similar-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 12px; }
.similar-card { display: grid; gap: 4px; text-align: left; background: none; border: 0; padding: 0; color: var(--text); cursor: pointer; }
.similar-art { aspect-ratio: 3 / 4; border-radius: 10px; overflow: hidden; border: 1px solid var(--line); background: var(--panel-2); display: grid; place-items: center; }
.similar-art img { width: 100%; height: 100%; object-fit: cover; }
.similar-fallback { padding: 10px; font-size: 13px; color: var(--muted); text-align: center; }
.similar-name { font-size: 13.5px; font-weight: 650; line-height: 1.3; }
.similar-sub { font-family: var(--mono); font-size: 11px; color: var(--muted-2); text-transform: uppercase; letter-spacing: .05em; }
.similar-why { font-size: 11.5px; color: var(--cyan); }
</style>
