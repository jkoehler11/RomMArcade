<script setup lang="ts">
/**
 * Saved servers whose address can't be used, on the address step of the setup
 * (#268): each with its address, the reason and a way to remove it, so nobody
 * has to edit `config.json` for it (#206).
 */
import { ref } from 'vue'
import { useConfirm } from 'primevue/useconfirm'
import { api } from '@/api/client'
import type { ServerProfile } from '@/api/types'
import { useToasts } from '@/composables/useToasts'
import AppIcon from '@/components/ui/AppIcon.vue'

defineProps<{ servers: ServerProfile[] }>()
const emit = defineEmits<{ removed: [server: ServerProfile] }>()

const confirm = useConfirm()
const toasts = useToasts()
const busy = ref('')

function remove(server: ServerProfile): void {
  confirm.require({
    message: `Remove ${server.url || 'this server'}? Its saved sign-in goes too. Installed games stay on this machine.`,
    header: 'Remove server',
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: 'Remove',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: async () => {
      busy.value = server.id
      try {
        await api.removeServer(server.id)
        emit('removed', server)
      } catch (error) {
        toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
      } finally {
        busy.value = ''
      }
    },
  })
}
</script>

<template>
  <section class="bad-servers" aria-label="Saved servers that need fixing" data-test="bad-servers">
    <div v-for="server in servers" :key="server.id" class="bad-server">
      <div class="info">
        <div class="url">{{ server.url || 'No address' }}</div>
        <div class="hint bad">{{ server.problem }}</div>
      </div>
      <button class="btn small" type="button" :disabled="busy !== ''" :aria-label="`Remove ${server.url || 'the server with no address'}`" @click="remove(server)">
        <span v-if="busy === server.id" class="spinner" /><AppIcon v-else name="trash" /> Remove
      </button>
    </div>
  </section>
</template>

<style scoped>
.bad-servers { display: grid; gap: 8px; margin: 14px 0 16px; }
.bad-server { display: flex; align-items: center; gap: 12px; padding: 10px 12px; border: 1px solid color-mix(in srgb, var(--red) 35%, transparent); border-radius: 10px; background: color-mix(in srgb, var(--red) 6%, transparent); }
.info { flex: 1; min-width: 0; }
.url { font-family: var(--mono); font-size: 13px; overflow-wrap: anywhere; }
</style>
