import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ===== 人数容量联审 =====

import type { CapacityCandidate, Grant, ReviewPackage, SlotState } from '@/data/capacity'

export async function listReviewPackages(status?: string): Promise<ReviewPackage[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : ''
  const response = await request(`/api/capacity_review/packages${query}`)
  if (!response.ok) throw new Error('确认包读取失败')
  return (await response.json()) as ReviewPackage[]
}

export async function getReviewPackage(id: number): Promise<ReviewPackage> {
  const response = await request(`/api/capacity_review/packages/${id}`)
  if (!response.ok) throw new Error('确认包读取失败')
  return (await response.json()) as ReviewPackage
}

export async function createReviewPackage(values: {
  方案ID: number
  场地记录ID: number
  档期?: string
  登记编号?: string
  代办授权?: Grant[]
}): Promise<ActionResult & { entry?: ReviewPackage }> {
  const response = await request('/api/capacity_review/packages', {
    method: 'POST',
    body: JSON.stringify(values),
  })
  return await response.json()
}

export async function submitReviewPackage(id: number): Promise<ActionResult> {
  const response = await request(`/api/capacity_review/packages/${id}/submit`, {
    method: 'POST',
    body: '{}',
  })
  return await response.json()
}

export async function reviewReviewPackage(
  id: number,
  values: { 布置方式?: string; 档期?: string },
): Promise<ActionResult & { entry?: ReviewPackage }> {
  const response = await request(`/api/capacity_review/packages/${id}/review`, {
    method: 'POST',
    body: JSON.stringify(values),
  })
  return await response.json()
}

export async function reviseVenueCapacity(
  venueId: number,
  capacities: Record<string, number>,
  reason?: string,
): Promise<ActionResult> {
  const response = await request(`/api/capacity_review/venue/${venueId}/revision`, {
    method: 'POST',
    body: JSON.stringify({ 容量: capacities, 原因: reason }),
  })
  return await response.json()
}

export async function approvePackageCapacity(
  packageId: number,
  values: { 场地记录ID: number; 布置方式: string; 容量: number },
): Promise<ActionResult> {
  const response = await request(`/api/capacity_review/packages/${packageId}/capacity`, {
    method: 'POST',
    body: JSON.stringify(values),
  })
  return await response.json()
}

export async function fetchCapacityCandidates(
  packageId: number,
): Promise<CapacityCandidate[]> {
  const payload = await getReviewPackage(packageId)
  return payload.容量候选 ?? []
}

export async function fetchSlotState(venueId: number): Promise<SlotState[]> {
  const response = await request(`/api/venue/${venueId}`)
  if (!response.ok) throw new Error('场地档位读取失败')
  const venue = (await response.json()) as { 档位?: SlotState[] }
  return venue.档位 ?? []
}
