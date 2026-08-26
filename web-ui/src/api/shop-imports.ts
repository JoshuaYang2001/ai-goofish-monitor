import { http } from '@/lib/http'
import type { ShopImportBatch } from '@/types/shop-import'

export function createShopImport(
  url: string,
  publishMode: 'manual' | 'automatic' = 'manual',
  publishAccountName?: string,
): Promise<ShopImportBatch> {
  return http('/api/shop-imports', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      url,
      publish_mode: publishMode,
      publish_account_name: publishAccountName || null,
    }),
  })
}

export function getShopImport(batchId: string): Promise<ShopImportBatch> {
  return http(`/api/shop-imports/${batchId}`)
}
