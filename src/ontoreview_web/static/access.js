const message = document.getElementById('access-message')
const reason = new URLSearchParams(location.search).get('reason')
if (reason === 'expired' || reason === 'busy') {
  message.hidden = false
  message.textContent = reason === 'expired'
    ? 'Your session has ended. Sign in again, or start a new guest workspace.'
    : 'Guest workspaces are busy right now. Please try again shortly, or sign in to use your account.'
}
try {
  if (location.hash) sessionStorage.setItem('ontoreview-return-hash', location.hash)
} catch { /* Navigation still works when browser storage is unavailable. */ }
fetch('/api/config').then(response => {
  if (!response.ok) throw new Error('Configuration unavailable')
  return response.json()
}).then(config => {
  const hours = config.guest_seconds / 3600
  document.getElementById('guest-duration').textContent = `${hours} ${hours === 1 ? 'hour' : 'hours'}`
  if (!config.login_configured) {
    document.getElementById('account-actions').hidden = true
    message.hidden = false
    message.textContent = 'Account sign-in is currently unavailable. You can still use OntoReview without an account.'
  }
}).catch(() => { /* Keep the native links and guest form available. */ })
document.getElementById('guest-form').addEventListener('submit', event => {
  const button = event.currentTarget.querySelector('button')
  button.disabled = true
  button.textContent = 'Opening your workspace…'
})
window.addEventListener('pageshow', () => {
  const button = document.querySelector('#guest-form button')
  button.disabled = false
  button.textContent = 'Continue without an account →'
})
