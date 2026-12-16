import { computed } from 'vue'
import { useDownloadsStore } from '@/composables/useDownloads'
import { useUploadsStore } from '@/composables/useUploads'

/** States that still mean "this transfer is running or waiting to run". */
const ACTIVE_DOWNLOADS = ['queued', 'downloading', 'verifying', 'extracting']
const ACTIVE_UPLOADS = ['queued', 'uploading', 'processing', 'scanning']

/**
 * The Activities sidebar badge: how many downloads and uploads are in flight
 * right now.  Finished, failed, cancelled and interrupted rows do not count;
 * the number disappears when nothing is moving.
 */
export function useTransferSummary() {
  const downloads = useDownloadsStore()
  const uploads = useUploadsStore()
  const downloading = computed(() => (downloads.jobs.value || [])
    .filter((job) => ACTIVE_DOWNLOADS.includes(String(job.status))).length)
  const uploading = computed(() => (uploads.items.value || [])
    .filter((item) => ACTIVE_UPLOADS.includes(String(item.state))).length)
  const count = computed(() => downloading.value + uploading.value)
  const title = computed(() => {
    const parts: string[] = []
    if (downloading.value) {
      parts.push(`${downloading.value} download${downloading.value === 1 ? '' : 's'}`)
    }
    if (uploading.value) {
      parts.push(`${uploading.value} upload${uploading.value === 1 ? '' : 's'}`)
    }
    return parts.join(' · ')
  })
  return { downloading, uploading, count, title }
}
