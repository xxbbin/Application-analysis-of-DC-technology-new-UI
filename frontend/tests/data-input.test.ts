import { createApp, nextTick } from 'vue'
import { expect, it, vi } from 'vitest'
import { api } from '../src/api'
import { defaultBasemap } from '../src/basemap'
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
    spec: {} as Spec, registrationMode: 'free-transform', basemap: defaultBasemap,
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
