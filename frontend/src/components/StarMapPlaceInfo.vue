<!-- 星圖左下角的補充內容（StarMap3D 的 #info）：設施、這裡挖得到的礦物（按了 pick 那種礦物的 key） -->
<template>
  <div v-if="facilities.length || minerals.length" class="smpi">
    <div v-if="facilities.length" class="smpi__sub">{{ facilities.join('、') }}</div>
    <template v-if="minerals.length">
      <div class="smpi__sub">挖得到的礦物</div>
      <div class="smpi__list">
        <button v-for="m in minerals" :key="m.key" type="button" class="btn btn-sm btn-info py-0" @click="$emit('pick', m.key)">{{ m.label }}</button>
      </div>
    </template>
  </div>
</template>

<script setup>
defineProps({
  facilities: { type: Array, default: () => [] },
  /** [{ key, label }] */
  minerals: { type: Array, default: () => [] },
})
defineEmits(['pick'])
</script>

<style scoped>
.smpi { margin-top: .35rem; }
.smpi__sub { color: #9fb0cc; font-size: var(--sf-fs-xs); }
.smpi__list { display: flex; flex-wrap: wrap; gap: .25rem; max-height: 7rem; overflow-y: auto; margin-top: .2rem; }
@media (max-width: 767.98px) { .smpi__list { max-height: 3.6rem; } }
</style>
