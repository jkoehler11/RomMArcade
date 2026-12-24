<script setup lang="ts">
import { watch } from 'vue'
import { useConfirm } from 'primevue/useconfirm'
import { useRomActions } from '@/composables/useRomActions'

/**
 * Asks when a launch stopped because the save on the machine is another RomM
 * account's (#679).  It draws nothing: the window's one confirm dialog does.
 */
const actions = useRomActions()
const confirm = useConfirm()

watch(actions.saveOwnerPrompt, (asked) => {
  if (!asked) return
  const { romId, owner, me } = asked
  const account = me ? `${me}'s RomM account` : 'the RomM account you use now'
  confirm.require({
    message: `The save on this machine was last played by ${owner}. If you use it, it's uploaded to ${account} and you play on from there. What ${owner} has on RomM stays as it is.`,
    header: `Use ${owner}'s save?`,
    icon: 'pi pi-user',
    acceptLabel: 'Use This Save',
    rejectLabel: 'Cancel',
    accept: () => {
      actions.saveOwnerPrompt.value = null
      void actions.playRom(romId, { allowOutdated: true, claimSaves: true })
    },
    reject: () => { actions.saveOwnerPrompt.value = null },
    onHide: () => { actions.saveOwnerPrompt.value = null },
  })
})
</script>

<template>
  <span hidden />
</template>
