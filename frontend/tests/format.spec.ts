import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  fmtBytes,
  fmtMinutes,
  fmtPlaytime,
  fmtPlaytimeWords,
  fmtSpeed,
  hostOf,
  initials,
  installLabel,
  plural,
  sinceLabel,
  timeAgo,
  versionLine,
} from '@/lib/format'

describe('fmtBytes', () => {
  it('stays in bytes below a kilobyte', () => {
    expect(fmtBytes(0)).toBe('0 B')
    expect(fmtBytes(1023)).toBe('1023 B')
  })

  it('rounds once the unit is large enough to matter', () => {
    expect(fmtBytes(1024)).toBe('1 KB')
    expect(fmtBytes(1536)).toBe('1.5 KB')
    expect(fmtBytes(155_329_536)).toBe('148 MB')
    expect(fmtBytes(5 * 1024 ** 3)).toBe('5 GB')
  })

  it('treats null as zero rather than NaN', () => {
    expect(fmtBytes(null)).toBe('0 B')
    expect(fmtBytes(undefined)).toBe('0 B')
  })
})

describe('installLabel', () => {
  it('names the phase and never invents progress', () => {
    expect(installLabel(null)).toBe('Installing')
    expect(installLabel({ status: 'queued' })).toBe('Queued')
    expect(installLabel({ status: 'extracting', progress: 1 })).toBe('Extracting')
    expect(installLabel({ status: 'downloading', progress: 0.42 })).toBe('Installing 42%')
    expect(installLabel({ status: 'downloading', progress: 0 })).toBe('Installing')
  })

  it('clamps a progress value the service should not send', () => {
    expect(installLabel({ status: 'downloading', progress: 2 })).toBe('Installing 100%')
    expect(installLabel({ status: 'downloading', progress: -1 })).toBe('Installing')
  })
})

describe('time formatting', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-12-02T18:00:00Z'))
  })
  afterEach(() => vi.useRealTimers())

  it('describes recent moments without a clock', () => {
    expect(timeAgo(new Date('2026-12-02T17:59:40Z').toISOString())).toBe('just now')
    expect(timeAgo(new Date('2026-12-02T17:48:00Z').toISOString())).toBe('12m ago')
    expect(timeAgo(new Date('2026-12-02T14:00:00Z').toISOString())).toBe('4h ago')
    expect(timeAgo(null)).toBe('')
    expect(timeAgo('not a date')).toBe('')
  })

  it('spells out the age in sinceLabel', () => {
    expect(sinceLabel(new Date('2026-12-02T17:59:30Z').toISOString())).toBe('just now')
    expect(sinceLabel(new Date('2026-12-02T17:30:00Z').toISOString())).toBe('30 minutes ago')
    expect(sinceLabel(new Date('2026-12-02T16:00:00Z').toISOString())).toBe('2 hours ago')
    expect(sinceLabel(new Date('2026-11-30T18:00:00Z').toISOString())).toBe('2 days ago')
    expect(sinceLabel('nonsense')).toBe('recently')
  })
})

describe('play time and plurals', () => {
  it('formats play time as hours and minutes', () => {
    expect(fmtPlaytime(0)).toBe('—')
    expect(fmtPlaytime(59)).toBe('1m')
    expect(fmtPlaytime(3600)).toBe('1h 00m')
    expect(fmtPlaytime(12 * 3600 + 4 * 60)).toBe('12h 04m')
  })

  it('formats soundtrack duration compactly', () => {
    expect(fmtMinutes(0)).toBe('0m')
    expect(fmtMinutes(90)).toBe('2m')
    expect(fmtMinutes(3600)).toBe('1h 0m')
  })

  it('formats play time in words for the play-time card', () => {
    expect(fmtPlaytimeWords(0)).toBe('0 min')
    expect(fmtPlaytimeWords(125)).toBe('2 min')
    expect(fmtPlaytimeWords(3600)).toBe('1 hr')
    expect(fmtPlaytimeWords(3600 + 5 * 60)).toBe('1 hr 5 min')
    expect(fmtPlaytimeWords(12 * 3600 + 4 * 60)).toBe('12 hrs 4 min')
  })

  it('pluralises with an explicit form when English is irregular', () => {
    expect(plural(1, 'game')).toBe('1 game')
    expect(plural(2, 'game')).toBe('2 games')
    expect(plural(2, 'copy', 'copies')).toBe('2 copies')
  })

  it('formats speed only when there is one', () => {
    expect(fmtSpeed(0)).toBe('')
    expect(fmtSpeed(1024)).toBe('1 KB/s')
  })
})

describe('version line', () => {
  it('puts the build stamp in parentheses only when there is one', () => {
    expect(versionLine('0.19.1', 'abc1234')).toBe('0.19.1 (abc1234)')
    expect(versionLine('0.19.1', '')).toBe('0.19.1')
    expect(versionLine('0.19.1', null)).toBe('0.19.1')
  })

  it('never prints empty parentheses, and falls back to a dash without a version', () => {
    expect(versionLine('0.19.1')).not.toContain('(')
    expect(versionLine('', 'abc1234')).toBe('—')
    expect(versionLine(undefined)).toBe('—')
  })
})

describe('small text helpers', () => {
  it('makes two-letter initials', () => {
    expect(initials('Paper Mario')).toBe('PM')
    expect(initials('  ')).toBe('?')
    expect(initials('Kirby')).toBe('K')
  })

  it('shows the host of a server URL and falls back to the raw text', () => {
    expect(hostOf('http://192.168.86.30:7676')).toBe('192.168.86.30:7676')
    expect(hostOf('not a url')).toBe('not a url')
  })
})
