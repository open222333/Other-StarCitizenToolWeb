<!--
  艦船圖片（待辦 Y4）：排程「艦船圖片」從 RSI Ship Matrix 下載到本機的圖（src/ship_images.py），
  載具列表每筆帶 image：{ thumb, medium, credit, source_url }（VehicleMaster.with_type）。
  - 固定圖框比例（5:3），圖還沒載入不會讓版面跳動；lazy loading、瀏覽器快取（網址帶 ?v=checksum）
  - 沒有圖或載入失敗：顯示預設船形圖示
  - credit：大圖下面標版權與官方頁面按鈕（RSI Fankit 規範：標非官方、保留版權、附官方連結）
  用法：<ShipImage :image="v.image" size="thumb" :alt="v.name" />
-->
<template>
  <figure class="ship-img" :class="`ship-img--${size}`">
    <div class="ship-img__frame">
      <img v-if="src && !broken" :src="src" :alt="alt" loading="lazy" decoding="async" @error="broken = true">
      <i v-else class="bi bi-rocket ship-img__none" aria-hidden="true"></i>
    </div>
    <figcaption v-if="credit && src && !broken" class="ship-img__credit">
      <span>{{ image.credit }}</span>
      <a v-if="image.source_url" :href="image.source_url" target="_blank" rel="noopener noreferrer"
        class="btn btn-sm btn-primary"><i class="bi bi-box-arrow-up-right me-1"></i>RSI 官方頁面</a>
    </figcaption>
  </figure>
</template>

<script setup>
import { computed, ref, watch } from 'vue'

const props = defineProps({
  /** 載具的 image：{ thumb, medium, credit, source_url } 或 null */
  image: { type: Object, default: null },
  /** thumb＝列表縮圖／卡片；medium＝詳細資料的大圖（沒有大圖退回縮圖） */
  size: { type: String, default: 'thumb' },
  alt: { type: String, default: '' },
  /** 圖下面顯示版權與官方頁面按鈕 */
  credit: { type: Boolean, default: false },
})
const broken = ref(false)
const src = computed(() => props.image?.[props.size] || props.image?.thumb || '')
watch(src, () => { broken.value = false })
</script>

<style scoped>
.ship-img { margin: 0; min-width: 0; }
.ship-img__frame {
  position: relative; aspect-ratio: 5 / 3; overflow: hidden; border-radius: .4rem;
  background: var(--sf-panel-2, var(--bs-tertiary-bg)); border: 1px solid var(--sf-border, var(--bs-border-color));
  display: flex; align-items: center; justify-content: center;
}
.ship-img__frame img { width: 100%; height: 100%; object-fit: cover; display: block; }
.ship-img__none { font-size: 1.6rem; color: var(--sf-text-dim, var(--bs-secondary-color)); opacity: .6; }
.ship-img--thumb { width: 6rem; flex: none; }
.ship-img--thumb .ship-img__none { font-size: 1.25rem; }
.ship-img--card, .ship-img--medium { width: 100%; }
.ship-img--medium .ship-img__frame { max-height: 22rem; }
.ship-img__credit {
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: .4rem;
  margin-top: .35rem; font-size: var(--sf-fs-xs); color: var(--sf-text-muted, var(--bs-secondary-color));
}
</style>
