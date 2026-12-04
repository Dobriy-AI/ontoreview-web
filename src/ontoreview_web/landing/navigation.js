const menuButton = document.querySelector('.menu-toggle')
const navigation = document.querySelector('#navigation')
const closeMenu = () => {
  menuButton.setAttribute('aria-expanded', 'false')
  menuButton.setAttribute('aria-label', 'Open navigation')
  navigation.classList.remove('open')
}
menuButton.addEventListener('click', () => {
  const open = menuButton.getAttribute('aria-expanded') !== 'true'
  menuButton.setAttribute('aria-expanded', String(open))
  menuButton.setAttribute('aria-label', open ? 'Close navigation' : 'Open navigation')
  navigation.classList.toggle('open', open)
})
navigation.querySelectorAll('a').forEach(link => link.addEventListener('click', closeMenu))
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && navigation.classList.contains('open')) {
    closeMenu()
    menuButton.focus()
  }
})
document.addEventListener('click', event => {
  if (!event.target.closest('.header')) closeMenu()
})
const header = document.querySelector('.header')
const updateHeader = () => header.classList.toggle('scrolled', window.scrollY > 10)
window.addEventListener('scroll', updateHeader, { passive: true })
updateHeader()

