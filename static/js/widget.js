;(function () {
  const keyCodes = {
    tab: 9,
    enter: 13,
    escape: 27,
  }
  const focusableElementsArray = [
    '[href]',
    'button:not([disabled])',
    'input:not([disabled])',
    'select:not([disabled])',
    'textarea:not([disabled])',
    '[tabindex]:not([tabindex="-1"])',
  ]

  var itemsProcessed = 0
  var trackedPageView = false

  const DEFAULT_BASE_URL = 'https://acceslibre.beta.gouv.fr'

  // Must be read synchronously, while the script is executing: document.currentScript
  // is null once we are inside a callback.
  const _scriptOrigin = (function () {
    const script = document.currentScript
    if (!script || !script.src) {
      return ''
    }
    try {
      return new URL(script.src, document.baseURI).origin
    } catch (e) {
      return ''
    }
  })()

  function _getBaseURL() {
    const baseURLElement = document.querySelector('[data-baseurl]')
    const declaredBaseURL = baseURLElement ? baseURLElement.getAttribute('data-baseurl') : ''
    // In controlled mode there is no container, hence no data-baseurl: fall back on the
    // origin serving widget.js, which is the acceslibre instance of the current env.
    return declaredBaseURL || _scriptOrigin || DEFAULT_BASE_URL
  }

  function _getWidgetURL(uuid, params) {
    const url = new URL(_getBaseURL() + '/uuid/' + uuid + '/widget/', document.baseURI)

    Object.keys(params).forEach(function (key) {
      if (params[key]) {
        url.searchParams.set(key, params[key])
      }
    })

    return url.toString()
  }

  function _getReferrer() {
    try {
      const url = new URL(window.location.href)
      if (!url.origin || url.origin === 'null') {
        return ''
      }
      return url.origin + url.pathname
    } catch (e) {
      return ''
    }
  }

  function closeModal(dialog, trigger) {
    dialog.setAttribute('aria-hidden', true)

    // restoring focus
    if (trigger) {
      trigger.focus()
    }
  }

  function getTracker() {
    if (window.AccesLibreMatomoTracker) {
      return window.AccesLibreMatomoTracker
    } else {
      // In case Matomo is not available (eg: Adblock) return a mock to avoid errors
      // in the rest of the code
      return {
        trackEvent: function () {},
        trackPageView: function () {},
        enableLinkTracking: function () {},
        enableHeartBeatTimer: function () {},
      }
    }
  }

  function openModal(dialog) {
    const tracker = getTracker()
    if (!trackedPageView) {
      tracker.trackPageView()
      tracker.enableLinkTracking()
      tracker.enableHeartBeatTimer()
      trackedPageView = true
    }
    tracker.trackEvent('widget', 'open', true)

    const focusableElements = dialog.querySelectorAll(focusableElementsArray)
    const firstFocusableElement = focusableElements[0]
    const lastFocusableElement = focusableElements[focusableElements.length - 1]

    dialog.setAttribute('aria-hidden', false)

    // return if no focusable element
    if (!firstFocusableElement) {
      return
    }

    window.setTimeout(() => {
      firstFocusableElement.focus()

      // trapping focus inside the dialog
      focusableElements.forEach((focusableElement) => {
        if (focusableElement.addEventListener) {
          focusableElement.addEventListener('keydown', (event) => {
            const tab = event.which === keyCodes.tab

            if (!tab) {
              return
            }

            if (event.shiftKey) {
              if (event.target === firstFocusableElement) {
                // shift + tab
                event.preventDefault()

                lastFocusableElement.focus()
              }
            } else if (event.target === lastFocusableElement) {
              // tab
              event.preventDefault()

              firstFocusableElement.focus()
            }
          })
        }
      })
    }, 600)
  }

  function loadTriggers() {
    const oldSelector = document.querySelectorAll('[aria-haspopup="dialog"]')
    const newSelector = document.querySelectorAll('[aria-haspopup="dialog"][data-owner="acceslibre"]')
    const triggers = newSelector.length > 0 ? newSelector : oldSelector

    triggers.forEach((trigger) => {
      var dialog = null
      if (triggers.length == 1) {
        // For retro compatibility purposes
        dialog = document.getElementById(trigger.getAttribute('aria-controls'))
      } else {
        const triggerPk = trigger.getAttribute('data-erp-pk')
        dialog = document.querySelector(`[data-pk="${triggerPk}"]`).querySelector('[id=dialog]')
      }
      const dismissTriggers = dialog.querySelectorAll('[data-bs-dismiss]')

      trigger.addEventListener('click', (event) => {
        event.preventDefault()
        openModal(dialog)
      })

      trigger.addEventListener('keydown', (event) => {
        if (event.which === keyCodes.enter) {
          event.preventDefault()
          openModal(dialog)
        }
      })

      dialog.addEventListener('keydown', (event) => {
        if (event.which === keyCodes.escape) {
          closeModal(dialog, trigger)
        }
      })

      dismissTriggers.forEach((dismissTrigger) => {
        const closeTriggerPk = dismissTrigger.dataset.bsDismiss
        const dismissDialog = document.querySelector(`[data-pk="${closeTriggerPk}"]`).querySelector('[id=dialog]')

        dismissTrigger.addEventListener('click', (event) => {
          event.preventDefault()

          closeModal(dismissDialog, trigger)
        })
      })
    })
  }

  function _trackOnClick(element, trackingString) {
    element.addEventListener('click', () => {
      getTracker().trackEvent('widget', trackingString, true)
    })
  }

  function trackEventOnClose() {
    var closeButtons = document.querySelectorAll('.btn_acceslibre_close')
    closeButtons.forEach(function (closeButton) {
      _trackOnClick(closeButton, 'close')
    })
  }

  function trackEventOnRedirect() {
    var redirectButtons = document.querySelectorAll('.btn_acceslibre')
    redirectButtons.forEach(function (redirectButton) {
      _trackOnClick(redirectButton, 'redirect')
    })
  }

  function finishSetup() {
    loadTriggers()
    trackEventOnClose()
    trackEventOnRedirect()
  }

  function setupAnalytics() {
    var matomoTracker = Matomo.getTracker('https://acceslibre.matomo.cloud/matomo.php', 1)
    window.AccesLibreMatomoTracker = matomoTracker
  }
  function setupAnalyticsScript() {
    var u = 'https://acceslibre.matomo.cloud/'
    ;(function () {
      var d = document,
        g = d.createElement('script'),
        s = d.getElementsByTagName('script')[0]
      g.type = 'text/javascript'
      g.async = true
      g.defer = true
      g.src = u + 'matomo.js'
      s.parentNode.insertBefore(g, s)

      g.onreadystatechange = setupAnalytics
      g.onload = setupAnalytics
    })()
  }
  function openAccessibilityModal(uuid, callback = null, lang = null) {
    fetch(_getWidgetURL(uuid, { lang: lang }), {
      method: 'GET',
      referrer: _getReferrer(),
      referrerPolicy: 'no-referrer-when-downgrade',
    })
      .then(function (response) {
        return response.text()
      })
      .then(function (body) {
        let isAlreadyThere = document.querySelector(`#widget-a11y-container-${uuid}`)
        if (!isAlreadyThere) {
          let newDiv = document.createElement('div')
          newDiv.setAttribute('id', `widget-a11y-container-${uuid}`)
          newDiv.setAttribute('data-pk', uuid)
          newDiv.innerHTML = body

          let bodyDom = document.getElementsByTagName('body')[0]
          bodyDom.appendChild(newDiv)

          let dialogModal = newDiv.querySelector('#dialog')
          dialogModal.setAttribute('aria-hidden', false)

          const dismissTrigger = dialogModal.querySelector('[data-bs-dismiss]')
          dismissTrigger.addEventListener('click', (event) => {
            event.preventDefault()
            closeModal(dialogModal, null)
          })

          dialogModal.addEventListener('keydown', (event) => {
            if (event.which === keyCodes.escape) {
              closeModal(dialogModal, null)
            }
          })
        }
      })
      .then(function () {
        let dialogModal = document.querySelector(`[data-pk="${uuid}"]`).querySelector('[id=dialog]')
        openModal(dialogModal)
      })
      .then(function () {
        if (callback) {
          callback(uuid)
        }
      })
  }

  setupAnalyticsScript()

  document.querySelectorAll('[data-pk]').forEach(function (container) {
    const nonce = document.getElementById('demo-widget')?.nonce
    var erpPK = container.getAttribute('data-pk')
    fetch(_getWidgetURL(erpPK, { nonce: nonce, lang: container.getAttribute('data-lang') }), {
      method: 'GET',
      referrer: _getReferrer(),
      referrerPolicy: 'no-referrer-when-downgrade',
    })
      .then(function (response) {
        return response.text()
      })
      .then(function (body) {
        var container = document.querySelector(`[data-pk="${erpPK}"]`)
        var newDiv = document.createElement('div')
        newDiv.innerHTML = body
        container.appendChild(newDiv)
        itemsProcessed++
        if (itemsProcessed == document.querySelectorAll('[data-pk]').length) {
          finishSetup()
        }
      })
  })

  window.acceslibre = {
    openAccessibilityModal,
  }
})()
