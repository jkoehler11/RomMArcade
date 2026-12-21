import { ref } from 'vue'

/**
 * True while a phone's home page shows banner art right under the top bar.
 * The shell then lays its bar over the art, as RecompLauncher does, instead
 * of above it.  Home sets it; nothing else does.
 */
export const artUnderBar = ref(false)
