export type PublishBatchStatus = 'active' | 'completed' | 'cancelled'
export type PublishMode = 'manual' | 'automatic'
export type PublishAutomationStatus = 'idle' | 'running' | 'completed' | 'needs_attention'
export type PublishJobStatus = 'queued' | 'preparing' | 'awaiting_confirmation' | 'published' | 'skipped' | 'failed'

export interface PublishJob {
  id: number
  batch_id: number
  draft_id: number
  position: number
  status: PublishJobStatus
  error: string | null
  published_url: string | null
  published_item_id: string | null
  draft_title: string
  draft_price: string | null
  draft_image: string | null
  created_at: string
  updated_at: string
}

export interface PublishBatch {
  id: number
  account_name: string
  mode: PublishMode
  automation_status: PublishAutomationStatus
  automation_error: string | null
  status: PublishBatchStatus
  created_at: string
  updated_at: string
  jobs: PublishJob[]
}
