import api from '../api'
import dom from '../dom'
import Autocomplete from '@trevoreyre/autocomplete-js'
import DOMPurify from 'dompurify'

// Suggestions come from external referentials and are inserted as HTML by the autocomplete library
const toText = (value) => DOMPurify.sanitize(value, { ALLOWED_TAGS: [] })

async function getCommonResults(loc) {
  const AROUND_ME = gettext('Autour de moi')
  const FRANCE_ENTIERE = gettext('France entière')
  return [
    { id: 'around_me', text: `${AROUND_ME} ${loc?.label || ''}`, icon: 'street-view' },
    { id: 'france_entiere', text: FRANCE_ENTIERE, icon: 'france' },
  ]
}

/**
 * Some communes have the name and the number of their department, for instance "Paris (75)": say which one is which.
 * This is not added to `text`, which fills the input and is then searched again, and parsed by the backend.
 */
function addTypeToHomonyms(results) {
  const contexts = { department: `(${gettext('département')})`, municipality: `(${gettext('commune')})` }
  const hasHomonym = ({ text, search_type }) =>
    results.some((other) => other.text === text && other.search_type !== search_type)

  return results.map((result) => (hasHomonym(result) ? { ...result, context: contexts[result.search_type] } : result))
}

function SearchWhere(root) {
  const AROUND_ME = gettext('Autour de moi')
  const FRANCE_ENTIERE = gettext('France entière')
  const input = root.querySelector('input[name=where]')
  const a11yGeolocBtn = document.querySelector('.get-geoloc-btn')
  const hiddens = {
    lat: root.querySelector('input[name=lat]'),
    lon: root.querySelector('input[name=lon]'),
    code: root.querySelector('input[name=code]'),
    search_type: root.querySelector('input[name=search_type]'),
    postcode: root.querySelector('input[name=postcode]'),
    street_name: root.querySelector('input[name=street_name]'),
    municipality: root.querySelector('input[name=municipality]'),
  }
  const searchInDepartmentsAllowed = input.dataset.autocompleteDepartments === 'on'

  navigator.permissions.query({ name: 'geolocation' }).then((result) => {
    if (result.state === 'granted') {
      a11yGeolocBtn.classList.add('fr-hidden')
    } else if (result.state === 'prompt') {
      a11yGeolocBtn.classList.remove('display--block')
    }
  })

  function activateSubmitBtn(event, force = false) {
    if (input.value.startsWith(AROUND_ME) && hiddens.lat.getAttribute('value') && hiddens.lon.getAttribute('value')) {
      force = true
    }

    if (force || hiddens.code.value.length != 0 || input.value == FRANCE_ENTIERE) {
      input.form.querySelector('#where-input-messages')?.classList.add('fr-hidden')
      input.form.querySelector('#where-input-messages')?.parentElement.classList.remove('fr-input-group--error')
    } else {
      input.form.querySelector('#where-input-messages')?.classList.remove('fr-hidden')
      input.form.querySelector('#where-input-messages')?.parentElement.classList.add('fr-input-group--error')
    }
  }

  function setSearchData(loc) {
    hiddens.lat.value = loc?.lat || ''
    hiddens.lon.value = loc?.lon || ''
    hiddens.code.value = loc?.code || ''
    hiddens.search_type.value = loc?.search_type || ''
    hiddens.postcode.value = loc?.postcode || ''
    hiddens.street_name.value = loc?.street_name || ''
    hiddens.municipality.value = loc?.municipality || ''
  }

  function setSearchValue(label) {
    input.value = label
  }

  function setGeoLoading(loading) {
    if (loading) {
      input.type = 'text'
      input.form.addEventListener('submit', dom.preventDefault)
      dom.addClass(input, 'disabled', 'loading')
    } else {
      input.type = 'text'
      input.form.removeEventListener('submit', dom.preventDefault)
      dom.removeClass(input, 'disabled', 'loading')
    }
  }

  function announceResults(count) {
    const status = root.querySelector('#where-input-status')

    if (!status) return

    status.textContent =
      count === 0
        ? gettext('Aucune suggestion disponible')
        : `${count} ${ngettext('suggestion disponible', 'suggestions disponibles', count)}`
  }

  async function doSearch(value) {
    const loc = await api.loadUserLocation({ retrieve: false })

    if (value.length < 2 || value === FRANCE_ENTIERE || value.startsWith(AROUND_ME)) {
      return getCommonResults(loc)
    }

    // Only set when the SEARCH_LOCATIONS_FROM_CACHE switch is active
    if (input.dataset.locationsUrl) {
      const locations = await api.searchReferential(value, {
        url: input.dataset.locationsUrl,
        departments: input.dataset.autocompleteDepartments,
      })
      return locations.length ? locations : (await api.searchLocation(value, loc)).results
    }

    const variants = [
      ...(searchInDepartmentsAllowed ? ['departmentNumber', 'department'] : []),
      'municipality',
      undefined,
    ]

    for (const variant of variants) {
      const { results } = await api.searchLocation(value, loc, variant)
      if (results.length) return results
    }

    return []
  }

  const submitOnEnter = input.dataset.submitOnEnter === 'true'

  async function handleSelect(result) {
    if (!result) {
      return
    }
    if ((result.lat && result.lon) || result.code) {
      setSearchData(result)
    } else if (result.text.startsWith(AROUND_ME)) {
      // Fetch the user's location into the hidden lat/lon fields, but do not search:
      // the user triggers the search via the "Rechercher" button.
      setGeoLoading(true)
      if ((await api.hasPermission('geolocation')) !== 'granted') {
        a11yGeolocBtn.focus()
      }
      const loc = await api.loadUserLocation({ retrieve: true })
      setGeoLoading(false)
      if (!loc) {
        console.warn('Impossible de récupérer votre localisation ; vérifiez les autorisations de votre navigateur')
        setSearchData(null)
        setSearchValue('')
        input.focus()
      } else {
        loc.search_type = AROUND_ME
        setSearchData(loc)
        setSearchValue(`${AROUND_ME} ${loc.label}`)
        input.form.querySelector('button[type=submit]').focus()
      }
    } else {
      setSearchData(null)
    }
    activateSubmitBtn(null, true)
  }

  const autocomplete = new Autocomplete(root, {
    debounceTime: 500,
    submitOnEnter,
    getResultValue: ({ text }) => text,
    onSubmit: handleSelect,
    renderResult: ({ text, context, icon }, props) => {
      const active = props['aria-selected'] ? 'active' : ''
      return `
        <li class="list-group-item a4a-autocomplete-result ${active}" ${props}>
          ${icon ? `<i aria-hidden="true" class="icon icon-${icon}"></i>` : ''}
          ${toText(text)}
          ${context ? toText(context) : ''}
        </li>
      `
    },

    search: async (input) => {
      const results = addTypeToHomonyms(await doSearch(input))
      announceResults(results.length)
      return results
    },
  })

  // Invalidate lat/lon on every key stroke in the search input, except when user tabs
  // out of the field or selects and entry by pressing the Enter key.
  autocomplete.input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      // The library's Enter handler only sets the input text and skips onSubmit when a
      // suggestion is highlighted and submitOnEnter is false, leaving the hidden lat/lon/
      // code empty. Replay the selection here so the coordinates get populated.
      if (!submitOnEnter && autocomplete.core.selectedResult) {
        handleSelect(autocomplete.core.selectedResult)
      }
      return
    }
    const ignoredKeys = ['Tab', 'Shift', 'Control']
    if (!ignoredKeys.includes(event.key)) {
      setSearchData(null)
    }
  })

  // Wipe all the search results and input on click if FRANCE_ENTIERE
  autocomplete.input.addEventListener('click', (event) => {
    if (autocomplete.input.value == FRANCE_ENTIERE) {
      setSearchValue('')
      setSearchData(null)
    }
  })

  return autocomplete
}

export default SearchWhere
