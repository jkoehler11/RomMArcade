<script setup lang="ts">
/**
 * Who is playing (#679): the account in use, and a list to change it.  Drawn
 * once a server has a second account, so one player never sees it.
 */
import { ref } from 'vue'
import Dialog from 'primevue/dialog'
import AppIcon from '@/components/ui/AppIcon.vue'
import { useAccounts } from '@/composables/useAccounts'
import { useToasts } from '@/composables/useToasts'

defineProps<{ rail?: boolean }>()
const { accounts, current, switching, use } = useAccounts()
const toasts = useToasts()
const open = ref(false)
const problem = ref('')

function show(): void {
  problem.value = ''
  open.value = true
}

async function choose(id: number, name: string): Promise<void> {
  if (id === current.value?.id) {
    open.value = false
    return
  }
  problem.value = ''
  try {
    await use(id)
    open.value = false
    toasts.toast(`Now playing as ${name}`, 'good')
  } catch (error) {
    problem.value = error instanceof Error ? error.message : String(error)
  }
}
</script>

<template>
  <template v-if="accounts.length > 1">
    <button
      class="account-button"
      type="button"
      aria-haspopup="dialog"
      :aria-label="`Playing as ${current?.name ?? 'nobody'}. Switch account`"
      :title="rail ? `Playing as ${current?.name ?? 'nobody'}` : undefined"
      @click="show"
    >
      <span class="account-face" aria-hidden="true">{{ (current?.name ?? '?').charAt(0).toUpperCase() }}</span>
      <span v-if="!rail" class="account-name">{{ current?.name ?? 'Choose an account' }}</span>
    </button>
    <Dialog
      v-model:visible="open"
      modal
      :draggable="false"
      header="Who's playing?"
      :style="{ width: 'min(420px, calc(100vw - 28px))' }"
    >
      <div class="account-list">
        <button
          v-for="account in accounts"
          :key="account.id"
          class="account-row"
          type="button"
          :aria-pressed="account.id === current?.id"
          :autofocus="account.id === current?.id"
          :disabled="switching"
          @click="choose(account.id, account.name)"
        >
          <span class="account-face" aria-hidden="true">{{ account.name.charAt(0).toUpperCase() }}</span>
          <span class="grow">{{ account.name }}</span>
          <AppIcon v-if="account.id === current?.id" name="check" :size="16" />
        </button>
        <p v-if="problem" class="hint bad" role="alert">{{ problem }}</p>
      </div>
    </Dialog>
  </template>
</template>

<style scoped>
/* A row of the sidebar's lower list, beside Settings. */
.account-button {
  display: flex; align-items: center; gap: .6rem; width: 100%; padding: .4rem .75rem;
  border: 0; border-radius: 8px; background: none; color: var(--muted);
  font: inherit; font-size: .875rem; font-weight: 600; text-align: left; cursor: pointer;
  transition: color .15s, background .15s;
}
.account-button:hover { color: var(--text); background: color-mix(in srgb, var(--text) 5%, transparent); }
.account-button .account-face { margin-left: -3px; margin-right: -3px; }
.account-name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.account-face {
  flex: none; width: 22px; height: 22px; border-radius: 50%; display: inline-flex;
  align-items: center; justify-content: center; background: var(--cyan); color: var(--on-accent);
  font-size: 12px; font-weight: 700;
}
.account-list { display: grid; gap: 6px; }
.account-row {
  display: flex; align-items: center; gap: 12px; padding: 12px; text-align: left; font: inherit;
  font-weight: 600; color: var(--text); cursor: pointer; border-radius: 10px;
  border: 1px solid var(--line-soft); background: color-mix(in srgb, var(--bg) 35%, transparent);
}
.account-row:hover:not(:disabled) { border-color: var(--cyan); }
.account-row[aria-pressed='true'] { color: var(--cyan); }
.account-row .grow { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
</style>
