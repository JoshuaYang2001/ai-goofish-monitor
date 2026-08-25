import { http } from '@/lib/http'
import type { ListingDraft, ListingDraftUpdate } from '@/types/listing-draft'

export function importListing(url: string): Promise<ListingDraft> {
  return http('/api/listing-drafts/import', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url }),
  })
}

export function getListingDrafts(): Promise<ListingDraft[]> {
  return http('/api/listing-drafts')
}

export function updateListingDraft(
  draftId: number,
  update: ListingDraftUpdate,
): Promise<ListingDraft> {
  return http(`/api/listing-drafts/${draftId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(update),
  })
}
