<template>
  <section class="page" data-module="capacity_review">
    <header class="page-head">
      <div>
        <h2>人数容量联审</h2>
        <p class="page-desc">
          把新人方案确认稿和场地有效座量放进同一份确认包：人数、场地、档期和可布置容量必须一起兑现。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn ghost" data-testid="revise-venue" type="button" :disabled="busy" @click="reviseVenue({ 原布景: 108, 简版布景: 122 })">
          场地更正 108/122
        </button>
        <button class="btn ghost" data-testid="approve-simple" type="button" :disabled="busy" @click="approveCapacity('简版布景', 122)">
          核准简版 122
        </button>
        <button class="btn" data-testid="reload-packages" type="button" @click="reload(false)">
          重新读取确认包
        </button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" role="alert">{{ errorMessage }}</p>
    <p v-if="noticeMessage" class="notice-text" role="status" data-testid="notice">
      {{ noticeMessage }}
    </p>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value" :data-testid="`stat-${item.key}`">{{ item.value }}</strong>
      </article>
    </div>

    <div class="review-grid">
      <aside class="review-side">
        <h3 class="review-title">确认包</h3>
        <ul v-if="packages.length" class="package-list">
          <li v-for="item in packages" :key="item.id">
            <button
              class="package-item"
              :class="{ active: item.id === selectedId }"
              type="button"
              :data-testid="`package-${item.id}`"
              @click="selectPackage(item.id)"
            >
              <span class="package-no">{{ item.登记编号 }}</span>
              <span class="package-meta">
                {{ item.承诺人数 }} 人 · {{ item.档期 }}
              </span>
              <span class="badge" :data-status="item.status">{{ item.status }}</span>
              <span v-if="item.布置方式" class="package-meta">{{ item.布置方式 }}</span>
            </button>
          </li>
        </ul>
        <p v-else class="empty-state">暂无确认包，先按 120 人方案送审。</p>
      </aside>

      <main class="review-main">
        <form class="review-form" @submit.prevent="openPackage">
          <label>
            <span>方案 ID</span>
            <input v-model="form.方案ID" data-testid="form-proposal" type="number" min="1" required />
          </label>
          <label>
            <span>场地记录 ID</span>
            <input v-model="form.场地记录ID" data-testid="form-venue" type="number" min="1" required />
          </label>
          <label>
            <span>决定档期</span>
            <input v-model="form.档期" data-testid="form-slot" placeholder="留空取场地可用档期" />
          </label>
          <label>
            <span>登记编号</span>
            <input v-model="form.登记编号" data-testid="form-no" placeholder="CAPA-XXXX" />
          </label>
          <label class="review-check">
            <input v-model="form.原布景授权" data-testid="grant-normal" type="checkbox" />
            <span>新人已签原布景改版代办</span>
          </label>
          <label class="review-check">
            <input v-model="form.简版授权" data-testid="grant-simple" type="checkbox" />
            <span>新人已签简版布景改版代办</span>
          </label>
          <button class="btn primary" data-testid="create-package" type="submit" :disabled="busy">
            送联审
          </button>
        </form>

        <article v-if="selected" class="package-detail" data-testid="package-detail">
          <header class="package-head">
            <div>
              <h3>
                确认包 {{ selected.登记编号 }}
                <span class="badge" :data-status="selected.status">{{ selected.status }}</span>
                <span v-if="selected.可兑现" class="badge" :data-status="selected.可兑现">
                  {{ selected.可兑现 }}
                </span>
              </h3>
              <p class="page-desc">
                方案：{{ selected.方案确认稿?.婚礼主题 }} ·
                {{ selected.承诺人数 }} 人 ·
                {{ selected.场地名称 }} · {{ selected.档期 }} ·
                档位 {{ selected.占位 }}
              </p>
            </div>
            <div class="row-actions">
              <button
                class="btn"
                data-testid="submit-package"
                type="button"
                :disabled="busy"
                @click="submitPackage"
              >
                提交联审
              </button>
              <button
                class="btn primary"
                data-testid="review-normal"
                type="button"
                :disabled="busy || !canReview"
                @click="reviewPackage('原布景')"
              >
                复核 · 原布景
              </button>
              <button
                class="btn"
                data-testid="review-simple"
                type="button"
                :disabled="busy || !canReview"
                @click="reviewPackage('简版布景')"
              >
                复核 · 简版布景
              </button>
            </div>
          </header>

          <p v-if="selected.重审原因" class="error-text">{{ selected.重审原因 }}</p>
          <p v-if="selected.失效原因" class="error-text">{{ selected.失效原因 }}</p>
          <p v-if="selected.场地改版提示" class="notice-text">{{ selected.场地改版提示 }}</p>

          <div class="detail-grid">
            <div>
              <span class="stat-label">方案确认稿</span>
              <p class="detail-value">
                {{ selected.方案确认稿?.婚礼主题 }} ·
                {{ selected.方案确认稿?.宾客规模 }} 人 ·
                {{ selected.方案确认稿?.确认状态 }}
              </p>
            </div>
            <div>
              <span class="stat-label">场地有效座量</span>
              <p class="detail-value">
                {{ selected.场地有效座量?.场地名称 }} v{{ selected.场地有效座量?.版本 }} ·
                <span v-for="(value, name) in selected.场地有效座量?.容量" :key="String(name)">
                  {{ name }} {{ value }} 人
                </span>
              </p>
            </div>
            <div>
              <span class="stat-label">本轮实际达成</span>
              <p class="detail-value">
                {{ selected.入席人数 ?? '—' }} 人入席 / {{ selected.候补人数 ?? '—' }} 人候补 ·
                {{ selected.布置方式 || '未选定布置' }}
              </p>
            </div>
            <div>
              <span class="stat-label">档位</span>
              <p class="detail-value">{{ selected.占位 }} · {{ selected.档期 }}</p>
            </div>
          </div>

          <div class="table-scroll">
            <table class="data-table" data-testid="candidate-table">
              <thead>
                <tr>
                  <th>布置方式</th>
                  <th>档期</th>
                  <th>场地</th>
                  <th>容量</th>
                  <th>方案人数</th>
                  <th>结果</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in selected.容量候选" :key="`${row.布置方式}-${row.档期}`">
                  <td>{{ row.布置方式 }}</td>
                  <td>{{ row.档期 }}</td>
                  <td>{{ row.场地名称 }} v{{ row.场地版本号 }}</td>
                  <td>{{ row.容量 }}</td>
                  <td>{{ row.方案人数 }}</td>
                  <td>
                    {{ row.结果 }}
                    <span v-if="row.候补人数">（{{ row.候补人数 }} 人候补）</span>
                  </td>
                </tr>
                <tr v-if="!selected.容量候选.length">
                  <td colspan="6" class="empty-state">按场地当前版本还没有可兑现候选</td>
                </tr>
              </tbody>
            </table>
          </div>

          <div class="table-scroll">
            <table class="data-table" data-testid="slot-table">
              <thead>
                <tr><th>档期</th><th>档位状态</th><th>占用确认包</th><th>保留人数</th><th>本布局</th></tr>
              </thead>
              <tbody>
                <tr v-for="slot in slots" :key="slot.档期">
                  <td>{{ slot.档期 }}</td>
                  <td>{{ slot.状态 }}</td>
                  <td>{{ slot.登记编号 || (slot.确认包ID ? `#${slot.确认包ID}` : '—') }}</td>
                  <td>{{ slot.保留人数 ?? '—' }}</td>
                  <td>{{ slot.布置方式 ?? '—' }}</td>
                </tr>
                <tr v-if="!slots.length">
                  <td colspan="5" class="empty-state">场地还没有档位记录</td>
                </tr>
              </tbody>
            </table>
          </div>
        </article>

        <article v-else class="package-detail empty-state" data-testid="package-empty">
          <p>选择左侧确认包可查看与场地同步后的真实档位；刷新页面后原确认包会保留。</p>
        </article>
      </main>
    </div>

    <footer class="page-foot">
      <span>确认包与场地档位共用同一份快照，不跨版本拼人数与容量。</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import {
  approvePackageCapacity,
  createReviewPackage,
  fetchSlotState,
  getReviewPackage,
  listReviewPackages,
  reviewReviewPackage,
  reviseVenueCapacity,
  submitReviewPackage,
} from '@/api/backend-service'
import type { Grant, ReviewPackage, SlotState } from '@/data/capacity'

const packages = ref<ReviewPackage[]>([])
const selectedId = ref<number | null>(null)
const slots = ref<SlotState[]>([])
const errorMessage = ref('')
const noticeMessage = ref('')
const busy = ref(false)

const form = ref({
  方案ID: '4',
  场地记录ID: '4',
  档期: '',
  登记编号: '',
  原布景授权: true,
  简版授权: true,
})

const selected = computed(() => packages.value.find((item) => item.id === selectedId.value) ?? null)
const canReview = computed(() =>
  Boolean(selected.value) && ['待送审', '已送审', '待重审'].includes(selected.value!.status),
)
const stats = computed(() => [
  { key: 'confirmed', label: '已确认确认包', value: packages.value.filter((p) => p.status === '已确认').length },
  { key: 'pending', label: '待送审/待复核', value: packages.value.filter((p) => ['待送审', '已送审'].includes(p.status)).length },
  { key: 'recheck', label: '场地改版待重审', value: packages.value.filter((p) => p.status === '待重审').length },
  { key: 'capacity', label: '当前座位', value: selected.value?.场地有效座量?.容量 ? Object.entries(selected.value.场地有效座量.容量).map(([k, v]) => `${k} ${v}`).join(' / ') : '—' },
])

function grants(): Grant[] {
  const result: Grant[] = []
  if (form.value.原布景授权) result.push({ 布置方式: '原布景', 可改版: true })
  if (form.value.简版授权) result.push({ 布置方式: '简版布景', 可改版: true })
  return result
}

async function reload(preserve = true) {
  errorMessage.value = ''
  try {
    packages.value = await listReviewPackages()
    if (selectedId.value !== null && packages.value.some((item) => item.id === selectedId.value)) {
      const fresh = await getReviewPackage(selectedId.value)
      packages.value = packages.value.map((item) => (item.id === fresh.id ? fresh : item))
    } else if (preserve || !selectedId.value) {
      selectedId.value = packages.value[0]?.id ?? null
    }
    await reloadSlots()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '确认包读取失败'
  }
}

async function reloadSlots() {
  const venueId = selected.value?.场地记录ID ?? Number(form.value.场地记录ID)
  if (!venueId) return
  try {
    slots.value = await fetchSlotState(venueId)
  } catch {
    slots.value = []
  }
}

async function selectPackage(id: number) {
  selectedId.value = id
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const fresh = await getReviewPackage(id)
    packages.value = packages.value.map((item) => (item.id === id ? fresh : item))
    await reloadSlots()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '确认包读取失败'
  }
}

async function openPackage() {
  busy.value = true
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await createReviewPackage({
      方案ID: Number(form.value.方案ID),
      场地记录ID: Number(form.value.场地记录ID),
      档期: form.value.档期 || undefined,
      登记编号: form.value.登记编号 || undefined,
      代办授权: grants(),
    })
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    const created = (result.entry as ReviewPackage | undefined) ?? null
    await reload()
    if (created) await selectPackage(created.id)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '送审建档失败'
  } finally {
    busy.value = false
  }
}

async function submitPackage() {
  if (!selected.value) return
  busy.value = true
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await submitReviewPackage(selected.value.id)
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '提交联审失败'
  } finally {
    busy.value = false
  }
}

async function reviewPackage(layout: string) {
  if (!selected.value) return
  busy.value = true
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await reviewReviewPackage(selected.value.id, { 布置方式: layout })
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '复核失败'
  } finally {
    busy.value = false
  }
}

async function reviseVenue(capacities: Record<string, number>) {
  if (!selected.value) return
  busy.value = true
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await reviseVenueCapacity(selected.value.场地记录ID, capacities, '场地更正')
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '场地更正失败'
  } finally {
    busy.value = false
  }
}

async function approveCapacity(layout: string, capacity: number) {
  if (!selected.value) return
  busy.value = true
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await approvePackageCapacity(selected.value.id, {
      场地记录ID: selected.value.场地记录ID,
      布置方式: layout,
      容量: capacity,
    })
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '容量核准失败'
  } finally {
    busy.value = false
  }
}

// 刷新或重新进入页面时从服务端恢复原确认包与场地同步后的真实档位。
onMounted(() => reload(false))
watch(selectedId, () => void reloadSlots())

defineExpose({ reviseVenue, approveCapacity })
</script>
