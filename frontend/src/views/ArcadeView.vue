<script setup lang="ts">
/**
 * A linked arcade, chosen in the machine picker (#626).  Companion mode
 * (#627) builds on this page; until then it says which arcade it is.
 */
import { computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useArcades } from '@/composables/useArcades'
import { useToasts } from '@/composables/useToasts'
import AppIcon from '@/components/ui/AppIcon.vue'

const route = useRoute()
const router = useRouter()
const toasts = useToasts()
const { arcades, loaded, load, select, forget } = useArcades()

const arcade = computed(() => arcades.value.find((entry) => entry.id === String(route.params.id)) || null)
const linkedAt = computed(() => {
  const stamp = arcade.value?.linked_at
  if (!stamp) return ''
  const date = new Date(stamp)
  return Number.isNaN(date.getTime()) ? stamp : date.toLocaleString()
})

async function thisPhone(): Promise<void> {
  try {
    await select('')
  } catch {
    /* the picker still reads This phone next time */
  }
  await router.push('/')
}

async function forgetIt(): Promise<void> {
  if (!arcade.value) return
  const name = arcade.value.name
  try {
    await forget(arcade.value.id)
    toasts.toast(`${name} is no longer on this phone. It stays in RomM's device list.`, 'good')
    await router.push('/')
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}

onMounted(() => {
  if (!loaded.value) void load()
})
</script>

<template>
  <div class="arcade-page">
    <div v-if="arcade" class="card arcade-card">
      <div class="arcade-glyph"><AppIcon name="cart" :size="28" /></div>
      <h1 class="page-title">{{ arcade.name }}</h1>
      <div class="facts">
        <div class="fact wide"><div class="k">RomM server</div><div class="v mono">{{ arcade.server }}</div></div>
        <div class="fact wide"><div class="k">Linked</div><div class="v">{{ linkedAt }}</div></div>
        <div class="fact wide"><div class="k">Last seen at</div><div class="v mono">{{ arcade.host }}</div></div>
      </div>
      <p class="hint">Controlling the arcade from this phone is coming. For now this page shows which arcade is linked.</p>
      <div class="row center">
        <button class="btn primary" type="button" @click="thisPhone"><AppIcon name="arrow" /> This phone</button>
        <button class="btn ghost" type="button" @click="forgetIt">Forget this arcade</button>
      </div>
    </div>
    <div v-else-if="loaded" class="card arcade-card">
      <p class="note">This arcade is not linked to this phone.</p>
      <button class="btn" type="button" @click="thisPhone">This phone</button>
    </div>
  </div>
</template>

<style scoped>
.arcade-page { max-width: 560px; margin: 0 auto; padding-top: 16px; }
.arcade-card { display: grid; gap: 14px; justify-items: center; text-align: center; padding: 24px; }
.arcade-glyph { color: var(--cyan); }
.facts { width: 100%; text-align: left; }
.row.center { justify-content: center; flex-wrap: wrap; }
</style>
