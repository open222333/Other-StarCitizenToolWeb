<!-- 艦船卡片的排版（VehicleCard.vue）：手機一列 1～2 張、寬螢幕自動多欄 -->
<template>
  <div class="vc-grid"><slot /></div>
</template>

<style scoped>
.vc-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(17rem, 1fr)); gap: .75rem; }
@media (max-width: 575.98px) {
  .vc-grid { grid-template-columns: repeat(auto-fill, minmax(10rem, 1fr)); gap: .5rem; }
}
</style>
