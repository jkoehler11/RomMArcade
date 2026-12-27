<script setup lang="ts">
/** The menu a held A opens, over the platform or the game it is about. */
import { nextTick, onMounted, ref, watch } from 'vue'
import AppIcon from '@/components/ui/AppIcon.vue'
import type { Menu, MenuItem } from './useKioskMenu'

const props = defineProps<{ menu: Menu; items: MenuItem[] }>()
const emit = defineEmits<{ pick: [item: MenuItem]; close: [] }>()
const root = ref<HTMLElement | null>(null)
function focus(): void {
  const items = [...root.value?.querySelectorAll<HTMLElement>('[role=menuitem]:not([disabled])') ?? []]
  ;(items.find((item) => item.dataset.item === props.menu.at) ?? items[0])?.focus({ preventScroll: true })
}
onMounted(focus)
watch(() => props.menu, () => { void nextTick(focus) })
</script>

<template>
  <div class="bp-menu-back" @click.self="emit('close')">
    <div ref="root" class="bp-menu" role="menu" :aria-label="menu.title">
      <header>
        <h2>{{ menu.title }}</h2>
        <p v-if="menu.note">{{ menu.note }}</p>
      </header>
      <button
        v-for="item in items"
        :key="item.id"
        class="bp-menu-item"
        :class="{ danger: item.danger }"
        type="button"
        role="menuitem"
        :data-item="item.id"
        :disabled="item.disabled"
        @click="emit('pick', item)"
      >
        <AppIcon :name="item.icon" :size="24" />
        <span class="n">{{ item.label }}</span>
        <span v-if="item.hint" class="h">{{ item.hint }}</span>
      </button>
    </div>
  </div>
</template>
