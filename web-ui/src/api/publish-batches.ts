import { http } from '@/lib/http'
import type { PublishBatch } from '@/types/publish-batch'

export function createPublishBatch(
  accountName: string,
  draftIds: number[],
  mode: 'manual' | 'automatic' = 'manual',
): Promise<PublishBatch> {
  return http('/api/publish-batches', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ account_name: accountName, draft_ids: draftIds, mode }),
  })
}

export function getPublishBatch(batchId: number): Promise<PublishBatch> {
  return http(`/api/publish-batches/${batchId}`)
}

export function prepareNextPublishJob(batchId: number): Promise<PublishBatch> {
  return http(`/api/publish-batches/${batchId}/prepare-next`, { method: 'POST' })
}

export function confirmPublishJob(batchId: number, jobId: number): Promise<PublishBatch> {
  return http(`/api/publish-batches/${batchId}/jobs/${jobId}/confirm`, { method: 'POST' })
}

export function skipPublishJob(batchId: number, jobId: number): Promise<PublishBatch> {
  return http(`/api/publish-batches/${batchId}/jobs/${jobId}/skip`, { method: 'POST' })
}

export function cancelPublishBatch(batchId: number): Promise<PublishBatch> {
  return http(`/api/publish-batches/${batchId}/cancel`, { method: 'POST' })
}
