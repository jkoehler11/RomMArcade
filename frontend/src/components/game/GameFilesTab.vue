<script setup lang="ts">
import type { RomDetail } from '@/api/types'
import { fmtBytes } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'

defineProps<{ rom: RomDetail }>()
</script>

<template>
  <div class="file-list">
    <p v-if="!(rom.files || []).length" class="note">RomM did not list individual files for this game.</p>
    <div v-for="file in rom.files || []" :key="`${file.id}-${file.file_name}`" class="file-row">
      <AppIcon name="folder" :size="15" />
      <span class="n" :title="file.file_name">{{ file.file_name || 'file' }}</span>
      <span class="chip">{{ file.category || 'game' }}</span>
      <span>{{ fmtBytes(Number(file.size) || 0) }}</span>
      <span v-if="file.missing_from_fs" class="chip warn">missing on disk</span>
      <span v-if="file.archive_members?.length" class="note">{{ file.archive_members.length }} member{{ file.archive_members.length === 1 ? '' : 's' }}</span>
    </div>
  </div>
</template>
