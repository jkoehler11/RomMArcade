<script setup lang="ts">
import { computed, ref } from 'vue'
import type { RomDetail } from '@/api/types'
import { useCollectionsQuery } from '@/composables/queries'
import AppIcon from '../ui/AppIcon.vue'
import CollectionPickerDialog from '../collection/CollectionPickerDialog.vue'

const props = defineProps<{ rom: RomDetail }>()
const collectionsQuery = useCollectionsQuery()
const pickerOpen = ref(false)

const mine = computed(() =>
  collectionsQuery.collections.value.filter((item) => !item.is_smart && !item.is_virtual),
)
const holding = computed(() =>
  mine.value.filter((item) => (item.rom_ids || []).includes(Number(props.rom.id))),
)
const canWrite = computed(() => collectionsQuery.data.value?.can_write !== false)
</script>

<template>
  <div class="collections-block">
    <h2 class="section-title"><AppIcon name="folder" /> Your collections</h2>
    <div class="collection-chips">
      <RouterLink
        v-for="item in holding"
        :key="item.id"
        class="chip link"
        :to="`/collection/${item.id}`"
        :title="item.description || ''"
      >
        <AppIcon :name="item.is_favorite ? 'star' : 'grid'" :size="13" />
        {{ item.name || (item.is_favorite ? 'Favourites' : 'Untitled') }}
      </RouterLink>
      <button v-if="canWrite" class="chip add" type="button" @click="pickerOpen = true">
        <AppIcon name="plus" :size="13" /> {{ holding.length ? 'Edit collections' : 'Add to collection' }}
      </button>
      <span v-if="!canWrite && !holding.length" class="note inline">Pair RomMArcade again to use collections.</span>
    </div>
    <CollectionPickerDialog v-model:visible="pickerOpen" :rom="rom" />
  </div>
</template>
