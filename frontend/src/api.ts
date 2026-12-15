import type { Evaluation, PlanResult, PlanningRequest, Preflight, Preview, SearchItem, Sensitivity,
  SkeletonMatch, Spec, Vision, XY } from './types'

export async function send(url: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(url, init)
  if (response.ok) return response
  const payload = await response.json().catch(() => null)
  const detail = payload?.detail
  const message = Array.isArray(detail)
    ? detail.map(item => [item.loc?.join('.'), item.msg].filter(Boolean).join(' · ')).join('；')
    : payload?.message || (typeof detail === 'string' ? detail : null)
  throw new Error(message || `请求失败（HTTP ${response.status}）`)
}

async function json<T>(url: string, init?: RequestInit): Promise<T> {
  return (await send(url, init)).json() as Promise<T>
}

export function postBody(data: unknown): RequestInit {
  return { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) }
}

export function fileBody(file: File, options?: unknown, vision?: Vision): RequestInit {
  const body = new FormData()
  body.set('file', file)
  if (options !== undefined) body.set('options', JSON.stringify(options))
  if (vision) body.set('llm', JSON.stringify(vision))
  return { method: 'POST', body }
}

export type AnalyzeMode = 'analyze' | 'dxf' | 'analyze-llm'
export const api = {
  spec: () => json<Spec>('/api/spec'),
  platform: (payload: unknown) => json<Preview>('/api/ingest/platform',
    payload instanceof File ? fileBody(payload) : postBody(payload)),
  preflight: (file: File, options?: unknown) => json<Preflight>('/api/ingest/plan/preflight', fileBody(file, options)),
  analyze: (mode: AnalyzeMode, file: File, options: unknown, vision?: Vision) =>
    json<PlanResult>('/api/ingest/plan/' + mode, fileBody(file, options, vision)),
  skeletonMatch: (file: File, options: { initial_corners: XY[]; tianditu_tk?: string; reference_geojson?: object }) =>
    json<SkeletonMatch>('/api/ingest/plan/skeleton-match', fileBody(file, options)),
  visionTest: (vision: Vision) => json<{ ok: boolean; message?: string }>('/api/ingest/llm/test', postBody(vision)),
  evaluate: (payload: PlanningRequest) => json<Evaluation>('/api/evaluate', postBody(payload)),
  sensitivity: (payload: Record<string, unknown>, signal?: AbortSignal) =>
    json<Sensitivity>('/api/sensitivity', { ...postBody(payload), signal }),
  export: (kind: 'geojson' | 'excel' | 'docx', payload: PlanningRequest) =>
    send('/api/export/' + kind, postBody(payload)),
  mapCheck: (tk: string) => json<{ ok: boolean; summary: string }>('/api/tianditu/check?' + new URLSearchParams({ tk })),
  mapSearch: (tk: string, q: string, extent?: string) => {
    const params = new URLSearchParams({ tk, q })
    if (extent) params.set('extent', extent)
    return json<{ ok: boolean; items: SearchItem[]; errors: string[] }>('/api/tianditu/search?' + params)
  },
}

export function downloadName(header: string | null, fallback: string) {
  const match = header?.match(/filename\*=UTF-8''([^;]+)/i)
  if (match) {
    try { return decodeURIComponent(match[1]) } catch { return fallback }
  }
  return header?.match(/filename="?([^";]+)"?/i)?.[1].trim() || fallback
}

export function downloadBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = name
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function stored(key: string) {
  try { return localStorage.getItem(key) ?? '' } catch { return '' }
}

export function storeLocal(key: string, value: string) {
  try {
    if (value) localStorage.setItem(key, value)
    else localStorage.removeItem(key)
    return true
  } catch { return false }
}
