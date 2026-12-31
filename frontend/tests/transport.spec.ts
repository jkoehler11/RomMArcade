import { afterEach, describe, expect, it, vi } from 'vitest'
import { routeToCommand, invokeRoute, TransportError } from '@/api/transport'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__
})

describe('Rust core transport mapping', () => {
  it('routes the flipped config and servers reads to their invoke commands', () => {
    expect(routeToCommand('GET', '/api/config')).toEqual({
      command: 'core_config_get',
      args: {},
    })
    expect(routeToCommand('GET', '/api/debug')).toEqual({
      command: 'core_debug',
      args: {},
    })
    expect(routeToCommand('GET', '/api/displays')).toEqual({
      command: 'core_displays',
      args: {},
    })
    expect(routeToCommand('GET', '/api/controllers')).toEqual({
      command: 'core_controllers',
      args: { fresh: false },
    })
    expect(routeToCommand('GET', '/api/controllers?fresh=1')).toEqual({
      command: 'core_controllers',
      args: { fresh: true },
    })
    expect(routeToCommand('POST', '/api/window/maximize', {})).toEqual({
      command: 'core_window_action',
      args: { action: 'maximize', body: {} },
    })
    expect(routeToCommand('POST', '/api/window/drag', { x: 1, y: 2 })).toEqual({
      command: 'core_window_action',
      args: { action: 'drag', body: { x: 1, y: 2 } },
    })
    expect(routeToCommand('POST', '/api/window/fullscreen', { fullscreen: null })).toEqual({
      command: 'core_window_fullscreen',
      args: { body: { fullscreen: null } },
    })
    expect(routeToCommand('GET', '/api/emulation/input?platform=3ds')).toEqual({
      command: 'core_emulation_input',
      args: { platform: '3ds' },
    })
    expect(routeToCommand('POST', '/api/emulation/input', { platform: '3ds' })).toEqual({
      command: 'core_emulation_prepare_input',
      args: { body: { platform: '3ds' } },
    })
    expect(routeToCommand('GET', '/api/music')).toEqual({
      command: 'core_music_home',
      args: { fresh: false },
    })
    expect(routeToCommand('GET', '/api/music?fresh=1')).toEqual({
      command: 'core_music_home',
      args: { fresh: true },
    })
    expect(
      routeToCommand(
        'GET',
        '/api/music/games?limit=200&order_by=value&platform_ids=1&platform_ids=2',
      ),
    ).toEqual({
      command: 'core_music_games',
      args: { params: { limit: '200', order_by: 'value', platform_ids: ['1', '2'] } },
    })
    expect(
      routeToCommand('GET', '/api/music/facets/platforms?limit=200&order_by=value'),
    ).toEqual({
      command: 'core_music_facets',
      args: { kind: 'platforms', params: { limit: '200', order_by: 'value' } },
    })
    expect(routeToCommand('GET', '/api/music/playlists')).toEqual({
      command: 'core_music_playlists',
      args: {},
    })
    expect(
      routeToCommand('POST', '/api/music/favorite', { rom_file_ids: [5], favorite: true }),
    ).toEqual({
      command: 'core_music_favorite',
      args: { body: { rom_file_ids: [5], favorite: true } },
    })
    expect(routeToCommand('GET', '/api/music/tracks?limit=5&platform_ids=1&platform_ids=2')).toEqual({
      command: 'core_music_tracks',
      args: { params: { limit: '5', platform_ids: ['1', '2'] } },
    })
    expect(routeToCommand('GET', '/api/music/favorites?limit=5')).toEqual({
      command: 'core_music_favorites',
      args: { params: { limit: '5' } },
    })
    expect(routeToCommand('GET', '/api/music/playlists/3/tracks?')).toEqual({
      command: 'core_music_playlist_tracks',
      args: { playlist: 3, params: {} },
    })
    expect(routeToCommand('GET', '/api/deeplink')).toEqual({
      command: 'core_deeplink_get',
      args: {},
    })
    expect(routeToCommand('POST', '/api/deeplink', { url: 'rommarcade://open?rom=7' })).toEqual({
      command: 'core_deeplink_push',
      args: { body: { url: 'rommarcade://open?rom=7' } },
    })
    expect(routeToCommand('GET', '/api/highscores/status')).toEqual({
      command: 'core_highscores_status',
      args: {},
    })
    expect(
      routeToCommand('POST', '/api/soundtracks/inspect', { file_name: 'a.mp3', content: 'YQ==' }),
    ).toEqual({
      command: 'core_soundtrack_inspect',
      args: { body: { file_name: 'a.mp3', content: 'YQ==' } },
    })
    expect(routeToCommand('GET', '/api/roms/10/soundtracks?fresh=1')).toEqual({
      command: 'core_rom_soundtracks',
      args: { rom: 10 },
    })
    expect(routeToCommand('POST', '/api/roms/10/soundtracks', { file_name: 'a.mp3' })).toEqual({
      command: 'core_rom_soundtrack_upload',
      args: { rom: 10, body: { file_name: 'a.mp3' } },
    })
    expect(routeToCommand('DELETE', '/api/roms/10/soundtracks/4')).toEqual({
      command: 'core_rom_soundtrack_delete',
      args: { rom: 10, file: 4 },
    })
    expect(routeToCommand('POST', '/api/roms/10/soundtracks/retag', { rename: true })).toEqual({
      command: 'core_rom_soundtracks_retag',
      args: { rom: 10, body: { rename: true } },
    })
    expect(routeToCommand('GET', '/api/roms?genre=RPG&genre=Puzzle&limit=10')).toEqual({
      command: 'core_roms',
      args: { query: [['genre', 'RPG'], ['genre', 'Puzzle'], ['limit', '10']] },
    })
    expect(routeToCommand('GET', '/api/genre-shelves?limit=6')).toEqual({
      command: 'core_genre_shelves',
      args: { query: [['limit', '6']] },
    })
    expect(routeToCommand('GET', '/api/collections/7/roms?sort=added&smart=1')).toEqual({
      command: 'core_collection_roms',
      args: { id: 7, query: [['sort', 'added'], ['smart', '1']] },
    })
    expect(routeToCommand('GET', '/api/collections/virtual/roms?id=abc&type=genre')).toEqual({
      command: 'core_virtual_collection_roms',
      args: { query: [['id', 'abc'], ['type', 'genre']] },
    })
    expect(routeToCommand('POST', '/api/library/refresh')).toEqual({
      command: 'core_library_refresh',
      args: {},
    })
    expect(routeToCommand('GET', '/api/library/read')).toEqual({ command: 'core_library_read', args: {} })
    expect(routeToCommand('GET', '/api/library/progress')).toEqual({ command: 'core_library_progress', args: {} })
    expect(routeToCommand('GET', '/api/update')).toEqual({ command: 'core_update_get', args: {} })
    expect(routeToCommand('POST', '/api/update/check', { force: false })).toEqual({
      command: 'core_update_check',
      args: { body: { force: false } },
    })
    expect(routeToCommand('POST', '/api/update/install', {})).toEqual({
      command: 'core_update_install',
      args: {},
    })
    expect(routeToCommand('POST', '/api/update/dismiss', { version: '1.2' })).toEqual({
      command: 'core_update_dismiss',
      args: { version: '1.2' },
    })
    expect(routeToCommand('GET', '/api/player')).toEqual({ command: 'core_player_get', args: {} })
    expect(routeToCommand('POST', '/api/player', { playing: true })).toEqual({
      command: 'core_player_update',
      args: { body: { playing: true } },
    })
    expect(routeToCommand('GET', '/api/player/command')).toEqual({
      command: 'core_player_command',
      args: {},
    })
    expect(routeToCommand('GET', '/api/music/stream/5')).toBeNull()
    expect(routeToCommand('GET', '/api/roms/180/similar')).toEqual({
      command: 'core_rom_similar',
      args: { rom: 180 },
    })
    expect(routeToCommand('GET', '/api/roms/180/similar?fresh=1')).toEqual({
      command: 'core_rom_similar',
      args: { rom: 180, fresh: true },
    })
    expect(routeToCommand('GET', '/api/firmware/180')).toEqual({
      command: 'core_firmware',
      args: { platform: 180 },
    })
    expect(routeToCommand('POST', '/api/firmware/7/delete', {})).toEqual({
      command: 'core_firmware_delete',
      args: { firmware: 7 },
    })
    expect(
      routeToCommand('POST', '/api/firmware/upload', { platform_id: 180, file_name: 'b.bin' }),
    ).toEqual({
      command: 'core_firmware_upload',
      args: { body: { platform_id: 180, file_name: 'b.bin' } },
    })
    expect(routeToCommand('GET', '/api/roms/180/media')).toEqual({
      command: 'core_rom_media',
      args: { rom: 180 },
    })
    expect(routeToCommand('GET', '/api/roms/180/media?fresh=1')).toEqual({
      command: 'core_rom_media',
      args: { rom: 180, fresh: true },
    })
    expect(routeToCommand('POST', '/api/roms/180/rescan', {})).toEqual({
      command: 'core_rom_rescan',
      args: { rom: 180 },
    })
    expect(routeToCommand('DELETE', '/api/roms/180/files/31')).toEqual({
      command: 'core_rom_file_delete',
      args: { rom: 180, file: 31 },
    })
    expect(
      routeToCommand('POST', '/api/roms/180/media/manual/upload', { file_name: 'm.pdf' }),
    ).toEqual({
      command: 'core_rom_doc_upload',
      args: { rom: 180, category: 'manual', body: { file_name: 'm.pdf' } },
    })
    expect(
      routeToCommand('POST', '/api/roms/180/media/walkthrough/upload', { file_name: 'w.md' }),
    ).toEqual({
      command: 'core_rom_doc_upload',
      args: { rom: 180, category: 'walkthrough', body: { file_name: 'w.md' } },
    })
    expect(
      routeToCommand('POST', '/api/roms/180/media/walkthrough/gamefaqs', { url: 'https://x' }),
    ).toEqual({
      command: 'core_rom_gamefaqs',
      args: { rom: 180, body: { url: 'https://x' } },
    })
    expect(
      routeToCommand('POST', '/api/roms/180/media/doc/delete', { category: 'manual', file_id: 4 }),
    ).toEqual({
      command: 'core_rom_doc_delete',
      args: { rom: 180, body: { category: 'manual', file_id: 4 } },
    })
    expect(routeToCommand('POST', '/api/roms/180/media/manual/redownload', {})).toEqual({
      command: 'core_rom_manual_redownload',
      args: { rom: 180 },
    })
    expect(routeToCommand('DELETE', '/api/media/180/manual')).toEqual({
      command: 'core_rom_manual_delete',
      args: { rom: 180 },
    })
    expect(
      routeToCommand('POST', '/api/roms/180/media/screenshot/upload', { file_name: 's.png' }),
    ).toEqual({
      command: 'core_rom_screenshot_upload',
      args: { rom: 180, body: { file_name: 's.png' } },
    })
    expect(routeToCommand('DELETE', '/api/roms/180/media/screenshot/44')).toEqual({
      command: 'core_rom_screenshot_delete',
      args: { rom: 180, screenshot: 44 },
    })
    expect(routeToCommand('GET', '/api/media/180/manual')).toBeNull()
    expect(routeToCommand('GET', '/api/media/180/doc/4')).toBeNull()
    expect(routeToCommand('GET', '/api/log?lines=500')).toEqual({
      command: 'core_log_tail',
      args: { lines: 500 },
    })
    expect(routeToCommand('GET', '/api/favorites?fresh=1')).toEqual({
      command: 'core_favorites',
      args: { fresh: true },
    })
    expect(routeToCommand('POST', '/api/roms/404/favorite', { favorite: false })).toEqual({
      command: 'core_set_favorite',
      args: { rom: 404, body: { favorite: false } },
    })
    expect(routeToCommand('GET', '/api/collections?fresh=1')).toEqual({
      command: 'core_collections',
      args: { fresh: true },
    })
    expect(routeToCommand('POST', '/api/collections', { name: 'Racers', rom_ids: [404] })).toEqual({
      command: 'core_collection_create',
      args: { body: { name: 'Racers', rom_ids: [404] } },
    })
    expect(routeToCommand('GET', '/api/collections/virtual?type=genre')).toEqual({
      command: 'core_virtual_collections',
      args: { kind: 'genre' },
    })
    expect(routeToCommand('GET', '/api/collections/4')).toEqual({
      command: 'core_collection_get',
      args: { id: 4 },
    })
    expect(routeToCommand('PUT', '/api/collections/4', { name: 'Racers' })).toEqual({
      command: 'core_collection_update',
      args: { id: 4, body: { name: 'Racers' } },
    })
    expect(routeToCommand('DELETE', '/api/collections/4')).toEqual({
      command: 'core_collection_delete',
      args: { id: 4 },
    })
    expect(routeToCommand('POST', '/api/collections/4/roms', { rom_ids: [404] })).toEqual({
      command: 'core_collection_roms_add',
      args: { id: 4, body: { rom_ids: [404] } },
    })
    expect(routeToCommand('DELETE', '/api/collections/4/roms', { rom_ids: [404] })).toEqual({
      command: 'core_collection_roms_remove',
      args: { id: 4, body: { rom_ids: [404] } },
    })
    expect(routeToCommand('GET', '/api/collections/4/cover?smart=0')).toBeNull()
    expect(routeToCommand('GET', '/api/play-next?fresh=1')).toEqual({
      command: 'core_play_next',
      args: { fresh: true },
    })
    expect(routeToCommand('POST', '/api/roms/404/play-next', { queued: false })).toEqual({
      command: 'core_set_play_next',
      args: { rom: 404, body: { queued: false } },
    })
    expect(routeToCommand('GET', '/api/emulation/emulators?platform=psx')).toEqual({
      command: 'core_emulation_emulators',
      args: { platform: 'psx' },
    })
    expect(routeToCommand('GET', '/api/emulation/bios?platform=psx&emulator=duckstation')).toEqual({
      command: 'core_emulation_bios',
      args: { platform: 'psx', emulator: 'duckstation' },
    })
    expect(routeToCommand('GET', '/api/emulation/saves?platform=psx&checksum=1')).toEqual({
      command: 'core_emulation_saves',
      args: { platform: 'psx', emulator: '', checksum: true, include_missing: false },
    })
    expect(routeToCommand('GET', '/api/emulation/configs?platform=psx&limit=10')).toEqual({
      command: 'core_emulation_configs',
      args: { args: { platform: 'psx', limit: '10' } },
    })
    const emulation: Array<[string, string, string, Record<string, unknown>]> = [
      ['GET', 'configs/retroarch-steamdeck', 'config', { slug: 'retroarch-steamdeck' }],
      ['GET', 'platform/psx', 'platform', { platform: 'psx' }],
      ['GET', 'cores?platform=nes', 'cores', { platform: 'nes', emulator: '' }],
      ['GET', 'jobs', 'jobs', { limit: 25 }],
      ['GET', 'jobs?limit=5', 'jobs', { limit: 5 }],
      ['GET', 'jobs/job_1a', 'job', { id: 'job_1a' }],
      ['GET', 'updates', 'updates', { force: false }],
      ['GET', 'updates?force=1', 'updates', { force: true }],
      ['POST', 'updates/check', 'updates_check', {}],
      ['GET', 'cheevos', 'cheevos', {}],
    ]
    for (const [method, path, command, args] of emulation) {
      expect(routeToCommand(method, `/api/emulation/${path}`)).toEqual({
        command: `core_emulation_${command}`,
        args,
      })
    }
    const body = { emulator: 'duckstation' }
    expect(routeToCommand('POST', '/api/emulation/platform/psx/emulator', body)).toEqual({
      command: 'core_emulation_choose_emulator',
      args: { platform: 'psx', body },
    })
    for (const [path, command] of [
      ['install', 'install'],
      ['uninstall', 'uninstall'],
      ['update', 'update'],
      ['cores/install', 'core_install'],
      ['cores/uninstall', 'core_uninstall'],
      ['cheevos/login', 'cheevos_login'],
      ['cheevos/logout', 'cheevos_logout'],
    ]) {
      expect(routeToCommand('POST', `/api/emulation/${path}`, body)).toEqual({
        command: `core_emulation_${command}`,
        args: { body },
      })
    }
    expect(routeToCommand('GET', '/api/emulation/install')).toBeNull()
    expect(routeToCommand('GET', '/api/roms/by-igdb/1234')).toEqual({
      command: 'core_rom_by_igdb',
      args: { igdb: 1234 },
    })
    expect(routeToCommand('GET', '/api/tasks/scan')).toEqual({
      command: 'core_task',
      args: { id: 'scan' },
    })
    expect(routeToCommand('GET', '/api/tasks/t-42')).toEqual({
      command: 'core_task',
      args: { id: 't-42' },
    })
    expect(routeToCommand('GET', '/api/platforms/supported')).toEqual({
      command: 'core_supported_platforms',
      args: {},
    })
    expect(routeToCommand('GET', '/api/installs')).toEqual({
      command: 'core_installs',
      args: {},
    })
    expect(routeToCommand('POST', '/api/installs/repair')).toEqual({
      command: 'core_installs_repair',
      args: {},
    })
    expect(routeToCommand('GET', '/api/roms/404/playtime')).toEqual({
      command: 'core_rom_playtime',
      args: { rom: 404 },
    })
    expect(routeToCommand('POST', '/api/roms/404/playtime/reset', {})).toEqual({
      command: 'core_rom_playtime_reset',
      args: { rom: 404 },
    })
    expect(routeToCommand('GET', '/api/genres?platform=snes&platform=nes')).toEqual({
      command: 'core_genres',
      args: { query: [['platform', 'snes'], ['platform', 'nes']] },
    })
    expect(routeToCommand('GET', '/api/history')).toEqual({
      command: 'core_history',
      args: {},
    })
    expect(routeToCommand('GET', '/api/roms/404/achievements?fresh=1')).toEqual({
      command: 'core_rom_achievements',
      args: { rom: 404, fresh: true },
    })
    expect(routeToCommand('GET', '/api/achievements')).toEqual({
      command: 'core_achievements',
      args: { fresh: false },
    })
    expect(routeToCommand('GET', '/api/roms/404/notes')).toEqual({
      command: 'core_rom_notes',
      args: { rom: 404, fresh: false },
    })
    expect(routeToCommand('GET', '/api/roms/404/notes?fresh=1')).toEqual({
      command: 'core_rom_notes',
      args: { rom: 404, fresh: true },
    })
    expect(routeToCommand('POST', '/api/roms/404/notes', { title: 'New' })).toEqual({
      command: 'core_rom_note_save',
      args: { rom: 404, body: { title: 'New' } },
    })
    expect(routeToCommand('PUT', '/api/roms/404/notes/7', { title: 'Edit' })).toEqual({
      command: 'core_rom_note_save',
      args: { rom: 404, note: 7, body: { title: 'Edit' } },
    })
    expect(routeToCommand('DELETE', '/api/roms/404/notes/7')).toEqual({
      command: 'core_rom_note_delete',
      args: { rom: 404, note: 7 },
    })
    expect(routeToCommand('GET', '/api/config?fresh=1')).toEqual({
      command: 'core_config_get',
      args: { fresh: true },
    })
    expect(routeToCommand('POST', '/api/config/test', { url: 'http://x' })).toEqual({
      command: 'core_config_test',
      args: { body: { url: 'http://x' } },
    })
    expect(routeToCommand('GET', '/api/servers')).toEqual({
      command: 'core_servers_list',
      args: {},
    })
    expect(routeToCommand('POST', '/api/servers', { url: 'http://x', name: 'NAS' })).toEqual({
      command: 'core_servers_add',
      args: { body: { url: 'http://x', name: 'NAS' } },
    })
    expect(routeToCommand('DELETE', '/api/servers/srv_1')).toEqual({
      command: 'core_servers_remove',
      args: { id: 'srv_1' },
    })
    expect(routeToCommand('POST', '/api/servers/srv-1/activate')).toEqual({
      command: 'core_servers_activate',
      args: { id: 'srv-1' },
    })
    expect(routeToCommand('POST', '/api/link/open')).toEqual({ command: 'core_link_open', args: { manage: false } })
    expect(routeToCommand('POST', '/api/link/open', { manage: true })).toEqual({ command: 'core_link_open', args: { manage: true } })
    expect(routeToCommand('GET', '/api/requests')).toEqual({ command: 'core_requests', args: {} })
    expect(routeToCommand('POST', '/api/theme-store/dusk')).toEqual({ command: 'core_theme_install', args: { id: 'dusk' } })
    expect(routeToCommand('DELETE', '/api/theme-store/dusk')).toEqual({ command: 'core_theme_remove', args: { id: 'dusk' } })
    expect(routeToCommand('POST', '/api/page-settings', { settings: { 'rommarcade.sort': null } }))
      .toEqual({ command: 'core_page_settings_save', args: { settings: { 'rommarcade.sort': null } } })
    expect(routeToCommand('GET', '/api/screenscraper')).toEqual({ command: 'core_screenscraper', args: {} })
    expect(routeToCommand('GET', '/api/phones')).toEqual({ command: 'core_phones', args: {} })
    expect(routeToCommand('DELETE', '/api/phones/a%20b')).toEqual({ command: 'core_phone_forget', args: { id: 'a b' } })
    expect(routeToCommand('POST', '/api/arcades/manage', { id: 'x' })).toEqual({ command: 'core_arcade_manage', args: { body: { id: 'x' } } })
    expect(routeToCommand('GET', '/api/link')).toEqual({ command: 'core_link_status', args: {} })
    expect(routeToCommand('POST', '/api/link/close')).toEqual({ command: 'core_link_close', args: {} })
    expect(routeToCommand('POST', '/api/config/pair/start', { url: 'http://x' })).toEqual({
      command: 'core_pair_start',
      args: { body: { url: 'http://x' } },
    })
    expect(routeToCommand('POST', '/api/config/pair/poll', { device_code: 'abc' })).toEqual({
      command: 'core_pair_poll',
      args: { body: { device_code: 'abc' } },
    })
    expect(routeToCommand('GET', '/api/emulation')).toEqual({
      command: 'core_emulation_status',
      args: {},
    })
    expect(routeToCommand('GET', '/api/emulation/layout')).toEqual({
      command: 'core_emulation_layout',
      args: {},
    })
    expect(routeToCommand('PUT', '/api/emulation/layout', { preset: 'portable' })).toEqual({
      command: 'core_emulation_layout_set',
      args: { body: { preset: 'portable' } },
    })
    expect(
      routeToCommand(
        'GET',
        '/api/emulation/launch-plan?platform=ngc&rom_path=%2Fgames%2Fx.iso&emulator=dolphin&core=abc',
      ),
    ).toEqual({
      command: 'core_emulation_launch_plan',
      args: {
        args: {
          platform: 'ngc',
          rom_path: '/games/x.iso',
          emulator: 'dolphin',
          core: 'abc',
        },
      },
    })
  })

  it('routes the lock family under both names', () => {
    for (const family of ['/api/kiosk', '/api/lock']) {
      expect(routeToCommand('GET', family)).toEqual({ command: 'core_lock_status', args: {} })
      expect(routeToCommand('POST', `${family}/lock`, {})).toEqual({
        command: 'core_lock_relock',
        args: {},
      })
      for (const action of ['unlock', 'enable', 'disable']) {
        expect(routeToCommand('POST', `${family}/${action}`, { pin: '4821' })).toEqual({
          command: `core_lock_${action}`,
          args: { body: { pin: '4821' } },
        })
      }
      expect(routeToCommand('POST', `${family}/pin`, { current: '1', pin: '2' })).toEqual({
        command: 'core_lock_set_pin',
        args: { body: { current: '1', pin: '2' } },
      })
    }
    expect(routeToCommand('GET', '/api/locks')).toBeNull()
    expect(routeToCommand('GET', '/api/kiosk/unlock')).toBeNull()
  })

  it('routes platforms, the library layout and a game page', () => {
    for (const [method, path, command, args] of [
      ['GET', '/api/platforms', 'core_platforms', {}],
      ['GET', '/api/platforms?all=1', 'core_platforms_all', {}],
      ['GET', '/api/library', 'core_library', {}],
      ['GET', '/api/roms/7', 'core_rom', { rom: 7 }],
      [
        'GET',
        '/api/platforms/my%20nes/upload?name=A%20%26%20B.nes&size=12',
        'core_upload_check',
        { platform: 'my nes', name: 'A & B.nes', size: 12 },
      ],
    ] as const) {
      expect(routeToCommand(method, path)).toEqual({ command, args })
    }
    const body = { fs_slug: 'nes' }
    expect(routeToCommand('POST', '/api/platforms', body)).toEqual({
      command: 'core_platform_add',
      args: { body },
    })
    expect(routeToCommand('POST', '/api/library', body)).toEqual({
      command: 'core_library_save',
      args: { body },
    })
    // The bytes themselves go by plain HTTP.
    expect(routeToCommand('POST', '/api/platforms/nes/upload?name=a.nes')).toBeNull()
  })

  it('maps search, the settings save and the local BIOS files onto Rust', () => {
    expect(routeToCommand('GET', '/api/search?q=a%20b&types=game&types=save')).toEqual({
      command: 'core_search',
      args: { query: [['q', 'a b'], ['types', 'game'], ['types', 'save']] },
    })
    expect(routeToCommand('GET', '/api/bios/local/4')).toEqual({
      command: 'core_bios_local',
      args: { platform: 4 },
    })
    const body = { platform_id: 4, name: 'a.bin' }
    for (const [method, path, command] of [
      ['PUT', '/api/config', 'core_config_save'],
      ['POST', '/api/bios/local/upload', 'core_bios_local_upload'],
      ['POST', '/api/bios/local/delete', 'core_bios_local_delete'],
      ['POST', '/api/bios/repair', 'core_bios_repair'],
    ] as const) {
      expect(routeToCommand(method, path, body)).toEqual({ command, args: { body } })
    }
  })

  it('maps installs and downloads onto Rust', () => {
    for (const [method, path, command, args] of [
      ['GET', '/api/pulse', 'core_pulse', {}],
      ['GET', '/api/downloads', 'core_downloads_list', {}],
      ['POST', '/api/downloads/clear', 'core_downloads_clear', {}],
      ['POST', '/api/downloads/j-0a1/cancel', 'core_downloads_cancel', { jobId: 'j-0a1' }],
      ['POST', '/api/installs/7/uninstall', 'core_uninstall', { rom: 7 }],
    ] as const) {
      expect(routeToCommand(method, path)).toEqual({ command, args })
    }
    const body = { rom_id: 7 }
    expect(routeToCommand('POST', '/api/install', body)).toEqual({
      command: 'core_install',
      args: { body },
    })
    expect(routeToCommand('POST', '/api/bios', body)).toEqual({
      command: 'core_bios_fetch',
      args: { body },
    })
  })

  it('routes the save and state panels', () => {
    for (const [method, path, command, args] of [
      ['GET', '/api/roms/7/saves', 'core_rom_saves', { rom: 7 }],
      [
        'GET',
        '/api/roms/7/saves/channels?channel=c1&cursor=9',
        'core_save_channels',
        { rom: 7, query: [['channel', 'c1'], ['cursor', '9']] },
      ],
      ['POST', '/api/roms/7/saves/slots', 'core_save_slot_create', { rom: 7, body: { slot: 'a' } }],
      ['POST', '/api/roms/7/states/clear', 'core_states_clear', { rom: 7 }],
      ['POST', '/api/roms/7/states/3/download', 'core_state_download', { rom: 7, state: 3 }],
      ['POST', '/api/saves/4/labels', 'core_save_change', { save: 4, action: 'labels', body: { slot: 'a' } }],
      ['POST', '/api/states/delete', 'core_assets_delete', { kind: 'states', body: { slot: 'a' } }],
    ] as const) {
      expect(routeToCommand(method, path, { slot: 'a' })).toEqual({ command, args })
    }
    // A file download is the browser's own.
    expect(routeToCommand('GET', '/api/saves/4/download')).toBeNull()
  })

  it('routes scores, patching and troubleshooting', () => {
    expect(routeToCommand('GET', '/api/roms/7/highscores?fresh=1')).toEqual({ command: 'core_rom_highscores', args: { rom: 7 } })
    expect(routeToCommand('GET', '/api/roms/7/troubleshoot')).toEqual({ command: 'core_rom_troubleshoot', args: { rom: 7 } })
    expect(routeToCommand('POST', '/api/roms/7/patch', { file_id: 1 }))
      .toEqual({ command: 'core_rom_patch', args: { rom: 7, body: { file_id: 1 } } })
  })

  it('routes the status', () => {
    expect(routeToCommand('GET', '/api/status')).toEqual({ command: 'core_status', args: { fresh: false } })
    expect(routeToCommand('GET', '/api/status?fresh=1')).toEqual({ command: 'core_status', args: { fresh: true } })
  })

  it('routes playing a game', () => {
    const body = { rom_id: 7, dry_run: false, allow_outdated: true, game_mode: true }
    expect(routeToCommand('POST', '/api/play', body)).toEqual({ command: 'core_play', args: { body } })
    expect(routeToCommand('POST', '/api/play/stop', {})).toEqual({ command: 'core_play_stop', args: {} })
    expect(routeToCommand('GET', '/api/game-session')).toEqual({ command: 'core_game_session', args: {} })
    expect(routeToCommand('POST', '/api/roms/7/states/3/play'))
      .toEqual({ command: 'core_state_play', args: { rom: 7, state: 3 } })
  })

  it('leaves every not-yet-flipped route on HTTP', () => {
    for (const [method, path] of [
      ['GET', '/api/servers/srv_1'],
      ['GET', '/api/cover/1'],
    ]) {
      expect(routeToCommand(method, path)).toBeNull()
    }
  })

  it('reports handled=false outside Tauri so fetch serves the request', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ config: {}, status: {} }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }))
    vi.stubGlobal('fetch', fetchMock)
    const { api } = await import('@/api/client')
    const result = await api.config()
    expect(result).toEqual({ config: {}, status: {} })
    expect(fetchMock).toHaveBeenCalled()
    expect(await invokeRoute('GET', '/api/config')).toEqual({ handled: false })
  })

  it('maps an invoke refusal into a status-carrying TransportError', async () => {
    ;(window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {}
    vi.doMock('@tauri-apps/api/core', () => ({
      invoke: vi.fn(async () => {
        throw { status: 400, error: 'A server URL is required.' }
      }),
    }))
    await expect(invokeRoute('POST', '/api/config/test', {})).rejects.toMatchObject({
      name: TransportError.name,
      status: 400,
      message: 'A server URL is required.',
    })
  })
})
