<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as pdfjs from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'

/**
 * The manual viewer. PDF.js paints the current page into a canvas and the
 * controls stay in the toolbar; the file is also downloadable because a
 * two-page spread on a phone is not a reading experience.
 */
pdfjs.GlobalWorkerOptions.workerSrc = workerUrl

const props = defineProps<{ url: string; title?: string }>()

const canvas = ref<HTMLCanvasElement | null>(null)
const stage = ref<HTMLElement | null>(null)
const pageLabel = ref('Page 1')
const zoomLabel = ref('100%')
const loading = ref(true)
const error = ref('')
const pageNo = ref(1)
const zoom = ref(1)
const pages = ref(0)

let doc: pdfjs.PDFDocumentProxy | null = null
let task: pdfjs.PDFDocumentLoadingTask | null = null
let renderTask: pdfjs.RenderTask | null = null
let dead = false
let resizeTimer: ReturnType<typeof setTimeout> | undefined
let observer: ResizeObserver | null = null
// The stage width the current page was fitted to. The observer compares
// against it, because the canvas it sizes is a child of the box it measures.
let fittedWidth = -1
let renderToken = 0

/** The stage's content width: what a page has to fit inside. */
function contentWidth(): number {
  const element = stage.value
  if (!element) return 0
  const style = getComputedStyle(element)
  const padding = (parseFloat(style.paddingLeft) || 0) + (parseFloat(style.paddingRight) || 0)
  return Math.max(0, element.clientWidth - padding)
}

async function render(): Promise<void> {
  if (!doc || dead || !canvas.value) return
  const width = contentWidth()
  // A hidden tab answers 0 here; the pane re-renders when it is shown again.
  if (width < 40) return
  const token = ++renderToken
  try {
    renderTask?.cancel()
  } catch {
    /* a cancelled page is expected */
  }
  try {
    const page = await doc.getPage(pageNo.value)
    if (dead || token !== renderToken || !canvas.value) return
    const dpr = Math.min(2, window.devicePixelRatio || 1)
    const base = page.getViewport({ scale: 1 })
    // Fit the column, then apply the zoom: the page's display width is the
    // only thing that decides its height, so nothing else can resize it.
    const cssWidth = Math.max(1, Math.round(width * zoom.value))
    const viewport = page.getViewport({ scale: (cssWidth / base.width) * dpr })
    const target = canvas.value
    fittedWidth = width
    target.width = Math.max(1, Math.floor(viewport.width))
    target.height = Math.max(1, Math.floor(viewport.height))
    target.style.width = `${cssWidth}px`
    target.style.height = `${Math.round(viewport.height / dpr)}px`
    const context = target.getContext('2d')
    if (!context) return
    context.clearRect(0, 0, target.width, target.height)
    // pdf.js paints display-intent pages on requestAnimationFrame, which a
    // hidden document never fires. Print intent renders through microtasks.
    const intent = document.hidden ? ('print' as const) : ('display' as const)
    renderTask = page.render({ canvasContext: context, canvas: target, viewport, intent })
    await renderTask.promise
    pageLabel.value = `Page ${pageNo.value} of ${doc.numPages}`
  } catch (err) {
    if (dead || (err instanceof Error && err.name === 'RenderingCancelledException')) return
    error.value = `Page ${pageNo.value} could not be drawn.`
  }
}

function scheduleRender(delay = 120): void {
  clearTimeout(resizeTimer)
  resizeTimer = setTimeout(() => void render(), delay)
}

function go(delta: number): void {
  if (!doc) return
  const next = Math.max(1, Math.min(doc.numPages, pageNo.value + delta))
  if (next === pageNo.value) return
  pageNo.value = next
  void render()
}

function setZoom(next: number): void {
  zoom.value = Math.max(0.5, Math.min(3, next))
  zoomLabel.value = `${Math.round(zoom.value * 100)}%`
  void render()
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  if (!props.url) {
    loading.value = false
    return
  }
  try {
    task = pdfjs.getDocument({
      url: props.url,
      disableRange: true,
      disableStream: true,
    })
    doc = await task.promise
    if (dead) {
      void task.destroy()
      return
    }
    pages.value = doc.numPages
    pageLabel.value = `Page 1 of ${doc.numPages}`
    loading.value = false
    await render()
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
    loading.value = false
  }
}

watch(() => props.url, () => {
  try {
    renderTask?.cancel()
  } catch {
    /* nothing to cancel */
  }
  void task?.destroy()
  doc = null
  task = null
  fittedWidth = -1
  pageNo.value = 1
  zoom.value = 1
  zoomLabel.value = '100%'
  void load()
})

onMounted(() => {
  void load()
  if (typeof ResizeObserver === 'function' && stage.value) {
    observer = new ResizeObserver((entries) => {
      const entry = entries[entries.length - 1]
      if (!entry) return
      const width = entry.contentBoxSize?.[0]?.inlineSize ?? entry.contentRect.width
      // Only a width change needs a repaint. The packed height of the canvas
      // feeds back through this same observer, and re-rendering on it is what
      // made a tall page creep by a scrollbar's width every frame.
      if (Math.abs(width - fittedWidth) < 1.5) return
      scheduleRender()
    })
    observer.observe(stage.value)
  }
})

onBeforeUnmount(() => {
  dead = true
  clearTimeout(resizeTimer)
  observer?.disconnect()
  try {
    renderTask?.cancel()
  } catch {
    /* nothing to cancel */
  }
  void task?.destroy()
})
</script>

<template>
  <div class="pdf-viewer">
    <div class="pdf-bar">
      <div class="pdf-nav">
        <button class="btn small ghost" type="button" :disabled="pageNo <= 1" @click="go(-1)">Prev</button>
        <span class="pdf-count">{{ pageLabel }}</span>
        <button class="btn small ghost" type="button" :disabled="pageNo >= pages" @click="go(1)">Next</button>
      </div>
      <div class="pdf-zoom-row">
        <button class="icon-btn" type="button" title="Zoom out" aria-label="Zoom out" @click="setZoom(zoom - 0.15)">−</button>
        <span class="pdf-zoom">{{ zoomLabel }}</span>
        <button class="icon-btn" type="button" title="Zoom in" aria-label="Zoom in" @click="setZoom(zoom + 0.15)">+</button>
        <button class="btn small ghost" type="button" title="Fit the page to the panel" @click="setZoom(1)">Fit</button>
      </div>
      <a class="btn small ghost" :href="url" :download="title || 'document'" title="Download this file">Download</a>
    </div>
    <div ref="stage" class="pdf-stage">
      <div v-if="loading" class="doc-status"><span class="spinner" /> Loading the document…</div>
      <div v-else-if="error" class="doc-fail">
        <p>This PDF could not be shown here ({{ error }}).</p>
        <a class="btn small" :href="url" target="_blank" rel="noopener">Open the file</a>
      </div>
      <canvas v-show="!error" ref="canvas" class="pdf-canvas" />
    </div>
  </div>
</template>
