import { createApp, nextTick } from 'vue'
import { expect, it, vi } from 'vitest'
import { api } from '../src/api'
import { defaultBasemap } from '../src/basemap'
import BasemapDialog from '../src/components/BasemapDialog.vue'
import DataInputDialog from '../src/components/DataInputDialog.vue'
import type { Spec } from '../src/types'

it('数据输入中的算例和取消按钮不提交已粘贴的平台数据', async () => {
  const host = document.createElement('div')
  document.body.append(host)
  const original = HTMLDialogElement.prototype.showModal
  HTMLDialogElement.prototype.showModal = vi.fn()
  const platform = vi.spyOn(api, 'platform').mockRejectedValue(new Error('请检查地块'))
  const onDemo = vi.fn(), onBenchmark = vi.fn(), onClose = vi.fn()
  const app = createApp(DataInputDialog, {
    spec: {} as Spec, registrationMode: 'uniform', basemap: defaultBasemap,
    busy: false, error: '', getViewport: () => undefined, onDemo, onBenchmark, onClose,
  })
  try {
    app.mount(host)
    await nextTick()
    const pasted = host.querySelector('textarea')!
    pasted.value = '{"parcels":[]}'
    pasted.dispatchEvent(new Event('input'))
    const buttons = host.querySelectorAll<HTMLButtonElement>('.quick-actions button')
    expect(buttons).toHaveLength(2)
    buttons[0].click()
    buttons[1].click()
    host.querySelector<HTMLButtonElement>('.dialog-actions button[type="button"]')!.click()
    expect(onDemo).toHaveBeenCalledOnce()
    expect(onBenchmark).toHaveBeenCalledOnce()
    expect(onClose).toHaveBeenCalledOnce()
    expect(platform).not.toHaveBeenCalled()
    host.querySelector<HTMLButtonElement>('.dialog-actions .primary')!.click()
    expect(platform).toHaveBeenCalledWith({ parcels: [] })
    await vi.waitFor(() => expect(host.querySelector('[role="alert"]')?.textContent).toContain('请检查地块'))
  } finally {
    app.unmount()
    host.remove()
    platform.mockRestore()
    HTMLDialogElement.prototype.showModal = original
  }
})

it('应用底图后保留弹窗并显示成功提示，取消时关闭', async () => {
  const host = document.createElement('div')
  const original = HTMLDialogElement.prototype.showModal
  HTMLDialogElement.prototype.showModal = vi.fn()
  const onClose = vi.fn(), onApply = vi.fn()
  const app = createApp(BasemapDialog, { config: defaultBasemap, onClose, onApply })
  try {
    app.mount(host)
    host.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true }))
    await nextTick()
    expect(onApply).toHaveBeenCalledWith(defaultBasemap)
    expect(onClose).not.toHaveBeenCalled()
    expect(host.querySelector('[role="status"]')?.textContent).toBe('底图已应用，可继续检索定位或关闭弹窗。')
    host.querySelector('dialog')!.dispatchEvent(new Event('cancel'))
    expect(onClose).toHaveBeenCalledOnce()
  } finally {
    app.unmount()
    HTMLDialogElement.prototype.showModal = original
  }
})
