// 自己關注的任務、藍圖（/player/follows）。kind：mission／blueprint
import { createSavedList } from './savedList'

export const follows = createSavedList({
  url: '/player/follows', addText: '關注', removeText: '取消關注',
  shortText: '關注', addedText: '已關注', icon: 'bi-heart', addedIcon: 'bi-heart-fill',
})
