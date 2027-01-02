// 自己關注的項目（/player/follows）。kind：mission 任務／blueprint 藍圖／faction 勢力／wikelo 維克洛／mineral 礦物／commodity 商品
import { createSavedList } from './savedList'

export const follows = createSavedList({
  url: '/player/follows', addText: '關注', removeText: '取消關注',
  shortText: '關注', addedText: '已關注', onlyText: '只看關注', icon: 'bi-heart', addedIcon: 'bi-heart-fill',
})
