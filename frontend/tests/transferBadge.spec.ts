/**
 * The Downloads sidebar badge: active downloads plus active uploads, drawn as
 * a count pill beside the label and hidden when nothing is moving.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { createQueryClient } from '@/api/queryClient'

const state = vi.hoisted(() => ({
  downloads: { value: [] as Record<string, unknown>[] },
  uploads: { value: [] as Record<string, unknown>[] },
}))
vi.mock('@/composables/useDownloads', () => ({
  useDownloadsStore: () => ({ jobs: state.downloads }),
}))
vi.mock('@/composables/useUploads', () => ({
  useUploadsStore: () => ({ items: state.uploads }),
}))

import AppShell from '@/components/layout/AppShell.vue'
import { useTransferSummary } from '@/composables/useTransfers'
import { useStatusStore } from '@/composables/useStatus'

describe('useTransferSummary', () => {
  beforeEach(() => {
    state.downloads = ref([])
    state.uploads = ref([])
  })

  it('counts only in-flight downloads and uploads and describes the split', () => {
    state.downloads.value = [
      { id: 'd1', status: 'downloading' },
      { id: 'd2', status: 'queued' },
      { id: 'd3', status: 'done' },
      { id: 'd4', status: 'error' },
      { id: 'd5', status: 'canceled' },
    ]
    state.uploads.value = [
      { id: 'u1', state: 'uploading' },
      { id: 'u2', state: 'scanning' },
      { id: 'u3', state: 'done' },
      { id: 'u4', state: 'canceled' },
      { id: 'u5', state: 'interrupted' },
    ]
    const summary = useTransferSummary()
    expect(summary.downloading.value).toBe(2)
    expect(summary.uploading.value).toBe(2)
    expect(summary.count.value).toBe(4)
    expect(summary.title.value).toBe('2 downloads · 2 uploads')
  })

  it('uses singular wording, includes a single side and is empty at rest', () => {
    state.downloads = ref([{ id: 'd1', status: 'downloading' }])
    expect(useTransferSummary().title.value).toBe('1 download')

    state.downloads = ref([])
    state.uploads = ref([{ id: 'u1', state: 'uploading' }])
    expect(useTransferSummary().count.value).toBe(1)
    expect(useTransferSummary().title.value).toBe('1 upload')

    state.uploads = ref([])
    expect(useTransferSummary().count.value).toBe(0)
    expect(useTransferSummary().title.value).toBe('')
  })
})

describe('AppShell transfer badge', () => {
  function mountShell(items: Array<{ key: string; label: string; to: string; badge?: number; badgeTitle?: string }>) {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', name: 'home', component: { template: '<div />' } },
        { path: '/downloads', name: 'downloads', component: { template: '<div />' } },
        { path: '/settings/:tab?', name: 'settings', component: { template: '<div />' } },
      ],
    })
    return mount(AppShell, {
      props: { items, active: 'downloads' },
      global: { plugins: [router, [VueQueryPlugin, { queryClient: createQueryClient() }] as unknown as never] },
    })
  }

  beforeEach(() => {
    useStatusStore().status.value = { server: { configured: true, reachable: true } } as never
  })

  it('draws the count pill on Downloads with a title describing the transfers', () => {
    const wrapper = mountShell([
      { key: 'home', label: 'Home', to: '/' },
      {
        key: 'downloads', label: 'Downloads', to: '/downloads',
        badge: 12, badgeTitle: '10 downloads · 2 uploads',
      },
    ])
    const link = wrapper.get('.side-nav a[href="/downloads"]')
    expect(link.get('.nav-label').text()).toBe('Downloads')
    expect(link.get('.nav-count').text()).toBe('12')
    expect(link.get('.nav-count').attributes('title')).toBe('10 downloads · 2 uploads')
  })

  it('leaves the pill off when the count is zero and caps very large counts', () => {
    const quiet = mountShell([{ key: 'downloads', label: 'Downloads', to: '/downloads' }])
    expect(quiet.find('.nav-count').exists()).toBe(false)

    const busy = mountShell([{
      key: 'downloads', label: 'Downloads', to: '/downloads', badge: 120, badgeTitle: '120 downloads',
    }])
    expect(busy.get('.nav-count').text()).toBe('99+')
  })
})
