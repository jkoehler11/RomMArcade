{
  // Big Picture themes
  const band = document.getElementById('big-picture')
  const shot = document.getElementById('shot')
  const show = (input) => {
    const name = input.nextElementSibling.textContent
    band.dataset.theme = input.value
    const own = input.value === 'default'
    shot.src = own ? 'img/bigpicture.webp' : `img/theme-${input.value}.webp`
    shot.alt = `Big Picture in the ${name} theme, showing the ${own ? 'Super ' : ''}Nintendo Entertainment System and its games`
  }
  band.addEventListener('change', (e) => show(e.target))
  // A reload can bring back an earlier choice.
  const picked = band.querySelector('input:checked')
  if (picked.value !== band.dataset.theme) show(picked)

  // Point out the visitor's own system. ARM Linux can't be told apart reliably.
  const ua = navigator.userAgent
  const os = /Android/.test(ua) ? 'android' : /iPhone|iPad/.test(ua) ? '' : /Windows/.test(ua) ? 'windows'
    : /Mac OS X/.test(ua) && navigator.maxTouchPoints < 2 ? 'mac' : /Linux/.test(ua) && !/aarch64|arm/.test(ua) ? 'linux' : ''
  const mine = os && document.querySelector(`[data-os="${os}"]`)
  if (mine) {
    mine.classList.add('mine')
    document.getElementById('get').textContent = `Download for ${mine.querySelector('b').textContent.replace(' preview', '')}`
  }

  // File names carry the version, so ask GitHub for the release marked Latest.
  // Until it answers, and if it doesn't, every link opens the release page.
  fetch('https://api.github.com/repos/jkoehler11/RomMArcade/releases/latest')
    .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
    .then((release) => {
      for (const link of document.querySelectorAll('[data-file]')) {
        const file = release.assets.find((a) => a.name.endsWith(link.dataset.file))
        if (file) link.href = file.browser_download_url
      }
      document.getElementById('ver').textContent = `Version ${release.tag_name.replace(/^v/, '')}, the newest one marked Latest.`
    })
    .catch(() => {})
}
