// 自己的願望清單：想買的物品、艦船、商品（/player/wishlist）。kind：item（物品、飛船組件）／vehicle（艦船）／commodity（商品、礦物）
import { createSavedList } from './savedList'

export const wishlist = createSavedList({
  url: '/player/wishlist', addText: '加入願望清單', removeText: '移出願望清單',
  shortText: '願望清單', addedText: '已在願望清單', onlyText: '只看願望清單', icon: 'bi-bookmark-plus', addedIcon: 'bi-star-fill',
})
