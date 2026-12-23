<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api } from '@/api/client'
import type { ServerPermission } from '@/api/types'
import AppIcon from '../ui/AppIcon.vue'

/** What RomM lets this machine do, and how to get what is missing. */
const props = defineProps<{
  /** Changes when the server or its sign-in does, which asks again. */
  signIn: string
}>()
defineEmits<{ pair: [] }>()

const rows = ref<ServerPermission[]>([])
const known = ref(false)
const loading = ref(true)
const failed = ref('')

let asked = 0
async function load(): Promise<void> {
  const mine = ++asked
  loading.value = true
  failed.value = ''
  try {
    const answer = await api.serverPermissions()
    if (mine !== asked) return
    known.value = answer.known
    rows.value = answer.permissions
  } catch (error) {
    if (mine !== asked) return
    failed.value = error instanceof Error ? error.message : String(error)
  } finally {
    if (mine === asked) loading.value = false
  }
}
watch(() => props.signIn, load, { immediate: true })

const granted = computed(() => rows.value.filter((row) => row.granted))
/** The account has these, so a new pairing brings them. */
const pairable = computed(() => rows.value.filter((row) => !row.granted && row.account_has))
const withheld = computed(() => rows.value.filter((row) => !row.account_has))
</script>

<template>
  <div class="card permissions">
    <div class="card-head">
      <div class="grow">
        <h3>Permissions</h3>
        <p class="sub">What RomM lets RomMArcade do on the active server.</p>
      </div>
    </div>

    <p v-if="loading" class="hint" role="status">Asking RomM…</p>
    <p v-else-if="failed" class="hint bad" data-test="permissions-failed">{{ failed }}</p>
    <template v-else-if="!known">
      <p class="hint" data-test="permissions-unknown">RomM doesn't say which permissions this token has. Pair again to get one with everything your account allows.</p>
    </template>
    <template v-else>
      <p v-if="!pairable.length && !withheld.length" class="hint good" data-test="permissions-all">RomMArcade has every permission it uses.</p>
      <section v-if="pairable.length" data-test="permissions-pairable">
        <h4>Missing until you pair again</h4>
        <ul><li v-for="row in pairable" :key="row.scope" class="missing"><AppIcon name="close" :size="14" /> {{ row.words }}</li></ul>
      </section>
      <section v-if="withheld.length" data-test="permissions-withheld">
        <h4>Not allowed for your RomM account</h4>
        <ul><li v-for="row in withheld" :key="row.scope" class="missing"><AppIcon name="close" :size="14" /> {{ row.words }}</li></ul>
        <p class="hint">Ask your RomM admin for these, then pair again.</p>
      </section>
      <section v-if="granted.length" data-test="permissions-granted">
        <h4>Allowed</h4>
        <ul><li v-for="row in granted" :key="row.scope"><AppIcon name="check" :size="14" /> {{ row.words }}</li></ul>
      </section>
    </template>

    <div v-if="!loading && !failed && (!known || pairable.length)" class="row end">
      <button class="btn" type="button" data-test="permissions-pair" @click="$emit('pair')"><AppIcon name="server" /> Pair again</button>
    </div>
  </div>
</template>

<style scoped>
.permissions { display: grid; gap: 14px; }
.permissions .card-head { margin-bottom: 0; }
h4 { margin: 0 0 8px; font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: .06em; }
ul { margin: 0; padding: 0; list-style: none; display: grid; grid-template-columns: repeat(auto-fill, minmax(min(260px, 100%), 1fr)); gap: 6px 16px; font-size: 14px; }
li { display: flex; align-items: center; gap: 8px; }
li :deep(svg) { flex: none; color: var(--green); }
li.missing :deep(svg) { color: var(--red); }
section .hint { margin: 8px 0 0; }
</style>
