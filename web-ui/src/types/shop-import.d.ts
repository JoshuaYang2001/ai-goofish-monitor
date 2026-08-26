export type ShopImportStatus = 'pending' | 'running' | 'completed' | 'needs_attention' | 'failed'
export type ShopImportItemStatus = 'imported' | 'skipped' | 'failed'

export interface ShopImportItem {
  id: number
  batch_id: string
  source_item_id: string
  source_url: string
  status: ShopImportItemStatus
  draft_id: number | null
  error: string | null
  created_at: string
}

export interface ShopImportBatch {
  id: string
  source_shop_url: string
  source_seller_id: string | null
  source_shop_name: string | null
  publish_mode: 'manual' | 'automatic'
  publish_account_name: string | null
  publish_batch_id: number | null
  status: ShopImportStatus
  total: number
  imported: number
  skipped: number
  failed: number
  error: string | null
  created_at: string
  updated_at: string
  items: ShopImportItem[]
}
