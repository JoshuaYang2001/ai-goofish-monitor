<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Box, ExternalLink, ImagePlus, LoaderCircle, Pencil, Plus, RotateCw } from 'lucide-vue-next'
import { getListingDrafts, importListing, updateListingDraft } from '@/api/listing-drafts'
import type { ListingDraft, ListingDraftStatus, ListingDraftUpdate } from '@/types/listing-draft'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { useToast } from '@/components/ui/toast/use-toast'

const { toast } = useToast()
const drafts = ref<ListingDraft[]>([])
const loading = ref(false)
const importing = ref(false)
const saving = ref(false)
const importUrl = ref('')
const activeStatus = ref<ListingDraftStatus | 'all'>('all')
const dialogOpen = ref(false)
const selectedId = ref<number | null>(null)
const form = ref({ title: '', description: '', price: '', images: [] as string[] })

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

function countStatus(status: ListingDraftStatus | 'all') {
  return status === 'all' ? drafts.value.length : drafts.value.filter((item) => item.status === status).length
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

onMounted(loadDrafts)
</script>

<template>
  <div class="space-y-6">
    <div>
      <h2 class="text-2xl font-bold text-slate-900">商品库 / 待发布</h2>
      <p class="mt-1 text-sm text-slate-500">从闲鱼单品链接生成可编辑草稿；当前不会自动发布。</p>
    </div>

    <Card>
      <CardHeader>
        <CardTitle>从闲鱼导入</CardTitle>
        <CardDescription>使用当前账号的正常登录状态读取商品；遇到验证时会停止导入。</CardDescription>
      </CardHeader>
      <CardContent>
        <form class="flex flex-col gap-3 sm:flex-row" @submit.prevent="handleImport">
          <Input v-model="importUrl" type="url" required placeholder="https://www.goofish.com/item?id=..." class="flex-1" />
          <Button type="submit" :disabled="importing || !importUrl.trim()">
            <LoaderCircle v-if="importing" class="mr-2 h-4 w-4 animate-spin" />
            <Plus v-else class="mr-2 h-4 w-4" />
            {{ importing ? '正在解析...' : '解析并创建草稿' }}
          </Button>
        </form>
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
  </div>
</template>
