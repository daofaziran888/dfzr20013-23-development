/** 人数容量联审：送审页与服务端确认包的数据契约。 */

export type CapacityCandidate = {
  布置方式: string
  档期: string
  场地记录ID: number
  场地名称: string
  场地版本号: number
  容量: number
  方案人数: number
  可容纳: boolean
  入席人数: number
  候补人数: number
  结果: string
}

export type Grant = { 布置方式: string; 可改版?: boolean }

export type ReviewPackage = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  方案ID: number
  场地记录ID: number
  场地名称: string
  决定档期: string
  档期: string
  承诺人数: number
  场地版本号: number
  布置方式: string | null
  可兑现: string | null
  占位: string
  登记编号: string
  负责人: string
  备注说明: string
  方案确认稿: Record<string, unknown>
  场地有效座量: Record<string, unknown>
  容量候选: CapacityCandidate[]
  选择布置: string
  代办授权: Grant[]
  授权状态: string
  邀请记录: { 宾客记录ID: number; 本轮状态?: string; 原邀请状态?: string }[]
  入席人数: number | null
  候补人数: number | null
  获准人数?: number
  未入席人数?: number
  实际容量?: number
  冻结快照?: Record<string, unknown> | null
  重审原因?: string | null
  失效原因?: string | null
  场地改版提示?: string
}

export type SlotState = {
  档期: string
  状态: string
  确认包ID: number | null
  版本?: number
  登记编号?: string
  布置方式?: string
  保留人数?: number
}
