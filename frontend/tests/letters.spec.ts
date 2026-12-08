import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import type { Rom } from '@/api/types'
import { groupByLetter, letterOf } from '@/lib/letters'
import GameGrid from '@/components/rom/GameGrid.vue'

function rom(name: string, id = name.length): Rom {
  return { id, name }
}

describe('letterOf', () => {
  it('takes the first letter of the name, whatever its case', () => {
    expect(letterOf('Sonic the Hedgehog')).toBe('S')
    expect(letterOf('zaxxon')).toBe('Z')
  })

  it('strips an accent so the game keeps its Latin letter', () => {
    expect(letterOf('Émile')).toBe('E')
    expect(letterOf('  7 Blunders')).toBe('#')
  })

  it('files digits, symbols and non-Latin scripts under #', () => {
    expect(letterOf('1080 Snowboarding')).toBe('#')
    expect(letterOf('(Prototype) Metal Slug')).toBe('#')
    expect(letterOf('ゼルダの伝説')).toBe('#')
    expect(letterOf('')).toBe('#')
  })
})

describe('groupByLetter', () => {
  const roms = [rom('Sonic'), rom('After Burner'), rom('1080 Snowboarding'), rom('Axelay'), rom('Zaxxon')]

  it('sections a name-sorted list by letter, with # last', () => {
    const groups = groupByLetter(roms)
    expect(groups.map((group) => group.key)).toEqual(['A', 'S', 'Z', '#'])
    expect(groups[0].roms.map((item) => item.name)).toEqual(['After Burner', 'Axelay'])
  })

  it('keeps every game exactly once', () => {
    const seen = groupByLetter(roms).flatMap((group) => group.roms.map((item) => item.name))
    expect(seen.sort()).toEqual(roms.map((item) => item.name).sort())
  })

  it('has no sections for an empty list', () => {
    expect(groupByLetter([])).toEqual([])
  })
})

describe('GameGrid', () => {
  function mountGrid(grouped: boolean) {
    return mount(GameGrid, {
      props: {
        roms: [rom('Sonic'), rom('After Burner'), rom('1080 Snowboarding')],
        grouped,
        showPlay: false,
      },
      global: {
        stubs: {
          GameCard: { props: ['rom'], template: '<div class="card">{{ rom.name }}</div>' },
          GameRow: { props: ['rom'], template: '<div class="row">{{ rom.name }}</div>' },
        },
      },
    })
  }

  it('draws one flat grid unless it is asked to group', () => {
    const wrapper = mountGrid(false)
    expect(wrapper.findAll('.letter-head')).toHaveLength(0)
    expect(wrapper.findAll('.card')).toHaveLength(3)
  })

  it('heads each letter with the letter and its count', () => {
    const wrapper = mountGrid(true)
    expect(wrapper.findAll('.letter-head .letter-mark').map((head) => head.text()))
      .toEqual(['A', 'S', '#'])
    expect(wrapper.findAll('.letter-head .count')[0].text()).toBe('1 game')
    expect(wrapper.findAll('.card')).toHaveLength(3)
  })
})
