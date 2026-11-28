// A sidebar listbox with explicit selection, keyboard navigation and type-ahead.
export function createWorkspacePicker(root, onChange) {
  const trigger = root.querySelector('[aria-haspopup=listbox]')
  const value = root.querySelector('[data-picker-value], #workspace-value')
  const list = root.querySelector('[role=listbox]')
  let workspaces = []
  let selected = 0
  let search = ''
  let lastKey = 0

  function close(restoreFocus = false) {
    list.hidden = true
    trigger.setAttribute('aria-expanded', 'false')
    if (restoreFocus) trigger.focus()
  }
  function focus(index) {
    const option = list.children[index]
    option.focus({preventScroll: true})
    option.scrollIntoView({block: 'nearest'})
  }
  function open() {
    if (trigger.disabled) return
    search = ''
    list.hidden = false
    trigger.setAttribute('aria-expanded', 'true')
    focus(selected)
  }
  function choose(index) {
    const changed = selected !== index
    selected = index
    value.textContent = workspaces[index].name
    for (const [i, option] of [...list.children].entries()) {
      option.setAttribute('aria-selected', String(i === selected))
    }
    close(true)
    if (changed) onChange(workspaces[index])
  }

  trigger.addEventListener('click', () => list.hidden ? open() : close())
  trigger.addEventListener('keydown', event => {
    if (['ArrowDown', 'ArrowUp'].includes(event.key)) {
      event.preventDefault()
      open()
    }
  })
  list.addEventListener('keydown', event => {
    const index = [...list.children].indexOf(document.activeElement)
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      close(true)
    } else if (event.key === 'Tab') {
      // Return to the trigger before the browser advances to the next control.
      close(true)
    } else if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
      event.preventDefault()
      const target = event.key === 'Home' ? 0 : event.key === 'End' ? workspaces.length - 1 :
        (index + (event.key === 'ArrowDown' ? 1 : -1) + workspaces.length) % workspaces.length
      focus(target)
    } else if (event.key.length === 1 && event.key !== ' ' && !event.ctrlKey && !event.metaKey && !event.altKey) {
      event.preventDefault()
      const now = Date.now()
      search = (now - lastKey < 700 ? search : '') + event.key.toLocaleLowerCase()
      lastKey = now
      const match = workspaces.findIndex(workspace => workspace.name.toLocaleLowerCase().startsWith(search))
      if (match >= 0) focus(match)
    }
  })
  root.addEventListener('focusout', event => {
    if (!root.contains(event.relatedTarget)) close()
  })
  const outsideClick = event => {
    if (!root.contains(event.target)) close()
  }
  document.addEventListener('click', outsideClick)

  return {
    close,
    destroy() { document.removeEventListener('click', outsideClick) },
    setOptions(items, selectedId) {
      close()
      workspaces = items
      selected = Math.max(0, items.findIndex(item => item.id === selectedId))
      trigger.disabled = !items.length
      value.textContent = items[selected]?.name ?? 'No options available'
      list.replaceChildren(...items.map((workspace, index) => {
        const option = document.createElement('button')
        option.type = 'button'
        option.tabIndex = -1
        option.setAttribute('role', 'option')
        option.setAttribute('aria-label', workspace.name)
        option.setAttribute('aria-selected', String(index === selected))
        option.textContent = workspace.name
        option.addEventListener('click', () => choose(index))
        return option
      }))
    }
  }
}
