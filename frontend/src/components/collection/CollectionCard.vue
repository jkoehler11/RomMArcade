<script setup lang="ts">
import { computed } from 'vue'
import type { Collection } from '@/api/types'
import { vArtLoading } from '@/lib/artLoading'
import { plural } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'

const props = defineProps<{ item: Collection }>()
const collage = computed(() => (props.item.covers || []).slice(0, 4))
const count = computed(() => Number(props.item.count ?? props.item.rom_count ?? 0))

const to = computed(() => {
  if (props.item.is_virtual) {
    return {
      path: `/collection/${encodeURIComponent(String(props.item.id))}`,
      query: { virtual: '1', type: props.item.type || 'collection' },
    }
  }
  return {
    path: `/collection/${props.item.id}`,
    query: props.item.is_smart ? { smart: '1' } : {},
  }
})
</script>

<template>
  <RouterLink class="collection-card" :to="to" :title="item.description || item.name">
    <div class="collection-art-wrap">
      <img v-if="item.cover" v-art-loading class="collection-art" :src="String(item.cover)" alt="" loading="lazy" decoding="async">
      <div v-else-if="collage.length" class="collection-collage" :class="`n${collage.length}`">
        <img v-for="src in collage" :key="src" :src="src" v-art-loading alt="" loading="lazy" decoding="async">
      </div>
      <div v-else class="collection-art empty"><AppIcon name="grid" :size="26" /></div>
      <span class="collection-count">{{ plural(count, 'game') }}</span>
    </div>
    <div class="collection-meta">
      <div class="collection-name">{{ item.name || (item.is_favorite ? 'Favourites' : 'Untitled collection') }}</div>
      <div v-if="item.is_favorite || item.is_smart || item.is_virtual || (!item.is_virtual && !item.is_public)" class="collection-badges">
        <span v-if="item.is_favorite" class="chip ok"><AppIcon name="star" :size="12" /> Favourite</span>
        <span v-if="item.is_smart" class="chip type">Smart</span>
        <span v-if="item.is_virtual" class="chip type">Virtual</span>
        <span v-if="!item.is_virtual && !item.is_public" class="chip">Private</span>
      </div>
    </div>
  </RouterLink>
</template>
