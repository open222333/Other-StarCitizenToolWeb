import assert from 'node:assert/strict'
import { armorSetOptions, typeMatches } from './typeFilter.js'

assert.equal(typeMatches([], 'A', 'x'), true)
assert.equal(typeMatches(['A'], 'A', 'x'), true)
assert.equal(typeMatches(['A/x'], 'A', 'x'), true)
assert.equal(typeMatches(['A/x'], 'A', 'y'), false)
assert.equal(typeMatches(['A/x'], 'A', null), false)

const opts = ['Helmet', 'Torso', 'Arms', 'Legs', 'Undersuit'].flatMap(p => ['Heavy', 'Light']
  .map(w => ({ value: `Char_Armor_${p}/${w}`, group: '個人護甲', groupIndex: 1 })))
const sets = armorSetOptions(opts, w => ({ Heavy: '重型', Light: '輕型' }[w]))
assert.deepEqual(sets.map(s => s.label), ['整套重型', '整套輕型'], '沒有中型的資料就不列')
assert.deepEqual(sets[0].members, ['Helmet', 'Torso', 'Arms', 'Legs'].map(p => `Char_Armor_${p}/Heavy`), '不含內襯衣')
assert.equal(sets[0].group, '個人護甲')
assert.deepEqual(armorSetOptions([{ value: 'WeaponGun' }]), [])
console.log('typeFilter ok')
