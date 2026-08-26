export type ListingDraftStatus = 'draft' | 'ready' | 'publishing' | 'published' | 'failed'

export interface ListingDraft {
  id: number
  source_platform: string
  source_url: string
  source_item_id: string
  source_seller_id: string | null
  source_seller_name: string | null
  source_shop_url: string | null
  source_shop_name: string | null
  import_source_type: string
  import_batch_id: string | null
  source_snapshot: Record<string, unknown>
  title: string
  description: string
  price: string | null
  images: string[]
  status: ListingDraftStatus
  last_error: string | null
  created_at: string
  updated_at: string
}

export interface ListingDraftUpdate {
  title?: string
  description?: string
  price?: string | null
  images?: string[]
  status?: ListingDraftStatus
}
