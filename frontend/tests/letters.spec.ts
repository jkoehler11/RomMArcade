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
  function mountGrid(grouping: 'none' | 'letter' | 'platform') {
    return mount(GameGrid, {
      props: {
        roms: [rom('Sonic'), rom('After Burner'), rom('1080 Snowboarding')],
        grouping,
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
    const wrapper = mountGrid('none')
    expect(wrapper.findAll('.letter-head')).toHaveLength(0)
    expect(wrapper.findAll('.card')).toHaveLength(3)
  })

  it('heads each letter with the letter and its count', () => {
    const wrapper = mountGrid('letter')
    expect(wrapper.findAll('.letter-head .letter-mark').map((head) => head.text()))
      .toEqual(['A', 'S', '#'])
    expect(wrapper.findAll('.letter-head .count')[0].text()).toBe('1 game')
    expect(wrapper.findAll('.card')).toHaveLength(3)
  })

  it('heads each platform with its name in list mode too, and links it', () => {
    const wrapper = mount(GameGrid, {
      props: {
        roms: [
          { id: 1, name: 'Sonic', platform_name: 'Genesis', platform_fs_slug: 'genesis' } as Rom,
          { id: 2, name: 'Pong', platform_name: 'Arcade' } as Rom,
          { id: 3, name: 'Mystery', platform_name: '' } as Rom,
        ],
        grouping: 'platform',
        mode: 'list',
        showPlay: false,
      },
      global: {
        stubs: {
          RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' },
          GameCard: { props: ['rom'], template: '<div class="card">{{ rom.name }}</div>' },
          GameRow: { props: ['rom'], template: '<div class="row">{{ rom.name }}</div>' },
        },
      },
    })
    expect(wrapper.findAll('.platform-head .platform-mark').map((head) => head.text()))
      .toEqual(['Genesis', 'Arcade', 'Other platforms'])
    // Only a heading that knows its slug links anywhere.
    expect(wrapper.findAll('.platform-head a.platform-mark').map((link) => link.attributes('href')))
      .toEqual(['/platform/genesis'])
    expect(wrapper.findAll('.row')).toHaveLength(3)
  })
})