// 用 ref 呼叫方法的跳出視窗（例如 StockWizard 的 openNew()、BlueprintQualityModal 的 open()），
// 改成「第一次呼叫才下載、才建立」，不放進主 chunk（待辦 E1 剩下的部分）。
//
//   const stock = useLazyComponent(() => import('@/components/StockWizard.vue'), ['openNew', 'openAdjust'])
//   const { component: StockWizard, mounted: stockWizardMounted, inst: stockWizardInst } = stock
//   <StockWizard v-if="stockWizardMounted" ref="stockWizardInst" … />
//   stock.proxy.openNew()      // 呼叫端照舊呼叫方法；第一次會等元件載好、掛上去再呼叫
//
// 建立之後就一直留著（v-if 不會再變回 false），跟原本常駐的行為一樣。
import { defineAsyncComponent, ref, watch } from 'vue'

export function useLazyComponent(loader, methods) {
  const mounted = ref(false)
  const inst = ref(null)
  const component = defineAsyncComponent(loader)

  function ready() {
    mounted.value = true
    if (inst.value) return Promise.resolve(inst.value)
    return new Promise((resolve) => {
      const stop = watch(inst, (v) => { if (v) { stop(); resolve(v) } })
    })
  }

  const proxy = Object.fromEntries(methods.map(name => [name, async (...args) => (await ready())[name]?.(...args)]))
  return { component, mounted, inst, proxy, ready }
}
