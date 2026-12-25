<script setup lang="ts">
/**
 * Troubleshoot one game: the checks come from the service (`GET
 * /api/roms/<id>/troubleshoot`) so they read the same install, mapping, BIOS
 * and log state Play does.  The person can press Check again after fixing
 * something, or jump to the platform or emulator page from a fix button.
 */
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import Dialog from 'primevue/dialog'
import { api } from '@/api/client'
import type { TroubleshootCheck } from '@/api/types'
import AppIcon from '@/components/ui/AppIcon.vue'
import type { IconName } from '@/components/ui/icons'

const props = defineProps<{
  visible: boolean
  rom: { id: number; name: string } | null
}>()
const emit = defineEmits<{ (event: 'update:visible', value: boolean): void }>()

const router = useRouter()
const checks = ref<TroubleshootCheck[]>([])
const loading = ref(false)
let sequence = 0

const title = computed(() => (props.rom ? `Troubleshoot ${props.rom.name}` : 'Troubleshoot'))
const shown = computed({
  get: () => props.visible,
  set: (value: boolean) => emit('update:visible', value),
})
const ordered = computed(() => {
  const rank: Record<string, number> = { bad: 0, warn: 1, info: 2, ok: 3 }
  return checks.value
    .map((check, index) => ({ check, index }))
    .sort((left, right) => {
      const a = left.check.log ? 9 : (rank[left.check.level] ?? 4)
      const b = right.check.log ? 9 : (rank[right.check.level] ?? 4)
      return a - b || left.index - right.index
    })
    .map((row) => row.check)
})

const ICONS: Record<string, IconName> = {
  ok: 'check',
  bad: 'close',
  warn: 'alert',
  info: 'info',
}

async function runChecks(): Promise<void> {
  if (!props.rom) return
  const current = ++sequence
  loading.value = true
  try {
    const result = await api.romTroubleshoot(props.rom.id)
    if (current !== sequence) return
    checks.value = Array.isArray(result.checks) ? result.checks : []
  } catch (error) {
    if (current !== sequence) return
    const message = error instanceof Error ? error.message : String(error)
    checks.value = [{
      level: 'bad',
      title: "Troubleshoot couldn't check this game",
      detail: `${message} Press Check again. If it still fails, check the server in Settings.`,
    }]
  } finally {
    if (current === sequence) loading.value = false
  }
}

function close(): void {
  emit('update:visible', false)
}

function runFix(check: TroubleshootCheck): void {
  if (!check.fix?.to) return
  close()
  void router.push(check.fix.to)
}

watch(
  () => [props.visible, props.rom?.id] as const,
  ([open, id]) => {
    if (open && id) {
      checks.value = []
      void runChecks()
    }
  },
  { immediate: true },
)
</script>

<template>
  <Dialog
    v-model:visible="shown"
    modal
    :draggable="false"
    :header="title"
    :style="{ width: 'min(680px, calc(100vw - 28px))' }"
    class="troubleshoot-dialog"
  >
    <div class="ts-body" data-testid="troubleshoot-body">
      <p class="ts-sub">What could keep it from starting, and a fix where there is one.</p>
      <p v-if="loading && !checks.length" class="ts-loading">
        <span class="spinner" /> Checking…
      </p>
      <ul v-else class="ts-list">
        <li v-for="(check, index) in ordered" :key="`${index}-${check.title}`" class="ts-row" :class="check.level">
          <span class="ts-ic"><AppIcon :name="ICONS[check.level] || 'info'" :size="16" /></span>
          <div class="ts-k">
            <b>{{ check.title }}</b>
            <pre v-if="check.log" class="ts-out">{{ check.detail }}</pre>
            <span v-else-if="check.detail" class="ts-detail">{{ check.detail }}</span>
          </div>
          <button v-if="check.fix && check.fix.to" class="btn small" type="button" @click="runFix(check)">
            {{ check.fix.label }}
          </button>
        </li>
      </ul>
    </div>
    <template #footer>
      <div class="ts-foot">
        <button class="btn ghost" type="button" @click="close">Close</button>
        <button class="btn primary" type="button" :disabled="loading" @click="runChecks">
          <span v-if="loading" class="spinner" />{{ loading ? 'Checking…' : 'Check again' }}
        </button>
      </div>
    </template>
  </Dialog>
</template>

<style scoped>
.ts-body { display: grid; gap: 14px; max-height: 60vh; overflow: auto; padding-right: 2px; }
.ts-sub { margin: 0; color: var(--muted); font-size: 13.5px; line-height: 1.5; }
.ts-loading { display: flex; align-items: center; gap: 8px; margin: 0; color: var(--muted); font-size: 14px; }
.ts-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
.ts-row {
  display: grid; grid-template-columns: 24px minmax(0, 1fr) auto; gap: 10px;
  align-items: start; padding: 11px 12px; border: 1px solid var(--line-soft);
  border-radius: 10px; background: color-mix(in srgb, var(--panel) 50%, transparent);
}
.ts-ic {
  width: 24px; height: 24px; display: grid; place-items: center; border-radius: 50%;
  border: 1px solid var(--line); color: var(--muted);
}
.ts-row.ok .ts-ic { color: var(--green); border-color: color-mix(in srgb, var(--green) 35%, transparent); background: color-mix(in srgb, var(--green) 8%, transparent); }
.ts-row.bad .ts-ic { color: var(--red); border-color: color-mix(in srgb, var(--red) 40%, transparent); background: color-mix(in srgb, var(--red) 8%, transparent); }
.ts-row.warn .ts-ic { color: var(--amber); border-color: color-mix(in srgb, var(--amber) 40%, transparent); background: color-mix(in srgb, var(--amber) 8%, transparent); }
.ts-row.info .ts-ic { color: var(--cyan); border-color: color-mix(in srgb, var(--cyan) 30%, transparent); background: color-mix(in srgb, var(--cyan) 6%, transparent); }
.ts-k { display: grid; gap: 3px; min-width: 0; }
.ts-k b { font-size: 14px; font-weight: 650; line-height: 1.4; }
.ts-detail { color: var(--muted); font-size: 13px; line-height: 1.45; overflow-wrap: anywhere; }
.ts-out {
  margin: 4px 0 0; padding: 9px 10px; border: 1px solid var(--line-soft); border-radius: 8px;
  background: var(--bg-soft); color: var(--muted); font-family: var(--mono); font-size: 11.5px;
  line-height: 1.5; white-space: pre-wrap; overflow-wrap: anywhere; max-height: 180px; overflow: auto;
}
.ts-foot { display: flex; justify-content: flex-end; gap: 10px; }
@media (max-width: 520px) {
  .ts-row { grid-template-columns: 24px minmax(0, 1fr); }
  .ts-row .btn { grid-column: 2; justify-self: start; }
}
</style>
