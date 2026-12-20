import type { Directive } from 'vue'

type ArtImage = HTMLImageElement & { artSrc?: string; artDone?: () => void }

function mark(image: ArtImage): void {
  const source = image.getAttribute('src') ?? ''
  if (image.artSrc === source) return
  image.artSrc = source
  image.classList.toggle('art-loading', Boolean(source) && !image.complete)
}

/** `v-art-loading`: the shimmer of a skeleton on a picture until it arrives. */
export const vArtLoading: Directive<ArtImage> = {
  mounted(image) {
    image.artDone = () => image.classList.remove('art-loading')
    image.addEventListener('load', image.artDone)
    image.addEventListener('error', image.artDone)
    mark(image)
  },
  updated: mark,
  unmounted(image) {
    if (!image.artDone) return
    image.removeEventListener('load', image.artDone)
    image.removeEventListener('error', image.artDone)
  },
}
