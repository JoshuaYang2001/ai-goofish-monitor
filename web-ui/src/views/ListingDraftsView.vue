<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { Box, CheckCircle2, ExternalLink, ImagePlus, LoaderCircle, Pencil, Plus, RotateCw, Send, Store } from 'lucide-vue-next'
import { getListingDrafts, importListing, updateListingDraft } from '@/api/listing-drafts'
import { listAccounts, type AccountItem } from '@/api/accounts'
import { cancelPublishBatch, confirmPublishJob, createPublishBatch, getPublishBatch, prepareNextPublishJob, skipPublishJob } from '@/api/publish-batches'
import type { ListingDraft, ListingDraftStatus, ListingDraftUpdate } from '@/types/listing-draft'
import type { PublishBatch, PublishJob, PublishJobStatus, PublishMode } from '@/types/publish-batch'
import { createShopImport, getShopImport } from '@/api/shop-imports'
import type { ShopImportBatch } from '@/types/shop-import'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { Checkbox } from '@/components/ui/checkbox'
import { useToast } from '@/components/ui/toast/use-toast'

const { toast } = useToast()
const drafts = ref<ListingDraft[]>([])
const loading = ref(false)
const importing = ref(false)
const saving = ref(false)
const importUrl = ref('')
const shopUrl = ref('')
const shopImport = ref<ShopImportBatch | null>(null)
const shopImporting = ref(false)
let shopPollTimer: number | null = null
const LATEST_SHOP_IMPORT_STORAGE_KEY = 'latestShopImportId'
const activeStatus = ref<ListingDraftStatus | 'all'>('all')
const dialogOpen = ref(false)
const selectedId = ref<number | null>(null)
const form = ref({ title: '', description: '', price: '', images: [] as string[] })
const accounts = ref<AccountItem[]>([])
const selectedDraftIds = ref<number[]>([])
const publishDialogOpen = ref(false)
const publishWorking = ref(false)
const selectedAccountName = ref('')
const selectedPublishMode = ref<PublishMode>('automatic')
const activeBatch = ref<PublishBatch | null>(null)
const ACTIVE_BATCH_STORAGE_KEY = 'activePublishBatchId'
let autoPublishPollTimer: number | null = null

const statuses: Array<{ value: ListingDraftStatus | 'all'; label: string }> = [
  { value: 'all', label: '全部' },
  { value: 'draft', label: '草稿' },
  { value: 'ready', label: '准备发布' },
  { value: 'publishing', label: '发布中' },
  { value: 'published', label: '已发布' },
  { value: 'failed', label: '失败' },
]

const statusLabels: Record<ListingDraftStatus, string> = {
  draft: '草稿', ready: '准备发布', publishing: '发布中', published: '已发布', failed: '失败',
}

const filteredDrafts = computed(() => activeStatus.value === 'all'
  ? drafts.value
  : drafts.value.filter((draft) => draft.status === activeStatus.value))

const selectableDrafts = computed(() => filteredDrafts.value.filter((draft) => isDraftSelectable(draft)))

const awaitingJob = computed(() => activeBatch.value?.jobs.find((job) => job.status === 'awaiting_confirmation') ?? null)
const hasQueuedJobs = computed(() => activeBatch.value?.jobs.some((job) => ['queued', 'preparing'].includes(job.status)) ?? false)
const completedJobCount = computed(() => activeBatch.value?.jobs.filter((job) => ['published', 'skipped', 'failed'].includes(job.status)).length ?? 0)

const publishJobLabels: Record<PublishJobStatus, string> = {
  queued: '等待预填', preparing: '正在预填', awaiting_confirmation: '等待人工发布',
  published: '已发布', skipped: '已跳过', failed: '失败',
}

const shopItemStatusLabels = { imported: '已新增', skipped: '已存在', failed: '失败' } as const

function countStatus(status: ListingDraftStatus | 'all') {
  return status === 'all' ? drafts.value.length : drafts.value.filter((item) => item.status === status).length
}

function isDraftSelectable(draft: ListingDraft) {
  if (activeBatch.value) return false
  return selectedPublishMode.value === 'automatic'
    ? ['draft', 'ready'].includes(draft.status)
    : draft.status === 'ready'
}

function selectAllVisibleDrafts() {
  selectedDraftIds.value = selectableDrafts.value.map((draft) => draft.id)
}

function clearDraftSelection() {
  selectedDraftIds.value = []
}

async function loadDrafts() {
  loading.value = true
  try {
    drafts.value = await getListingDrafts()
  } catch (error) {
    toast({ title: '加载失败', description: error instanceof Error ? error.message : '无法加载商品草稿', variant: 'destructive' })
  } finally {
    loading.value = false
  }
}

async function loadAccounts() {
  try {
    accounts.value = await listAccounts()
    if (!selectedAccountName.value && accounts.value[0]) selectedAccountName.value = accounts.value[0].name
  } catch (error) {
    toast({ title: '账号加载失败', description: error instanceof Error ? error.message : '无法加载闲鱼账号', variant: 'destructive' })
  }
}

async function restoreActiveBatch() {
  const stored = window.localStorage.getItem(ACTIVE_BATCH_STORAGE_KEY)
  if (!stored || !/^\d+$/.test(stored)) return
  try {
    const batch = await getPublishBatch(Number(stored))
    activeBatch.value = batch
    if (batch.mode === 'automatic' && batch.status === 'active') scheduleAutoPublishPoll(batch.id)
    else if (batch.status !== 'active') window.localStorage.removeItem(ACTIVE_BATCH_STORAGE_KEY)
  } catch {
    window.localStorage.removeItem(ACTIVE_BATCH_STORAGE_KEY)
  }
}

function stopAutoPublishPolling() {
  if (autoPublishPollTimer !== null) window.clearTimeout(autoPublishPollTimer)
  autoPublishPollTimer = null
}

function scheduleAutoPublishPoll(batchId: number) {
  stopAutoPublishPolling()
  autoPublishPollTimer = window.setTimeout(() => pollAutomaticBatch(batchId), 1000)
}

async function pollAutomaticBatch(batchId: number) {
  try {
    activeBatch.value = await getPublishBatch(batchId)
    if (activeBatch.value.status === 'active' && ['idle', 'running'].includes(activeBatch.value.automation_status)) {
      scheduleAutoPublishPoll(batchId)
      return
    }
    stopAutoPublishPolling()
    window.localStorage.removeItem(ACTIVE_BATCH_STORAGE_KEY)
    await loadDrafts()
    if (activeBatch.value.automation_status === 'completed') {
      toast({ title: '自动发布完成', description: `已发布 ${completedJobCount.value} 件商品` })
    } else {
      toast({ title: '自动发布已停止', description: activeBatch.value.automation_error || '请检查任务结果后重试', variant: 'destructive' })
    }
  } catch (error) {
    stopAutoPublishPolling()
    toast({ title: '发布进度读取失败', description: error instanceof Error ? error.message : '请稍后刷新', variant: 'destructive' })
  }
}

async function handleImport() {
  if (!importUrl.value.trim()) return
  importing.value = true
  try {
    const draft = await importListing(importUrl.value.trim())
    drafts.value.unshift(draft)
    importUrl.value = ''
    toast({ title: '导入成功', description: '商品已保存为待发布草稿' })
    openEditor(draft)
  } catch (error) {
    toast({ title: '导入失败', description: error instanceof Error ? error.message : '请检查链接和登录状态', variant: 'destructive' })
  } finally {
    importing.value = false
  }
}

function stopShopPolling() {
  if (shopPollTimer !== null) window.clearTimeout(shopPollTimer)
  shopPollTimer = null
}

async function pollShopImport(batchId: string) {
  stopShopPolling()
  try {
    shopImport.value = await getShopImport(batchId)
    if (['pending', 'running'].includes(shopImport.value.status)) {
      shopPollTimer = window.setTimeout(() => pollShopImport(batchId), 1000)
      return
    }
    shopImporting.value = false
    await loadDrafts()
    if (shopImport.value.publish_batch_id) {
      activeBatch.value = await getPublishBatch(shopImport.value.publish_batch_id)
      window.localStorage.setItem(ACTIVE_BATCH_STORAGE_KEY, String(activeBatch.value.id))
      publishDialogOpen.value = true
      if (activeBatch.value.status === 'active') scheduleAutoPublishPoll(activeBatch.value.id)
    }
    if (shopImport.value.status === 'completed') {
      toast({ title: '店铺导入完成', description: `新增 ${shopImport.value.imported}，已存在 ${shopImport.value.skipped}，失败 ${shopImport.value.failed}` })
    } else {
      toast({ title: '店铺导入已停止', description: shopImport.value.error || '请处理登录或验证后重新同步', variant: 'destructive' })
    }
  } catch (error) {
    shopImporting.value = false
    toast({ title: '进度读取失败', description: error instanceof Error ? error.message : '请稍后重试', variant: 'destructive' })
  }
}

async function handleShopImport() {
  if (!shopUrl.value.trim()) return
  shopImporting.value = true
  try {
    if (selectedPublishMode.value === 'automatic' && !selectedAccountName.value) {
      toast({ title: '请选择发布账号', description: '自动模式需要目标闲鱼账号', variant: 'destructive' })
      shopImporting.value = false
      return
    }
    shopImport.value = await createShopImport(
      shopUrl.value.trim(),
      selectedPublishMode.value,
      selectedPublishMode.value === 'automatic' ? selectedAccountName.value : undefined,
    )
    window.localStorage.setItem(LATEST_SHOP_IMPORT_STORAGE_KEY, shopImport.value.id)
    shopUrl.value = ''
    await pollShopImport(shopImport.value.id)
  } catch (error) {
    shopImporting.value = false
    toast({ title: '店铺导入失败', description: error instanceof Error ? error.message : '请检查店铺链接', variant: 'destructive' })
  }
}

async function restoreShopImport() {
  const batchId = window.localStorage.getItem(LATEST_SHOP_IMPORT_STORAGE_KEY)
  if (!batchId) return
  shopImporting.value = true
  await pollShopImport(batchId)
}

async function openImportedDraft(draftId: number | null) {
  if (draftId === null) return
  let draft = drafts.value.find((item) => item.id === draftId)
  if (!draft) {
    await loadDrafts()
    draft = drafts.value.find((item) => item.id === draftId)
  }
  if (draft) openEditor(draft)
}

function openEditor(draft: ListingDraft) {
  selectedId.value = draft.id
  form.value = {
    title: draft.title,
    description: draft.description,
    price: draft.price ?? '',
    images: [...draft.images],
  }
  dialogOpen.value = true
}

function toggleDraftSelection(draftId: number, selected: boolean) {
  selectedDraftIds.value = selected
    ? [...new Set([...selectedDraftIds.value, draftId])]
    : selectedDraftIds.value.filter((id) => id !== draftId)
}

function openPublishDialog() {
  if (!activeBatch.value && !selectedDraftIds.value.length) {
    toast({ title: '请先选择商品', description: '只能选择状态为“准备发布”的草稿' })
    return
  }
  publishDialogOpen.value = true
}

async function startPublishBatch() {
  if (!selectedAccountName.value || !selectedDraftIds.value.length) return
  publishWorking.value = true
  try {
    activeBatch.value = await createPublishBatch(selectedAccountName.value, selectedDraftIds.value, selectedPublishMode.value)
    window.localStorage.setItem(ACTIVE_BATCH_STORAGE_KEY, String(activeBatch.value.id))
    selectedDraftIds.value = []
    await loadDrafts()
    if (activeBatch.value.mode === 'automatic') {
      toast({ title: '自动发布已启动', description: '系统会并行预填、逐件提交；遇到登录或验证会立即停止' })
      scheduleAutoPublishPoll(activeBatch.value.id)
    } else {
      toast({ title: '人工发布批次已创建', description: '点击“打开下一件”后会启动闲鱼发布窗口' })
    }
  } catch (error) {
    toast({ title: '创建失败', description: error instanceof Error ? error.message : '无法创建发布批次', variant: 'destructive' })
  } finally {
    publishWorking.value = false
  }
}

async function prepareNextJob() {
  if (!activeBatch.value) return
  publishWorking.value = true
  try {
    activeBatch.value = await prepareNextPublishJob(activeBatch.value.id)
    toast({ title: '已预填，请人工审核', description: '闲鱼页面会保持打开；请检查内容并由你手动点击“发布”' })
  } catch (error) {
    toast({ title: '预填失败', description: error instanceof Error ? error.message : '请检查登录状态和草稿内容', variant: 'destructive' })
    activeBatch.value = await getPublishBatch(activeBatch.value.id).catch(() => activeBatch.value)
    await loadDrafts()
  } finally {
    publishWorking.value = false
  }
}

async function confirmCurrentJob(job: PublishJob) {
  if (!activeBatch.value) return
  publishWorking.value = true
  try {
    activeBatch.value = await confirmPublishJob(activeBatch.value.id, job.id)
    toast({ title: '发布已确认', description: '系统已记录闲鱼发布结果' })
    await syncBatchCompletion()
  } catch (error) {
    toast({ title: '尚未确认成功', description: error instanceof Error ? error.message : '请先在闲鱼窗口完成发布', variant: 'destructive' })
  } finally {
    publishWorking.value = false
  }
}

async function skipCurrentJob(job: PublishJob) {
  if (!activeBatch.value) return
  publishWorking.value = true
  try {
    activeBatch.value = await skipPublishJob(activeBatch.value.id, job.id)
    toast({ title: '已跳过', description: '该商品已恢复为 ready，可稍后重新发布' })
    await syncBatchCompletion()
  } catch (error) {
    toast({ title: '跳过失败', description: error instanceof Error ? error.message : '请稍后重试', variant: 'destructive' })
  } finally {
    publishWorking.value = false
  }
}

async function cancelCurrentBatch() {
  if (!activeBatch.value) return
  publishWorking.value = true
  try {
    activeBatch.value = await cancelPublishBatch(activeBatch.value.id)
    stopAutoPublishPolling()
    await syncBatchCompletion()
    publishDialogOpen.value = false
    toast({ title: '发布批次已取消', description: '未处理商品已恢复为 ready' })
  } catch (error) {
    toast({ title: '取消失败', description: error instanceof Error ? error.message : '请稍后重试', variant: 'destructive' })
  } finally {
    publishWorking.value = false
  }
}

function closeFinishedBatch() {
  window.localStorage.removeItem(ACTIVE_BATCH_STORAGE_KEY)
  activeBatch.value = null
  publishDialogOpen.value = false
}

async function syncBatchCompletion() {
  if (activeBatch.value?.status !== 'active') {
    window.localStorage.removeItem(ACTIVE_BATCH_STORAGE_KEY)
  }
  await loadDrafts()
}

function addImage() {
  form.value.images.push('')
}

function removeImage(index: number) {
  form.value.images.splice(index, 1)
}

async function saveDraft(status?: ListingDraftStatus) {
  if (selectedId.value === null || !form.value.title.trim()) return
  saving.value = true
  const update: ListingDraftUpdate = {
    title: form.value.title.trim(),
    description: form.value.description,
    price: form.value.price.trim() || null,
    images: form.value.images.map((url) => url.trim()).filter(Boolean),
    ...(status ? { status } : {}),
  }
  try {
    const saved = await updateListingDraft(selectedId.value, update)
    const index = drafts.value.findIndex((item) => item.id === saved.id)
    if (index >= 0) drafts.value[index] = saved
    dialogOpen.value = false
    toast({ title: status === 'ready' ? '已标记为准备发布' : '草稿已保存' })
  } catch (error) {
    toast({ title: '保存失败', description: error instanceof Error ? error.message : '请稍后重试', variant: 'destructive' })
  } finally {
    saving.value = false
  }
}

function formatDate(value: string) {
  return new Date(value).toLocaleString('zh-CN')
}

onMounted(async () => {
  await Promise.all([loadDrafts(), loadAccounts(), restoreActiveBatch(), restoreShopImport()])
})

watch(selectedPublishMode, () => {
  selectedDraftIds.value = selectedDraftIds.value.filter((draftId) => {
    const draft = drafts.value.find((item) => item.id === draftId)
    return draft ? isDraftSelectable(draft) : false
  })
})

onUnmounted(() => {
  stopShopPolling()
  stopAutoPublishPolling()
})
</script>

<template>
  <div class="space-y-6">
    <div>
      <h2 class="text-2xl font-bold text-slate-900">商品库 / 待发布</h2>
      <p class="mt-1 text-sm text-slate-500">从闲鱼单品或店铺生成草稿，并可批量预填发布页；最终提交始终由你确认。</p>
    </div>

    <Card>
      <CardHeader>
        <CardTitle>从闲鱼导入</CardTitle>
        <CardDescription>使用当前账号的正常登录状态读取商品；遇到验证时会停止导入。</CardDescription>
      </CardHeader>
      <CardContent>
        <div class="mb-5 grid gap-4 rounded-lg border bg-slate-50 p-4 sm:grid-cols-2">
          <div class="space-y-2">
            <Label for="library-publish-mode">处理模式</Label>
            <select id="library-publish-mode" v-model="selectedPublishMode" class="h-10 w-full rounded-md border border-input bg-background px-3 text-sm">
              <option value="automatic">自动发布：跳过逐条确认</option>
              <option value="manual">手动整理：保留草稿流程</option>
            </select>
          </div>
          <div v-if="selectedPublishMode === 'automatic'" class="space-y-2">
            <Label for="library-publish-account">自动发布到</Label>
            <select id="library-publish-account" v-model="selectedAccountName" class="h-10 w-full rounded-md border border-input bg-background px-3 text-sm">
              <option v-for="account in accounts" :key="account.name" :value="account.name">{{ account.name }}</option>
            </select>
          </div>
          <p class="text-sm text-slate-500 sm:col-span-2">
            {{ selectedPublishMode === 'automatic'
              ? '店铺新增商品导入后会直接进入自动发布，不需要逐条改成“准备发布”。'
              : '商品先保存为草稿，你可以编辑后再标记为准备发布。' }}
          </p>
        </div>
        <form class="flex flex-col gap-3 sm:flex-row" @submit.prevent="handleImport">
          <Input v-model="importUrl" type="url" required placeholder="https://www.goofish.com/item?id=..." class="flex-1" />
          <Button type="submit" :disabled="importing || !importUrl.trim()">
            <LoaderCircle v-if="importing" class="mr-2 h-4 w-4 animate-spin" />
            <Plus v-else class="mr-2 h-4 w-4" />
            {{ importing ? '正在解析...' : '解析并创建草稿' }}
          </Button>
        </form>
        <div class="my-5 border-t" />
        <form class="flex flex-col gap-3 sm:flex-row" @submit.prevent="handleShopImport">
          <Input v-model="shopUrl" type="url" required placeholder="https://www.goofish.com/personal?userId=..." class="flex-1" />
          <Button type="submit" variant="outline" :disabled="shopImporting || !shopUrl.trim()">
            <LoaderCircle v-if="shopImporting" class="mr-2 h-4 w-4 animate-spin" />
            <Store v-else class="mr-2 h-4 w-4" />
            {{ shopImporting ? '正在同步店铺...' : '从店铺导入' }}
          </Button>
        </form>
        <div v-if="shopImport" class="mt-4 rounded-lg border bg-slate-50 p-4 text-sm">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p class="font-bold text-slate-900">{{ shopImport.source_shop_name || '店铺同步任务' }}</p>
              <p class="text-xs text-slate-500">任务 {{ shopImport.id.slice(0, 8) }} · {{ shopImport.status }}</p>
            </div>
            <Badge :variant="shopImport.status === 'completed' ? 'default' : 'secondary'">
              已处理 {{ shopImport.imported + shopImport.skipped + shopImport.failed }} / {{ shopImport.total }}
            </Badge>
          </div>
          <div class="mt-3 grid grid-cols-3 gap-3 text-center">
            <div class="rounded bg-emerald-50 p-2 text-emerald-700"><strong>{{ shopImport.imported }}</strong><br />新增</div>
            <div class="rounded bg-blue-50 p-2 text-blue-700"><strong>{{ shopImport.skipped }}</strong><br />已存在</div>
            <div class="rounded bg-red-50 p-2 text-red-700"><strong>{{ shopImport.failed }}</strong><br />失败</div>
          </div>
          <p v-if="shopImport.error" class="mt-3 rounded bg-amber-50 p-3 text-amber-800">{{ shopImport.error }}</p>
          <details v-if="shopImport.items.length" class="mt-3">
            <summary class="cursor-pointer font-medium text-slate-700">查看逐项结果（{{ shopImport.items.length }}）</summary>
            <div class="mt-2 max-h-64 divide-y overflow-y-auto rounded border bg-white">
              <div v-for="item in shopImport.items" :key="item.id" class="flex items-center gap-3 p-3">
                <span class="min-w-0 flex-1 truncate">闲鱼 #{{ item.source_item_id }}</span>
                <span :class="item.status === 'failed' ? 'text-red-600' : 'text-slate-500'">{{ shopItemStatusLabels[item.status] }}</span>
                <Button v-if="item.draft_id" size="sm" variant="ghost" @click="openImportedDraft(item.draft_id)">编辑草稿</Button>
                <Button v-else size="sm" variant="ghost" as-child><a :href="item.source_url" target="_blank" rel="noopener noreferrer">查看来源</a></Button>
              </div>
            </div>
          </details>
        </div>
      </CardContent>
    </Card>

    <div class="flex flex-wrap items-center gap-2">
      <Button
        v-for="item in statuses"
        :key="item.value"
        size="sm"
        :variant="activeStatus === item.value ? 'default' : 'outline'"
        @click="activeStatus = item.value"
      >
        {{ item.label }} {{ countStatus(item.value) }}
      </Button>
      <Button size="sm" variant="ghost" class="ml-auto" :disabled="loading" @click="loadDrafts">
        <RotateCw class="mr-2 h-4 w-4" :class="{ 'animate-spin': loading }" />刷新
      </Button>
      <Button v-if="!activeBatch" size="sm" variant="outline" :disabled="!selectableDrafts.length" @click="selectAllVisibleDrafts">
        全选可发布商品
      </Button>
      <Button v-if="!activeBatch && selectedDraftIds.length" size="sm" variant="ghost" @click="clearDraftSelection">
        清空选择
      </Button>
      <Button v-if="activeBatch?.status === 'active'" size="sm" @click="openPublishDialog">
        <Send class="mr-2 h-4 w-4" />继续{{ activeBatch.mode === 'automatic' ? '自动发布' : '人工批次' }} #{{ activeBatch.id }}
      </Button>
      <Button v-else size="sm" :disabled="!selectedDraftIds.length" @click="openPublishDialog">
        <Send class="mr-2 h-4 w-4" />批量发布（{{ selectedDraftIds.length }}）
      </Button>
    </div>

    <div v-if="loading && !drafts.length" class="py-16 text-center text-slate-500">正在加载商品草稿...</div>
    <Card v-else-if="!filteredDrafts.length">
      <CardContent class="flex flex-col items-center py-16 text-slate-500">
        <Box class="mb-3 h-12 w-12 opacity-40" />
        <p>当前分类暂无商品</p>
      </CardContent>
    </Card>
    <div v-else class="grid gap-4">
      <Card v-for="draft in filteredDrafts" :key="draft.id">
        <CardContent class="flex flex-col gap-4 p-5 sm:flex-row sm:items-center">
          <Checkbox
            v-if="isDraftSelectable(draft)"
            :model-value="selectedDraftIds.includes(draft.id)"
            :aria-label="`选择 ${draft.title}`"
            @update:model-value="toggleDraftSelection(draft.id, $event === true)"
          />
          <div class="h-24 w-24 shrink-0 overflow-hidden rounded-xl bg-slate-100">
            <img v-if="draft.images[0]" :src="draft.images[0]" :alt="draft.title" class="h-full w-full object-cover" />
            <div v-else class="flex h-full items-center justify-center"><ImagePlus class="h-7 w-7 text-slate-300" /></div>
          </div>
          <div class="min-w-0 flex-1">
            <div class="mb-2 flex flex-wrap items-center gap-2">
              <Badge :variant="draft.status === 'ready' ? 'default' : 'secondary'">{{ statusLabels[draft.status] }}</Badge>
              <span class="text-xs text-slate-400">闲鱼 #{{ draft.source_item_id }}</span>
            </div>
            <h3 class="truncate font-bold text-slate-900">{{ draft.title }}</h3>
            <p class="mt-1 line-clamp-2 text-sm text-slate-500">{{ draft.description || '暂无商品文案' }}</p>
            <div class="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-400">
              <span class="font-bold text-orange-600">{{ draft.price ? `¥${draft.price}` : '价格待补充' }}</span>
              <span>{{ draft.source_seller_name || draft.source_seller_id || '卖家信息未获取' }}</span>
              <span>更新于 {{ formatDate(draft.updated_at) }}</span>
            </div>
          </div>
          <div class="flex shrink-0 gap-2">
            <Button variant="outline" size="sm" as-child>
              <a :href="draft.source_url" target="_blank" rel="noopener noreferrer"><ExternalLink class="mr-2 h-4 w-4" />来源</a>
            </Button>
            <Button size="sm" @click="openEditor(draft)"><Pencil class="mr-2 h-4 w-4" />编辑</Button>
          </div>
        </CardContent>
      </Card>
    </div>

    <Dialog v-model:open="dialogOpen">
      <DialogContent class="max-h-[90vh] max-w-3xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>编辑商品草稿</DialogTitle>
          <DialogDescription>修改后的字段独立保存，不会覆盖原始采集快照。</DialogDescription>
        </DialogHeader>
        <div class="space-y-5 py-2">
          <div class="space-y-2"><Label for="draft-title">标题</Label><Input id="draft-title" v-model="form.title" /></div>
          <div class="space-y-2"><Label for="draft-price">价格</Label><Input id="draft-price" v-model="form.price" inputmode="decimal" placeholder="例如 299.00" /></div>
          <div class="space-y-2"><Label for="draft-description">商品文案</Label><Textarea id="draft-description" v-model="form.description" rows="7" /></div>
          <div class="space-y-3">
            <div class="flex items-center justify-between"><Label>图片链接</Label><Button type="button" size="sm" variant="outline" @click="addImage"><Plus class="mr-2 h-4 w-4" />添加图片</Button></div>
            <div v-if="!form.images.length" class="rounded-lg border border-dashed p-5 text-center text-sm text-slate-400">暂无图片，可手动添加 URL</div>
            <div v-for="(_image, index) in form.images" :key="index" class="flex items-center gap-2">
              <div class="h-12 w-12 shrink-0 overflow-hidden rounded bg-slate-100"><img v-if="form.images[index]" :src="form.images[index]" alt="商品图片预览" class="h-full w-full object-cover" /></div>
              <Input v-model="form.images[index]" aria-label="图片链接" />
              <Button type="button" size="sm" variant="ghost" @click="removeImage(index)">删除</Button>
            </div>
          </div>
        </div>
        <DialogFooter class="gap-2">
          <Button variant="outline" :disabled="saving" @click="saveDraft()">保存草稿</Button>
          <Button :disabled="saving || !form.title.trim()" @click="saveDraft('ready')">
            <LoaderCircle v-if="saving" class="mr-2 h-4 w-4 animate-spin" />标记为准备发布
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <Dialog v-model:open="publishDialogOpen">
      <DialogContent class="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>批量发布</DialogTitle>
          <DialogDescription>可选择人工确认，或由系统逐件顺序发布；遇到登录或验证会立即停止。</DialogDescription>
        </DialogHeader>

        <div v-if="!activeBatch" class="space-y-5 py-2">
          <div class="rounded-lg bg-amber-50 p-4 text-sm text-amber-800">
            已选择 {{ selectedDraftIds.length }} 件商品。自动模式可直接发布 draft/ready 商品；人工模式只接受 ready 商品。
          </div>
          <div class="space-y-2">
            <Label for="publish-account">目标闲鱼账号</Label>
            <select id="publish-account" v-model="selectedAccountName" class="h-10 w-full rounded-md border border-input bg-background px-3 text-sm">
              <option v-for="account in accounts" :key="account.name" :value="account.name">{{ account.name }}</option>
            </select>
            <p v-if="!accounts.length" class="text-sm text-red-500">暂无账号，请先到账号管理添加登录状态。</p>
          </div>
          <div class="space-y-2">
            <Label for="publish-mode">发布方式</Label>
            <select id="publish-mode" v-model="selectedPublishMode" class="h-10 w-full rounded-md border border-input bg-background px-3 text-sm">
              <option value="automatic">并行预填、顺序自动发布</option>
              <option value="manual">预填后由我手动确认</option>
            </select>
            <p class="text-sm text-slate-500">
              {{ selectedPublishMode === 'automatic'
                ? '系统可同时预填少量页面，但最终发布严格排队，确认上一件成功后才提交下一件。'
                : '系统只预填内容并保留闲鱼页面，由你检查并点击最终发布。' }}
            </p>
          </div>
        </div>

        <div v-else class="space-y-5 py-2">
          <div class="flex items-center justify-between rounded-lg bg-slate-50 p-4">
            <div><p class="font-bold">批次 #{{ activeBatch.id }}</p><p class="text-sm text-slate-500">账号：{{ activeBatch.account_name }} · {{ activeBatch.mode === 'automatic' ? '并行预填 / 顺序提交' : '人工确认' }}</p></div>
            <Badge>{{ completedJobCount }} / {{ activeBatch.jobs.length }}</Badge>
          </div>

          <div v-if="activeBatch.mode === 'automatic' && activeBatch.automation_status === 'running'" class="rounded-xl border border-blue-200 bg-blue-50 p-4 text-blue-800">
            <p class="font-bold">正在并行预填、顺序发布</p>
            <p class="mt-1 text-sm">可以同时准备少量页面，但最终提交始终一次一件，并在确认成功后继续。</p>
          </div>

          <div v-if="activeBatch.mode === 'automatic' && activeBatch.automation_error" class="rounded-xl border border-amber-200 bg-amber-50 p-4 text-amber-800">
            <p class="font-bold">自动发布已停止</p>
            <p class="mt-1 text-sm">{{ activeBatch.automation_error }}</p>
          </div>

          <div v-if="activeBatch.mode === 'manual' && awaitingJob" class="rounded-xl border border-blue-200 bg-blue-50 p-4">
            <p class="font-bold text-blue-900">已预填，请在闲鱼页面检查并手动发布</p>
            <p class="mt-1 text-sm text-blue-700">{{ awaitingJob.draft_title }}</p>
            <ol class="mt-3 list-inside list-decimal space-y-1 text-sm text-blue-800">
              <li>检查图片、描述、价格和发货设置</li>
              <li>由你手动点击闲鱼页面底部“发布”</li>
              <li>看到发布成功后，回到这里点击“确认已发布”</li>
            </ol>
          </div>

          <div class="divide-y rounded-lg border">
            <div v-for="job in activeBatch.jobs" :key="job.id" class="flex items-center gap-3 p-3 text-sm">
              <img v-if="job.draft_image" :src="job.draft_image" alt="" class="h-10 w-10 rounded object-cover" />
              <div class="min-w-0 flex-1"><p class="truncate font-medium">{{ job.position }}. {{ job.draft_title }}</p><p v-if="job.error" class="text-xs text-red-500">{{ job.error }}</p></div>
              <Badge :variant="job.status === 'published' ? 'default' : 'secondary'">{{ publishJobLabels[job.status] }}</Badge>
            </div>
          </div>

          <div v-if="activeBatch.status === 'completed'" class="flex items-center gap-2 rounded-lg bg-emerald-50 p-4 text-emerald-700">
            <CheckCircle2 class="h-5 w-5" />本批次已处理完成
          </div>
        </div>

        <DialogFooter class="flex-wrap gap-2">
          <template v-if="!activeBatch">
            <Button variant="outline" @click="publishDialogOpen = false">取消</Button>
            <Button :disabled="publishWorking || !selectedAccountName || !accounts.length" @click="startPublishBatch">
              <LoaderCircle v-if="publishWorking" class="mr-2 h-4 w-4 animate-spin" />{{ selectedPublishMode === 'automatic' ? '开始自动发布' : '创建人工发布批次' }}
            </Button>
          </template>
          <template v-else-if="activeBatch.mode === 'automatic' && activeBatch.status === 'active'">
            <Button variant="ghost" :disabled="publishWorking" @click="cancelCurrentBatch">停止后续发布</Button>
            <Button variant="outline" @click="publishDialogOpen = false">后台继续</Button>
          </template>
          <template v-else-if="activeBatch.mode === 'manual' && activeBatch.status === 'active'">
            <Button variant="ghost" :disabled="publishWorking" @click="cancelCurrentBatch">取消整个批次</Button>
            <Button v-if="awaitingJob" variant="outline" :disabled="publishWorking" @click="skipCurrentJob(awaitingJob)">跳过此商品</Button>
            <Button v-if="awaitingJob" :disabled="publishWorking" @click="confirmCurrentJob(awaitingJob)">
              <LoaderCircle v-if="publishWorking" class="mr-2 h-4 w-4 animate-spin" />确认已发布
            </Button>
            <Button v-else-if="hasQueuedJobs" :disabled="publishWorking" @click="prepareNextJob">
              <LoaderCircle v-if="publishWorking" class="mr-2 h-4 w-4 animate-spin" /><Send v-else class="mr-2 h-4 w-4" />打开下一件并预填
            </Button>
          </template>
          <Button v-else @click="closeFinishedBatch">关闭</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </div>
</template>
