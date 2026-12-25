<script setup lang="ts">
import { computed } from 'vue'
// The name `<KeepAlive :include>` matches: settings is cached so a draft
// survives the trip to unlock and back.
defineOptions({ name: 'SettingsView' })
import { useRoute } from 'vue-router'
import AppIcon from '@/components/ui/AppIcon.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import AboutSettings from '@/components/settings/AboutSettings.vue'
import AppearanceSettings from '@/components/settings/AppearanceSettings.vue'
import ControllerSettings from '@/components/settings/ControllerSettings.vue'
import EmulatorSettings from '@/components/settings/EmulatorSettings.vue'
import HighscoreSettings from '@/components/settings/HighscoreSettings.vue'
import KioskSettings from '@/components/settings/KioskSettings.vue'
import PhoneSettings from '@/components/settings/PhoneSettings.vue'
import PlatformSettings from '@/components/settings/PlatformSettings.vue'
import ServerSettings from '@/components/settings/ServerSettings.vue'
import type { IconName } from '@/components/ui/icons'
import { vScrollFade } from '@/lib/scrollFade'
import { isPhone } from '@/lib/tauri'

const route = useRoute()

const TABS: Array<{ key: string; label: string; icon: IconName }> = [
  { key: 'server', label: 'Server', icon: 'server' },
  { key: 'appearance', label: 'Appearance', icon: 'image' },
  { key: 'emulators', label: 'Emulators', icon: 'chip' },
  { key: 'controllers', label: 'Controllers', icon: 'controller' },
  { key: 'highscores', label: 'Highscores', icon: 'trophy' },
  { key: 'kiosk', label: 'Kiosk', icon: 'bigpicture' },
  { key: 'platforms', label: 'Platforms', icon: 'cart' },
  // A phone manages the others; nothing manages the phone.
  ...(isPhone() ? [] : [{ key: 'phone', label: 'Phone', icon: 'people' as IconName }]),
  { key: 'about', label: 'About', icon: 'info' },
]

const tab = computed(() => {
  const wanted = String(route.params.tab || 'server')
  return TABS.some((entry) => entry.key === wanted) ? wanted : 'server'
})
</script>

<template>
  <PageHeader
    eyebrow="Setup"
    title="Settings"
    sub="Server, appearance, emulator display, Kiosk mode and how RomMArcade behaves on this machine."
  >
    <template #actions>
      <RouterLink class="btn" to="/setup" title="Reopen the first-run wizard for the server, sign-in and game folders">
        <AppIcon name="refresh" /> Run setup again
      </RouterLink>
    </template>
  </PageHeader>

  <div class="settings-layout">
    <nav v-scroll-fade class="tabs" aria-label="Settings">
      <RouterLink
        v-for="entry in TABS"
        :key="entry.key"
        class="tab"
        :class="{ active: tab === entry.key }"
        :to="`/settings/${entry.key}`"
        :aria-current="tab === entry.key ? 'page' : undefined"
      >
        <AppIcon :name="entry.icon" :size="15" />
        {{ entry.label }}
      </RouterLink>
    </nav>
    <div class="settings-body">
      <ServerSettings v-if="tab === 'server'" />
      <AppearanceSettings v-else-if="tab === 'appearance'" />
      <EmulatorSettings v-else-if="tab === 'emulators'" />
      <ControllerSettings v-else-if="tab === 'controllers'" />
      <HighscoreSettings v-else-if="tab === 'highscores'" />
      <KioskSettings v-else-if="tab === 'kiosk'" />
      <PlatformSettings v-else-if="tab === 'platforms'" />
      <PhoneSettings v-else-if="tab === 'phone'" />
      <AboutSettings v-else />
    </div>
  </div>
</template>
