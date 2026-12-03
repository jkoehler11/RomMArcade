<script setup lang="ts">
import type { Platform } from '@/api/types'
import { plural } from '@/lib/format'
import { platformRoute } from '@/lib/rom'
import AppIcon from './AppIcon.vue'
import PlatformArt from './PlatformArt.vue'

withDefaults(defineProps<{ platform: Platform; active?: boolean }>(), { active: false })

function titleFor(platform: Platform): string {
  const local = platform.local || {}
  const name = platform.display_name || platform.name
  const enabled = local.enabled !== false
  const mapped = Boolean(enabled && local.exists)
  const pending = Boolean(enabled && !local.exists && local.path)
  if (mapped) {
    return local.launcher
      ? `${name}: ${local.launcher_name || local.launcher}${local.core ? ` / ${local.core}` : ''}`
      : `${name}: game folder ready, no launcher on this machine`
  }
  return pending
    ? `${name}: folder will be created on first install`
    : `${name}: no game folder mapped`
}
</script>

<template>
  <RouterLink
    class="plat-card"
    :class="{ active }"
    :to="platformRoute(platform)"
    :title="titleFor(platform)"
  >
    <PlatformArt :platform="platform" />
    <div class="plat-info">
      <div>
        <div class="plat-name">{{ platform.display_name || platform.name || platform.fs_slug }}</div>
        <div class="plat-sub">
          <span>{{ plural(Number(platform.game_count ?? platform.rom_count) || 0, 'game') }}</span>
          <span v-if="platform.local?.installed_count" class="local">
            {{ platform.local.installed_count }} local
          </span>
          <span
            v-if="(platform.local?.enabled !== false)"
            class="plat-state"
            :class="platform.local?.exists ? 'ok' : 'warn'"
            :title="platform.local?.exists
              ? (platform.local?.launcher ? 'Folder and launcher mapped' : 'Game folder ready')
              : (platform.local?.path ? 'Folder will be created on first install' : 'No game folder mapped')"
          />
        </div>
      </div>
      <span class="plat-go" aria-hidden="true"><AppIcon name="arrow" /></span>
    </div>
  </RouterLink>
</template>
