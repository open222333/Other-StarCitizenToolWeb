<!--
  任務的獎勵藍圖膠囊（任務細節、解鎖任務視窗共用）：
    - registered（已登記 uuid 的 Set）有給才標狀態：已登記／未登記／預設可用
    - 未登記：膠囊裡有「登記」小按鈕（registerable）
    - 已登記：整顆膠囊是按鈕，點了到「艦長室 › 藍圖」的那一張（composables/useOpenMyBlueprint.js）；
      預設可用的不在自己的名冊裡，不能點
-->
<template>
  <button v-if="openable" type="button" class="sf-chip sf-chip--ok sf-chip--link" title="到艦長室查看"
    :aria-label="`到艦長室查看 ${name}`" @click.stop="openMyBlueprint(id)">
    <i class="bi bi-check-circle-fill me-1" aria-hidden="true"></i>{{ name }}
    <span class="sf-chip__state">{{ bpStateLabel(bp, registered) }}</span>
    <i class="bi bi-chevron-right ms-1" aria-hidden="true"></i>
  </button>
  <span v-else class="sf-chip" :class="registered ? (done ? 'sf-chip--ok' : 'sf-chip--todo') : ''">
    <i v-if="registered" class="bi me-1" :class="done ? 'bi-check-circle-fill' : 'bi-circle'" aria-hidden="true"></i>{{ name }}
    <span v-if="registered" class="sf-chip__state">{{ bpStateLabel(bp, registered) }}</span>
    <BlueprintRegisterButton v-if="registerable && !done" chip :uuid="id" :name="name" method="任務" @registered="$emit('registered')" />
  </span>
</template>

<script setup>
import { computed } from 'vue'
import BlueprintRegisterButton from '@/components/BlueprintRegisterButton.vue'
import { useOpenMyBlueprint } from '@/composables/useOpenMyBlueprint'
import { bpStateLabel, bpUuid, isBpRegistered } from '@/utils/missionBlueprints'

const props = defineProps({
  /** 獎勵池的一筆（blueprint_uuid 或 uuid、name、name_zh、is_available_by_default） */
  bp: { type: Object, required: true },
  /** 已登記的 uuid（Set）；null＝不標狀態 */
  registered: { type: Object, default: null },
  registerable: { type: Boolean, default: false },
})
defineEmits(['registered'])

const { canOpen, openMyBlueprint } = useOpenMyBlueprint()
const id = computed(() => bpUuid(props.bp))
const name = computed(() => props.bp.name_zh || props.bp.name)
const done = computed(() => !!props.registered && isBpRegistered(props.bp, props.registered))
const openable = computed(() => canOpen.value && !props.bp.is_available_by_default && !!props.registered?.has(id.value))
</script>
