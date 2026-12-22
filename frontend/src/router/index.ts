import { pageScroll, scrollPageTo } from '@/lib/pageScroll'
import { createRouter, createWebHashHistory, type RouteLocationNormalizedLoaded, type RouteRecordRaw } from 'vue-router'

/**
 * Hash routing is deliberate: the service serves static files from a single
 * directory and the desktop webview may be pointed at a file-ish URL.  A hash
 * keeps `/kiosk` and `/api` free for the app's own server and makes every shelf
 * link work from a bookmark without a rewrite rule.
 */
const routes: RouteRecordRaw[] = [
  { path: '/', name: 'home', component: () => import('@/views/HomeView.vue'), meta: { nav: 'home' } },
  { path: '/library', name: 'library', component: () => import('@/views/LibraryView.vue'), meta: { nav: 'library' } },
  { path: '/platforms', name: 'platforms', component: () => import('@/views/PlatformsView.vue'), meta: { nav: 'platforms' } },
  { path: '/company/:name', name: 'company', component: () => import('@/views/CompanyView.vue'), meta: { nav: 'platforms' } },
  { path: '/platform/:slug', name: 'platform', component: () => import('@/views/PlatformView.vue'), meta: { nav: 'platforms' } },
  { path: '/installed', name: 'installed', component: () => import('@/views/InstalledView.vue'), meta: { nav: 'installed' } },
  { path: '/activities', name: 'activities', alias: '/downloads', component: () => import('@/views/ActivitiesView.vue'), meta: { nav: 'activities' } },
  { path: '/updates', name: 'updates', component: () => import('@/views/UpdatesView.vue'), meta: { nav: 'updates' } },
  { path: '/collections', name: 'collections', component: () => import('@/views/CollectionsView.vue'), meta: { nav: 'collections' } },
  { path: '/collection/:id', name: 'collection', component: () => import('@/views/CollectionView.vue'), meta: { nav: 'collections' } },
  { path: '/all/:kind', name: 'all', component: () => import('@/views/AllView.vue'), meta: { nav: 'library' } },
  { path: '/genre/:name', name: 'genre', component: () => import('@/views/GenreView.vue'), meta: { nav: 'library' } },
  { path: '/search/:query(.*)', name: 'search', component: () => import('@/views/SearchView.vue'), meta: { nav: 'library' } },
  { path: '/game/:id/:tab?/:sub?', name: 'game', component: () => import('@/views/GameView.vue'), meta: { nav: 'library' } },
  { path: '/jukebox', name: 'jukebox', component: () => import('@/views/JukeboxView.vue'), meta: { nav: 'jukebox' } },
  { path: '/emulators', name: 'emulators', component: () => import('@/views/EmulatorsView.vue'), meta: { nav: 'emulators' } },
  { path: '/achievements', name: 'achievements', component: () => import('@/views/AchievementsView.vue'), meta: { nav: 'achievements' } },
  { path: '/settings/:tab?', name: 'settings', component: () => import('@/views/SettingsView.vue'), meta: { nav: '' } },
  { path: '/link', name: 'link', component: () => import('@/views/LinkArcadeView.vue'), meta: { nav: '' } },
  { path: '/arcade/:id', name: 'arcade', component: () => import('@/views/ArcadeView.vue'), meta: { nav: '' } },
  { path: '/setup', name: 'setup', component: () => import('@/views/SetupView.vue'), meta: { nav: '' } },
  // Big Picture is a mode of this app (#267), not a second bundle: one lazy
  // route, rendered without the shell by App.vue.
  { path: '/bigpicture', name: 'bigpicture', component: () => import('@/views/BigPictureView.vue'), meta: { nav: '' } },
  { path: '/:pathMatch(.*)*', name: 'not-found', component: () => import('@/views/NotFoundView.vue'), meta: { nav: '' } },
]

/**
 * What makes a page a new page.  A game's tabs are one page: keyed by the full
 * path, every tab threw the whole page away and built it again from the top.
 */
export function pageKey(route: Pick<RouteLocationNormalizedLoaded, 'name' | 'params' | 'fullPath'>): string {
  return route.name === 'game' ? `/game/${String(route.params.id)}` : route.fullPath
}

const scrollPositions = new Map<string, number>()

export const router = createRouter({
  history: createWebHashHistory(),
  routes,
  // The page scrolls inside the shell, not the window the router knows about.
  scrollBehavior(to, from) {
    // The game page scrolls itself to its tab bar.
    if (to.name === 'game' && pageKey(to) === pageKey(from)) return false
    scrollPageTo(scrollPositions.get(to.fullPath) ?? 0)
    return false
  },
})

router.beforeEach((_to, from) => {
  if (from.fullPath) scrollPositions.set(from.fullPath, pageScroll())
})

router.afterEach((to) => {
  document.title = 'RomMArcade'
  void to
})

/**
 * Fetch every page's code while the app is idle.  It comes over the same few
 * connections as cover art, so a page first opened while a shelf of covers
 * loads would otherwise wait for them.
 */
export function preloadPages(): void {
  for (const route of routes) {
    if (typeof route.component === 'function') {
      void (route.component as () => Promise<unknown>)().catch(() => undefined)
    }
  }
}

export default router
