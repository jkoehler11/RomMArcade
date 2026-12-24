<script setup lang="ts">
/**
 * #311: the app changes under people, and notes only reach the people who read
 * them.  On the first launch after an update one modal says what changed.
 * Closing it any way is "read": the shell remembers the version.
 *
 * Precedence (`fatal` > update announcement > this) lives at the mount site,
 * because only the shell knows whether the app is apologising.
 */
import { computed, watch } from 'vue'
import Dialog from 'primevue/dialog'
import { useStatusStore } from '@/composables/useStatus'
import { changesSince } from '@/lib/changes'

const props = defineProps<{
  /** The shell has a page to show it over. */
  ready: boolean
}>()
const emit = defineEmits<{
  /** Whether it is on screen, so another announcement can wait. */
  showing: [value: boolean]
  /** It has left the screen and let go of the focus. */
  closed: []
}>()
const status = useStatusStore()
const dismissed = defineModel<boolean>('dismissed', { default: false })

const version = computed(() => status.status.value?.version ?? '')
const lock = computed(() => status.status.value?.lock ?? status.status.value?.kiosk)

/**
 * The bullets come from `lib/changes`, which selects every release newer than
 * the version this home was last on, so a home that skipped releases sees all
 * their lines at once (#325).  An empty list means "nothing you can see", and
 * opens nothing.
 */
const bullets = computed(() =>
  changesSince({
    previous: status.status.value?.previous_version ?? '',
    current: version.value,
    bigPicture: Boolean(lock.value?.enabled),
  }),
)

const visible = computed({
  get: () => props.ready && bullets.value.length > 0 && !dismissed.value,
  set: (value: boolean) => {
    if (!value) dismissed.value = true
  },
})
watch(visible, (value) => emit('showing', value), { immediate: true, flush: 'sync' })
</script>

<template>
  <Dialog
    v-model:visible="visible"
    modal
    :draggable="false"
    :header="`What's new in ${version}`"
    :style="{ width: 'min(620px, calc(100vw - 28px))' }"
    class="whats-new"
    @after-hide="emit('closed')"
  >
    <ul class="wn-list">
      <li v-for="line in bullets" :key="line.text">{{ line.text }}</li>
    </ul>
    <template #footer>
      <div class="wn-foot">
        <!-- A plain link: offline it opens nothing, and the button beside it
             still closes this. -->
        <a class="wn-link" :href="`https://github.com/jkoehler11/RomMArcade/releases/tag/v${version}`" target="_blank" rel="noreferrer">
          Read the notes
        </a>
        <button class="btn primary" type="button" autofocus @click="visible = false">Got it</button>
      </div>
    </template>
  </Dialog>
</template>

<style scoped>
/* A home that skipped many releases has a long list; the button stays put. */
.wn-list { margin: 0; padding-left: 18px; list-style: disc; display: grid; gap: 8px; max-height: 52vh; overflow: auto; }
.wn-list li { line-height: 1.5; }
.wn-foot { display: flex; align-items: center; justify-content: space-between; gap: 14px; width: 100%; }
.wn-link { font-size: 13px; color: var(--cyan); }
</style>
