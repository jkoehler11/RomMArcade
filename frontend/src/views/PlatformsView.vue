<script setup lang="ts">
import { computed, ref } from 'vue'
import { useLocalStorage } from '@vueuse/core'
import { useRouter } from 'vue-router'
import { usePlatformsQuery } from '@/composables/queries'
import type { Platform } from '@/api/types'
import { groupByCompany, OTHER_COMPANY } from '@/lib/platforms'
import AppIcon from '@/components/ui/AppIcon.vue'
import CompanyShelf from '@/components/platform/CompanyShelf.vue'
import PlatformCard from '@/components/ui/PlatformCard.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import PageSkeleton from '@/components/ui/PageSkeleton.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import AddPlatformDialog from '@/components/platform/AddPlatformDialog.vue'

const router = useRouter()
const platformsQuery = usePlatformsQuery()
const filter = ref<'games' | 'empty'>('games')
const addOpen = ref(false)
/** One flat grid, or one shelf per company. By company is the default,
 *  and the choice is remembered. */
const layout = useLocalStorage<'shelf' | 'company'>('rommarcade.platforms.layout', 'company')

const gameCount = (platform: Platform): number => Number(platform.game_count ?? platform.rom_count) || 0
const family = (platform: Platform): string => String(platform.slug || platform.fs_slug || '').toLowerCase()

const systems = computed(() => platformsQuery.platforms.value.filter((platform) => platform.is_game_platform !== false))

const familyGames = computed(() => {
  const counts = new Map<string, number>()
  for (const platform of systems.value) {
    counts.set(family(platform), (counts.get(family(platform)) || 0) + gameCount(platform))
  }
  return counts
})

const withGames = computed(() => systems.value.filter((platform) => gameCount(platform) > 0))
const withoutGames = computed(() =>
  systems.value.filter((platform) => gameCount(platform) === 0 && !familyGames.value.get(family(platform))),
)
const shown = computed(() => (filter.value === 'empty' ? withoutGames.value : withGames.value))
const companies = computed(() => groupByCompany(shown.value))
/** One "Other" shelf is every platform under a heading that says nothing. */
const hasCompanies = computed(() => companies.value.some((group) => group.name !== OTHER_COMPANY))
const byCompany = computed(() => layout.value === 'company' && hasCompanies.value)
const sub = computed(() =>
  filter.value === 'empty'
    ? `${shown.value.length} system${shown.value.length === 1 ? '' : 's'} with no games yet`
    : `${shown.value.length} system${shown.value.length === 1 ? '' : 's'} in this library`,
)

function addButton(): void {
  addOpen.value = true
}

async function added(created: Platform): Promise<void> {
  filter.value = 'empty'
  await platformsQuery.refetch()
  const slug = created.fs_slug || created.slug
  if (slug) await router.push(`/platform/${encodeURIComponent(slug)}`)
}
</script>

<template>
  <PageSkeleton v-if="platformsQuery.isPending.value" :cards="10" />
  <template v-else>
    <PageHeader eyebrow="Browse" title="Platforms" :sub="sub">
      <template #actions>
        <button class="btn primary" type="button" @click="addButton"><AppIcon name="plus" /> Add platform</button>
      </template>
    </PageHeader>

    <div class="platform-toolbar">
      <div class="chip-row platform-filter" role="group" aria-label="Filter platforms">
        <button
          class="chip-btn"
          :class="{ active: filter === 'games' }"
          type="button"
          :aria-pressed="filter === 'games'"
          @click="filter = 'games'"
        >
          With games · {{ withGames.length }}
        </button>
        <button
          class="chip-btn"
          :class="{ active: filter === 'empty' }"
          type="button"
          :aria-pressed="filter === 'empty'"
          @click="filter = 'empty'"
        >
          Without games · {{ withoutGames.length }}
        </button>
      </div>

      <div v-if="hasCompanies" class="chip-row platform-layout" role="group" aria-label="Platform layout">
        <button
          class="chip-btn"
          :class="{ active: layout === 'shelf' }"
          type="button"
          :aria-pressed="layout === 'shelf'"
          title="One grid of every platform"
          @click="layout = 'shelf'"
        >
          <AppIcon name="grid" :size="15" /> All systems
        </button>
        <button
          class="chip-btn"
          :class="{ active: layout === 'company' }"
          type="button"
          :aria-pressed="layout === 'company'"
          title="One shelf per company"
          @click="layout = 'company'"
        >
          <AppIcon name="globe" :size="15" /> By company
        </button>
      </div>
    </div>

    <p v-if="filter === 'empty'" class="note platform-filter-note">
      RomM lists these platforms without games. Open one and use Upload game to put the first ROM in it.
    </p>

    <template v-if="byCompany">
      <CompanyShelf
        v-for="group in companies"
        :key="group.key"
        :name="group.name"
        :platforms="group.platforms"
        :games="group.games"
      />
    </template>

    <div v-else-if="shown.length" class="rail-track">
      <PlatformCard v-for="platform in shown" :key="platform.id" :platform="platform" />
    </div>

    <EmptyState
      v-else-if="filter === 'empty'"
      glyph="grid"
      title="No empty platforms"
      body="Every platform RomM knows already has at least one game. Use Add platform to create one it doesn't list."
    >
      <button class="btn" type="button" @click="addButton"><AppIcon name="plus" /> Add platform</button>
    </EmptyState>

    <EmptyState
      v-else
      glyph="grid"
      title="No platforms with games"
      :body="withoutGames.length
        ? `RomM knows ${withoutGames.length} platform${withoutGames.length === 1 ? '' : 's'} with no games. Open Without games to pick one and upload its first ROM.`
        : 'RomM reports no platform with games on this server. Create one to start a shelf.'"
    >
      <button class="btn" type="button" @click="addButton"><AppIcon name="plus" /> Add platform</button>
    </EmptyState>

    <AddPlatformDialog v-model:visible="addOpen" @added="added" />
  </template>
</template>
