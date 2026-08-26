import { http } from '@/lib/http'
import type { ShopImportBatch } from '@/types/shop-import'

export function createShopImport(url: string): Promise<ShopImportBatch> {
  return http('/api/shop-imports', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url }),
  })
}

export function getShopImport(batchId: string): Promise<ShopImportBatch> {
  return http(`/api/shop-imports/${batchId}`)
}
