import { createApp, h, nextTick, ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import { api } from '../src/api'
import PlanImport from '../src/components/PlanImport.vue'
import { localOffset } from '../src/spatial'
import type { Overlay, Preflight, Spec, XY } from '../src/types'

describe('栅格控规图导入', () => {
  it.each(['pdf', 'jpg'])('自动停靠 %s，移除手填位置，仅显示当前方法工具', async extension => {
    const anchor: XY = [113.515, 22.13]
    const center: XY = [113.55, 22.15]
    const sample: Preflight = {
      width_px: 400, height_px: 200, scale: { m_per_pixel: null, source: 'uncalibrated', needs_scale_confirm: true },
      legend: [], legend_stats: { classified: 0, total: 0 }, warnings: [], preview_base64: 'AA==',
    }
    const preflight = vi.spyOn(api, 'preflight').mockResolvedValue(sample)
    const host = document.createElement('div')
    const onDock = vi.fn()
    const onOverlay = vi.fn<(overlay: Overlay) => void>()
    const app = createApp(PlanImport, {
      spec: { plan_defaults: { anchor, opacity: .55 }, landuses: {} } as Spec,
      docked: false, registrationMode: 'uniform', onDock, onOverlay,
      getViewport: () => ({ center, widthMetres: 1000 }), basemap: { mode: 'offline', tk: 'configured' },
    })
    app.mount(host)
    try {
      const input = host.querySelector<HTMLInputElement>('input[type=file]')!
      Object.defineProperty(input, 'files', { value: [new File(['fixture'], 'plan.' + extension)] })
      input.dispatchEvent(new Event('change'))
      await vi.waitFor(() => expect(onDock).toHaveBeenCalledWith(false))
      const [a, b] = onOverlay.mock.lastCall![0].corners
      expect(localOffset(center, b)[0] - localOffset(center, a)[0]).toBeCloseTo(600, 6)
      expect((a[0] + b[0]) / 2).toBeCloseTo(center[0], 12)
      expect(host.textContent).not.toMatch(/图心经度|图心纬度|比例尺 m\/px|顺时针旋转|实际图幅[宽高]|两点精准对齐/)
      expect(host.querySelector('textarea')).toBeNull()
    } finally {
      app.unmount()
      preflight.mockRestore()
    }
  })

  it('四点、六点和道路骨架工具互斥', async () => {
    const anchor: XY = [113.515, 22.13]
    const preflight = vi.spyOn(api, 'preflight').mockResolvedValue({
      width_px: 400, height_px: 200, scale: { m_per_pixel: 2, source: 'scale_bar_labels', needs_scale_confirm: false },
      legend: [], legend_stats: { classified: 0, total: 0 }, warnings: [], preview_base64: 'AA==',
    })
    const host = document.createElement('div')
    const mode = ref<'uniform' | 'free-transform'>('free-transform')
    const app = createApp(() => h(PlanImport, {
      spec: { plan_defaults: { anchor, opacity: .55 }, landuses: {} } as Spec,
      docked: true, registrationMode: mode.value, 'onUpdate:registrationMode': value => { mode.value = value },
      getViewport: () => undefined, basemap: { mode: 'proxy', tk: 'configured' },
    }))
    app.mount(host)
    try {
      const input = host.querySelector<HTMLInputElement>('input[type=file]')!
      Object.defineProperty(input, 'files', { value: [new File(['fixture'], 'plan.png')] })
      input.dispatchEvent(new Event('change'))
      await vi.waitFor(() => expect(host.textContent).toContain('自由变形'))
      expect(host.textContent).not.toMatch(/开始采点|撤销上一点|清空点位|开始道路骨架匹配|拖动底图|手工颜色规则/)
      expect(host.querySelector('.registration-methods [aria-pressed="true"]')).toBeNull()
      expect(host.querySelectorAll('.d-pad button')).toHaveLength(4)
      expect(host.querySelector('.d-pad span[aria-hidden="true"]')).toBeTruthy()
      expect([...host.querySelectorAll('.adjust-transform button')].map(b => b.textContent))
        .toEqual(['缩小', '放大', '左旋 0.5°', '右旋 0.5°'])
      const toggle = host.querySelector<HTMLButtonElement>('[aria-label="地图操作"] button')!
      expect(mode.value).toBe('uniform')
      toggle.click()
      await nextTick()
      expect(mode.value).toBe('free-transform')
      expect(toggle.getAttribute('aria-pressed')).toBe('true')
      toggle.click()
      await nextTick()
      expect(mode.value).toBe('uniform')
      const select = async (label: string) => {
        Array.from(host.querySelectorAll<HTMLButtonElement>('.registration-methods button'))
          .find(button => button.textContent === label)!.click()
        await nextTick()
      }
      await select('4 控制点')
      expect(host.textContent).toContain('开始采点 (0/4)')
      await select('4 控制点')
      expect(host.textContent).not.toMatch(/开始采点|撤销上一点|清空点位/)
      await select('6 控制点')
      expect(host.textContent).toContain('开始采点 (0/6)')
      expect(host.textContent).not.toMatch(/0\/4|开始道路骨架匹配|上传参考路网/)
      await select('道路骨架匹配')
      expect(host.textContent).toContain('当前天地图矢量底图')
      expect(host.textContent).toContain('开始道路骨架匹配')
      expect(host.textContent).not.toMatch(/开始采点|撤销上一点|清空点位/)
    } finally {
      app.unmount()
      preflight.mockRestore()
    }
  })
})
