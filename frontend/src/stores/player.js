import { defineStore } from 'pinia'
import { ref } from 'vue'
import { playerApi } from '@/api'

export const usePlayerStore = defineStore('player', () => {
  const players = ref([])
  const loading = ref(false)
  // 目前這份清單是否含已移除的玩家（load(true) 之後為 true）
  const includeDeleted = ref(false)
  // 最後一次讀取失敗的訊息（空字串＝成功）；失敗時保留上一次的清單
  const loadError = ref('')

  async function load(withDeleted = includeDeleted.value) {
    loading.value = true
    includeDeleted.value = !!withDeleted
    const res = await playerApi.list(withDeleted)
    const data = res ? await res.json().catch(() => null) : null
    if (res?.ok && data?.success !== false) {
      players.value = data?.data || []
      loadError.value = ''
    } else {
      loadError.value = data?.message || '讀取玩家資料失敗。'
    }
    loading.value = false
  }

  function byId(id) {
    return players.value.find(p => p._id === id) || null
  }

  return { players, loading, includeDeleted, loadError, load, byId }
})
