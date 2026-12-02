// DigiCafe — the only JavaScript the server-rendered frontend uses. Every page works without
// it; this file only smooths the edges a full page load leaves behind.

// 1. Dialog buttons use the native `commandfor` / `command` attributes (Invoker Commands).
//    For browsers that don't support them yet, wire the same buttons up by hand.
if (!('commandForElement' in HTMLButtonElement.prototype)) {
  document.addEventListener('click', (event) => {
    const button = event.target.closest('button[commandfor]')
    const dialog = button && document.getElementById(button.getAttribute('commandfor'))
    if (!dialog) return
    const command = button.getAttribute('command')
    if (command === 'show-modal') dialog.showModal()
    else if (command === 'close') dialog.close()
  })
}

document.addEventListener('DOMContentLoaded', () => {
  // Dishes page: after adding a dish, scroll the list (not the page) to show it.
  const newRow = document.querySelector('.catalog-row.is-new')
  if (newRow) newRow.parentElement.scrollTop = newRow.offsetTop - newRow.parentElement.offsetTop - 8

  // Add-to-meal dialogs: show the chosen dish's usual price in the "Price that day" box.
  document.querySelectorAll('select[data-dish-select]').forEach((select) => {
    const priceInput = select.form.querySelector('[data-price-override]')
    const update = () => {
      const price = select.selectedOptions[0]?.dataset.price
      priceInput.placeholder = price ? `Usual price ${price}` : "Dish's usual price"
    }
    select.addEventListener('change', update)
    update()
  })

  // Reserve dialogs: keep the "Total" line in step with plates and donation.
  document.querySelectorAll('form[data-total]').forEach((form) => {
    const price = Number(form.dataset.price)
    const qty = form.querySelector('[data-qty]')
    const donation = form.querySelector('[data-donation]')
    const output = form.querySelector('[data-total-output]')
    const update = () => {
      const plates = Math.max(0, Math.floor(Number(qty.value) || 0))
      const extra = Math.max(0, Number(donation.value) || 0)
      const total = price * plates + extra
      output.textContent = '৳' + total.toLocaleString('en-US', { maximumFractionDigits: 2 })
    }
    form.addEventListener('input', update)
    update()
  })

  // 2. After the server rejects a dialog's form, it re-renders the page with that dialog marked;
  //    reopen it so the admin sees the errors where they typed.
  document.querySelector('dialog[data-auto-open]')?.showModal()

  // 3. Show "Signing in…" / "Adding…" and stop double submits while the next page loads.
  document.querySelectorAll('form[data-pending-form]').forEach((form) => {
    form.addEventListener('submit', () => {
      const button = form.querySelector('[data-pending-label]')
      if (!button) return
      // Disable on the next tick so the button's own value is still submitted.
      setTimeout(() => {
        button.disabled = true
        button.textContent = button.dataset.pendingLabel
      })
    })
  })
})

// 4. Close the account menu (<details>) on outside click or Escape.
document.addEventListener('click', (event) => {
  document.querySelectorAll('details[data-dismissable][open]').forEach((menu) => {
    if (!menu.contains(event.target)) menu.open = false
  })
})
document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape') return
  document.querySelectorAll('details[data-dismissable][open]').forEach((menu) => {
    menu.open = false
    menu.querySelector('summary')?.focus()
  })
})

// 5. Dialogs close when you click the dimmed backdrop, like the React (Radix) ones.
document.addEventListener('click', (event) => {
  if (event.target instanceof HTMLDialogElement && event.target.open && !event.target.matches('[role="alertdialog"]')) {
    const r = event.target.getBoundingClientRect()
    const inside = event.clientX >= r.left && event.clientX <= r.right && event.clientY >= r.top && event.clientY <= r.bottom
    if (!inside) event.target.close()
  }
})
