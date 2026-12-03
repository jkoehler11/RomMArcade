import { describe, expect, it } from 'vitest'
import {
  saveArtifactDate,
  saveArtifactEmulator,
  saveArtifactName,
  saveArtifactSize,
} from '@/lib/saveArtifact'

describe('save artefact fields', () => {
  it('names a Ryujinx switch save by filename, not the missing name field', () => {
    const row = {
      filename: '01004D300C5AE000',
      emulator_name: 'Ryujinx',
      size_bytes: 3153920,
      mtime: '2026-11-30T16:10:16Z',
    }
    expect(saveArtifactName(row)).toBe('01004D300C5AE000')
    expect(saveArtifactEmulator(row)).toBe('Ryujinx')
    expect(saveArtifactSize(row)).toBe(3153920)
    expect(saveArtifactDate(row)).toBe('Nov 30, 2026')
  })

  it('falls back to the RomM save field names', () => {
    const row = { name: 'Zelda.srm', emulator: 'RetroArch', size: 8192, updated_at: '2026-12-01T12:00:00Z' }
    expect(saveArtifactName(row)).toBe('Zelda.srm')
    expect(saveArtifactEmulator(row)).toBe('RetroArch')
    expect(saveArtifactSize(row)).toBe(8192)
    expect(saveArtifactDate(row)).toBe('Dec 1, 2026')
  })

  it('says the date is unknown instead of leaving the description blank', () => {
    expect(saveArtifactDate({ filename: 'save.bin' })).toBe('Date unknown')
    expect(saveArtifactName({ id: 'sv1' })).toBe('Save')
  })
})
