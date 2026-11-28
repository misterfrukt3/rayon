import { mountAnalysisCard } from '../mash-rayon/analysis-card.js'

const siteBase = new URL('../../', import.meta.url).pathname.replace(/\/$/, '')
const siteRoot = siteBase + '/'
const byId = id => document.getElementById(id)
const number = new Intl.NumberFormat('ru-RU')
const date = new Intl.DateTimeFormat('ru-RU', {
  day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC',
})
const params = new URLSearchParams(location.search)
const pagePath = location.pathname.slice(siteBase.length)
const listingId = /^\/listing\/([^/]+)\/?$/.exec(pagePath)?.[1]
const houseCheckPage = /^\/districts\/?$/.test(pagePath)
const briefDistrict = value => value.replace(/^район /, '').replace(/ район$/, '')

function node(tag, className, text) {
  const result = document.createElement(tag)
  if (className) result.className = className
  if (text !== undefined) result.textContent = text
  return result
}

function notice(id, message) {
  const target = byId(id)
  target.textContent = message
  target.hidden = !message
}

async function getJSON(url, options) {
  const response = await fetch(siteBase + url, options)
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return response.json()
}

function post(url, body, signal) {
  return getJSON(url, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal,
  })
}

function listingPath(id) {
  return `${siteBase}/listing/${encodeURIComponent(id)}${location.search}`
}

function apartmentSpec(listing) {
  const type = listing.rooms === 0 ? 'Студия' : `${listing.rooms}-комнатная квартира`
  return `${type} · ${number.format(listing.area)} м²`
}

function monthRent(listing) {
  return `${number.format(listing.pricePerMonth)} ₽/мес.`
}

function copyDay(value) {
  return date.format(new Date(value + 'T00:00:00Z'))
}

function displayAddress(listing) {
  return listing.address.replace(/^Москва,\s*/i, '')
}

function linkToListing(link, listing) {
  link.href = listingPath(listing.id)
  link.addEventListener('click', event => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    renderListing(listing)
  })
}

let disposeListingAnalysis

function renderListing(listing) {
  const dialog = byId('listing-page')
  disposeListingAnalysis?.()
  if (!dialog.open) dialog.showModal()
  dialog.scrollTop = 0
  byId('listing').hidden = !listing
  if (!listing) {
    notice('listing-status', 'Объявление недоступно в каталоге.')
    return
  }
  const address = displayAddress(listing)
  byId('listing-district').textContent = `Москва · ${briefDistrict(listing.district)}`
  byId('listing-title').textContent = address
  byId('listing-spec').textContent = apartmentSpec(listing)
  byId('listing-price').textContent = monthRent(listing)
  const listingNumber = Number(listing.id.split('-').at(-1)) || 0
  const facts = [
    ['Площадь', `${number.format(listing.area)} м²`],
    ['Комнаты', listing.rooms === 0 ? 'Студия' : String(listing.rooms)],
    ['Условия', 'Долгосрочная аренда'],
  ]
  const furnished = listingNumber % 3 !== 0
  if (listing.demo) facts.push(
    ['Этаж', `${1 + listingNumber % 8} из ${9 + listingNumber % 8}`],
    ['Мебель', furnished ? 'Есть' : 'Частично'],
    ['Залог', `${number.format(listing.pricePerMonth * (listingNumber % 2 ? 1 : .5))} ₽`],
  )
  byId('listing-facts').replaceChildren(...facts.map(([label, value]) => {
    const fact = node('div')
    fact.append(node('dt', '', label), node('dd', '', value))
    return fact
  }))
  byId('listing-description').textContent = listing.demo
    ? furnished
      ? 'Есть мебель для сна и хранения, кухня оборудована плитой и холодильником.'
      : 'Кухня оборудована, жилые комнаты можно обставить своей мебелью.'
    : ''
  byId('listing-checked').textContent = listing.demo ? 'Адрес, цена, условия и сведения о доме вымышлены.' : ''
  renderListingGallery(listing)
  disposeListingAnalysis = renderListingGuide(listing)
  notice('listing-status', '')
  byId('listing').hidden = false
}

function renderListingGallery(listing) {
  const gallery = byId('listing-gallery')
  gallery.replaceChildren()
  gallery.onkeydown = null
  const photos = listing.photos?.length ? listing.photos : (
    listing.demo ? [{ url: '/assets/site/interior-example.jpg', alt: 'Пример интерьера квартиры' }] : []
  )
  if (!photos.length) {
    gallery.append(node('p', 'notice', 'В объявлении пока нет фотографий.'))
    return
  }
  let index = 0
  const frame = node('figure', 'listing-gallery-frame')
  const image = node('img', 'listing-photo-main')
  const caption = node('figcaption')
  const position = node('span')
  position.setAttribute('role', 'status')
  const error = node('p', 'notice', 'Не удалось загрузить фотографию.')
  error.hidden = true
  frame.append(image, caption)
  if (listing.demo) caption.append(node('span', '', 'Пример интерьера'))
  caption.append(position)
  caption.hidden = !listing.demo && photos.length === 1
  gallery.append(frame, error)

  const thumbs = photos.length > 1 ? node('div', 'listing-thumbnails') : null
  const buttons = thumbs ? photos.map((photo, number) => {
    const button = node('button', 'listing-thumbnail')
    button.type = 'button'
    button.setAttribute('aria-label', `Фото ${number + 1}. ${photo.alt}`)
    const preview = node('img')
    preview.alt = ''
    preview.loading = 'lazy'
    preview.src = siteBase + photo.url
    button.append(preview)
    button.addEventListener('click', () => show(number))
    return button
  }) : []

  function show(next) {
    index = (next + photos.length) % photos.length
    const photo = photos[index]
    error.hidden = true
    image.hidden = false
    image.alt = photo.alt
    image.src = siteBase + photo.url
    position.textContent = photos.length > 1 ? `${index + 1} из ${photos.length}` : ''
    buttons.forEach((button, number) => {
      if (index === number) button.setAttribute('aria-current', 'true')
      else button.removeAttribute('aria-current')
    })
  }

  image.addEventListener('error', () => {
    image.hidden = true
    error.hidden = false
  })
  image.addEventListener('load', () => {
    image.hidden = false
    error.hidden = true
  })
  if (thumbs) {
    const previous = node('button', 'listing-photo-step', '‹')
    const next = node('button', 'listing-photo-step', '›')
    for (const [button, label, direction] of [
      [previous, 'Предыдущая фотография', -1],
      [next, 'Следующая фотография', 1],
    ]) {
      button.type = 'button'
      button.setAttribute('aria-label', label)
      button.addEventListener('click', () => show(index + direction))
    }
    thumbs.setAttribute('role', 'group')
    thumbs.setAttribute('aria-label', 'Фотографии объявления')
    thumbs.append(previous, ...buttons, next)
    gallery.append(thumbs)
    gallery.onkeydown = event => {
      if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return
      event.preventDefault()
      show(index + (event.key === 'ArrowLeft' ? -1 : 1))
    }
    let touchStart
    frame.addEventListener('touchstart', event => {
      touchStart = event.touches.length === 1 ? event.touches[0] : null
    }, { passive: true })
    frame.addEventListener('touchend', event => {
      const end = event.changedTouches[0]
      if (!touchStart || !end) return
      const deltaX = end.clientX - touchStart.clientX
      const deltaY = end.clientY - touchStart.clientY
      touchStart = null
      if (Math.abs(deltaX) >= 40 && Math.abs(deltaX) > Math.abs(deltaY) * 1.4) {
        show(index + (deltaX < 0 ? 1 : -1))
      }
    }, { passive: true })
    frame.addEventListener('touchcancel', () => { touchStart = null }, { passive: true })
  }
  show(0)
}

function demoSource(item) {
  const sourceTitle = item.sourceTitle.replace(/^Учебный сценарий: /, '')
  if (!item.demo || !/^\/demo-sources\/[a-z0-9-]+\.txt$/.test(item.sourceUrl)) {
    const sourceUrl = /^\/(?!\/)/.test(item.sourceUrl) ? siteBase + item.sourceUrl : item.sourceUrl
    const url = new URL(sourceUrl, location.origin)
    if (url.protocol !== 'https:' && url.origin !== location.origin) return node('span', '', sourceTitle)
    const link = node('a', '', sourceTitle)
    link.href = url.href
    link.target = '_blank'
    link.rel = 'noopener noreferrer'
    return link
  }

  const details = node('details', 'demo-source')
  const title = node('summary', '', 'Читать источник')
  const original = node('blockquote', 'demo-source-text')
  original.setAttribute('aria-live', 'polite')
  details.append(title, original)

  let started = false
  details.addEventListener('toggle', async () => {
    if (!details.open || started) return
    started = true
    original.textContent = 'Загружаем источник…'
    try {
      const response = await fetch(siteBase + item.sourceUrl)
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      original.textContent = (await response.text())
        .replace(/^(?:Учебный сценарий|Демонстрационный источник)\.[^\n]*\s*/, '')
        .replace(/^Учебный сценарий: /m, '')
        .replace(/^Учебн(?:ое сообщение|ая публикация)/m, title => title.endsWith('сообщение') ? 'Сообщение' : 'Публикация')
    } catch {
      original.textContent = 'Не удалось загрузить источник. Сверните и попробуйте ещё раз.'
      started = false
    }
  })
  return details
}

function renderListingGuide(listing) {
  const controller = new AbortController()
  const target = byId('listing-analysis')
  const section = node('section', 'demo-analysis')
  section.append(node('h2', '', 'О доме и районе'))
  const panel = node('div', 'demo-result')
  panel.setAttribute('aria-live', 'polite')
  section.append(panel)
  const discussion = node('section', 'listing-discussion')
  discussion.append(node('h2', '', 'Спросить о доме'))
  discussion.append(node('p', 'notice', 'Что хотите узнать об этой квартире или доме?'))
  const hints = node('div', 'listing-question-hints')
  const saved = node('div', 'listing-saved-answer')
  const history = node('div', 'listing-chat-history')
  history.setAttribute('role', 'log')
  const saveStatus = node('p', 'notice')
  saveStatus.setAttribute('role', 'status')
  const form = node('form', 'composer')
  const input = node('input')
  input.required = true
  input.maxLength = 500
  input.autocomplete = 'off'
  input.placeholder = 'Например, что известно о дворе?'
  input.setAttribute('aria-label', 'Вопрос о доме или районе')
  const submit = node('button', 'button primary', 'Спросить')
  submit.type = 'submit'
  form.append(input, submit)
  discussion.append(hints, history, form, saveStatus, saved)
  target.replaceChildren(section, discussion)

  const labels = { resident_report: 'Сообщение жильца', local_publication: 'Локальная публикация' }
  const modes = { cached: 'Сохранённый ответ модели', source_only: 'Сведения из источников' }
  const storageKey = `mash-rayon:listing-answer:${listing.id}:${listing.address}`
  let pending = false
  const sourceItems = items => items.map(item => {
    const report = node('article', 'demo-report')
    report.append(node('h3', '', item.sourceTitle.startsWith('Учебный сценарий: ')
      ? item.sourceTitle.slice('Учебный сценарий: '.length)
      : labels[item.sourceType] || 'Публикация'))
    if (item.sourceDate && /^\d{4}-\d{2}-\d{2}$/.test(item.sourceDate)) {
      report.append(node('p', 'report-meta', copyDay(item.sourceDate)))
    }
    report.append(node('p', '', item.summary), demoSource(item))
    return report
  })

  function writeSaved(items) {
    try {
      if (items) localStorage.setItem(storageKey, JSON.stringify({ items, savedAt: new Date().toISOString() }))
      else localStorage.removeItem(storageKey)
      showSaved()
      saveStatus.textContent = items ? 'Ответ сохранён в этой карточке.' : 'Сохранённый ответ удалён.'
    } catch {
      saveStatus.textContent = 'Не удалось изменить сохранённый ответ в этом браузере.'
    }
  }

  function showSaved() {
    saved.replaceChildren()
    try {
      const entry = JSON.parse(localStorage.getItem(storageKey))
      if (!entry?.items?.length) return
      const remove = node('button', 'button quiet', 'Удалить сохранённый ответ')
      remove.type = 'button'
      remove.addEventListener('click', () => writeSaved(null))
      saved.append(node('h3', '', 'Сохранённый ответ'))
      if (/^\d{4}-\d{2}-\d{2}T/.test(entry.savedAt)) {
        saved.append(node('p', 'report-meta', `Сохранено ${copyDay(entry.savedAt.slice(0, 10))}`))
      }
      saved.append(...sourceItems(entry.items), remove)
    } catch {
      saved.replaceChildren()
    }
  }

  function ensureSelected(result) {
    if (result.listingId !== listing.id || !Array.isArray(result.items)) throw new Error('Invalid listing response')
  }

  function renderResult(container, result, question = '') {
    const asksLiftType = /тип\w* лифт|грузов\w* лифт|лифт.*грузов/i.test(question)
    const message = result.status === 'no_data'
      ? asksLiftType ? 'Тип лифта в материалах не указан.' : 'В источниках по этому адресу нет ответа.'
      : 'Не удалось получить ответ. Попробуйте ещё раз.'
    container.replaceChildren()
    if (modes[result.modelStatus]) container.append(node('p', 'report-meta', modes[result.modelStatus]))
    container.append(...(result.items.length ? sourceItems(result.items) : [node('p', 'notice', message)]))
    if (result.status === 'unavailable') {
      const retry = node('button', 'button quiet', 'Повторить')
      retry.type = 'button'
      retry.addEventListener('click', () => question ? ask(question) : loadOverview(), { once: true })
      container.append(retry)
    }
  }

  async function loadOverview() {
    panel.replaceChildren(node('p', 'notice', 'Ищем информацию по этому адресу…'))
    try {
      const result = await post('/api/listing-overview', { listingId: listing.id }, controller.signal)
      if (controller.signal.aborted) return
      ensureSelected(result)
      renderResult(panel, result)
      hints.replaceChildren(...result.suggestions.map(question => {
        const button = node('button', 'button quiet', question)
        button.type = 'button'
        button.addEventListener('click', () => ask(question))
        return button
      }))
    } catch {
      if (controller.signal.aborted) return
      const retry = node('button', 'button quiet', 'Повторить')
      retry.type = 'button'
      retry.addEventListener('click', loadOverview, { once: true })
      panel.replaceChildren(node('p', 'notice', 'Не удалось загрузить сведения.'), retry)
    }
  }

  async function ask(value) {
    const question = value.trim()
    if (!question || pending || controller.signal.aborted) return
    pending = true
    submit.disabled = true
    input.value = ''
    history.append(node('p', 'chat-user', question))
    const reply = node('div', 'listing-chat-reply')
    reply.append(node('p', 'notice', 'Сверяем вопрос с источниками…'))
    history.append(reply)
    try {
      const result = await post('/api/listing/ask', { listingId: listing.id, question }, controller.signal)
      if (controller.signal.aborted) return
      ensureSelected(result)
      renderResult(reply, result, question)
      if (result.status === 'no_data') {
        document.dispatchEvent(new CustomEvent('rayon:unanswered-question', { detail: { listingId: listing.id, question } }))
      }
      if (result.items.length) {
        const save = node('button', 'button quiet', 'Сохранить в карточке')
        save.type = 'button'
        save.addEventListener('click', () => writeSaved(result.items))
        reply.append(save)
      }
    } catch {
      if (controller.signal.aborted) return
      reply.replaceChildren(node('p', 'notice', 'Не удалось получить ответ. Попробуйте ещё раз.'))
      input.value = question
    } finally {
      pending = false
      if (!controller.signal.aborted) {
        submit.disabled = false
        reply.scrollIntoView({ block: 'nearest' })
      }
    }
  }

  form.addEventListener('submit', event => {
    event.preventDefault()
    ask(input.value)
  })
  showSaved()
  loadOverview()
  return () => controller.abort()
}

function initHouseCheck() {
  const dialog = byId('house-check')
  const form = byId('house-check-form')
  const address = byId('house-address')
  const examples = byId('house-address-example')
  const suggestions = byId('house-address-suggestions')
  const result = byId('house-check-result')
  let timer
  let search
  let disposeCard
  let selectedAddress

  function clearSuggestions() {
    clearTimeout(timer)
    search?.abort()
    suggestions.replaceChildren()
    suggestions.hidden = true
  }

  function selectAddress(value) {
    address.value = value
    address.focus()
    clearSuggestions()
    examples.hidden = true
    if (selectedAddress === value) return
    selectedAddress = value
    disposeCard = mountAnalysisCard(result, {
      address: value,
      apiBase: siteBase,
      onAddressSelect: selectAddress,
    })
  }

  async function loadSuggestions(query) {
    const request = new AbortController()
    search = request
    try {
      const { suggestions: matches } = await getJSON('/api/addresses?q=' + encodeURIComponent(query), {
        signal: request.signal,
      })
      if (request.signal.aborted) return
      suggestions.replaceChildren(...matches.map(value => {
        const row = node('li')
        const button = node('button', 'button quiet', value)
        button.type = 'button'
        button.addEventListener('click', () => selectAddress(value))
        row.append(button)
        return row
      }))
      suggestions.hidden = !matches.length
    } catch {
      if (!request.signal.aborted) suggestions.hidden = true
    }
  }

  byId('open-house-check').addEventListener('click', () => dialog.showModal())
  address.addEventListener('input', () => {
    const query = address.value.trim()
    clearSuggestions()
    if (selectedAddress && selectedAddress !== query) {
      disposeCard()
      selectedAddress = undefined
    }
    examples.hidden = Boolean(query)
    if (query.length >= 3 && query !== selectedAddress) {
      timer = setTimeout(() => loadSuggestions(query), 200)
    }
  })
  form.addEventListener('submit', event => {
    event.preventDefault()
    const value = address.value.trim()
    if (value) selectAddress(value)
  })
  examples.addEventListener('click', () => selectAddress(examples.textContent))
  if (houseCheckPage) dialog.showModal()
}

function positiveInteger(value) {
  const parsed = Number(value)
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : null
}

function runCatalog(data) {
  const form = byId('filters')
  const districtSelect = form.elements.district
  const roomSelect = form.elements.rooms
  const assistant = byId('assistant')
  const assistantForm = byId('assistant-form')
  const chat = byId('chat')
  const requestedDistricts = params.getAll('district')
  const closedRequested = requestedDistricts.some(value => !data.districts.includes(value))
  const createFilters = () => ({districts: [], rooms: [], maxPrice: null, minArea: null})
  let filters = {
    districts: requestedDistricts.filter(value => data.districts.includes(value)),
    rooms: params.getAll('rooms').filter(room => /^(?:[0-9]|1[0-5])$/.test(room)).map(Number),
    maxPrice: positiveInteger(params.get('maxPrice')),
    minArea: positiveInteger(params.get('minArea')),
  }
  let restricted = closedRequested
  let matchIds = null
  let pending = false
  let updateMap = () => {}

  for (const district of data.districts) districtSelect.add(new Option(briefDistrict(district), district))
  districtSelect.add(new Option('Остальные районы закрыты', 'closed'))
  districtSelect.lastElementChild.disabled = true
  for (const rooms of [...new Set(data.listings.map(item => item.rooms))].sort((a, b) => a - b)) {
    if (rooms > 4) roomSelect.add(new Option(`Комнат: ${rooms}`, String(rooms)))
  }
  byId('coverage-text').textContent = `Открыто районов: ${data.districts.length}`

  function selectValue(select, values) {
    select.querySelector('option[data-combined]')?.remove()
    if (values.length <= 1) {
      const value = values.length ? String(values[0]) : ''
      if (![...select.options].some(option => option.value === value)) select.add(new Option(value, value))
      select.value = value
      return
    }
    const option = new Option(`Выбрано: ${values.length}`, '__combined')
    option.dataset.combined = ''
    select.add(option)
    select.value = option.value
  }

  function syncForm() {
    selectValue(districtSelect, filters.districts)
    selectValue(roomSelect, filters.rooms)
    form.elements.maxPrice.value = filters.maxPrice ?? ''
    form.elements.minArea.value = filters.minArea ?? ''
  }

  function writeURL() {
    const query = new URLSearchParams()
    query.set('demo', '1')
    for (const place of filters.districts) query.append('district', place)
    for (const room of filters.rooms) query.append('rooms', String(room))
    if (filters.maxPrice !== null) query.set('maxPrice', String(filters.maxPrice))
    if (filters.minArea !== null) query.set('minArea', String(filters.minArea))
    history.replaceState(null, '', query.size ? `${siteRoot}?${query}` : siteRoot)
  }

  function matchingListings() {
    if (restricted) return []
    const accepted = matchIds && new Set(matchIds)
    return data.listings.filter(item =>
      (!accepted || accepted.has(item.id)) &&
      (!filters.districts.length || filters.districts.includes(item.district)) &&
      (!filters.rooms.length || filters.rooms.includes(item.rooms)) &&
      (filters.maxPrice === null || item.pricePerMonth <= filters.maxPrice) &&
      (filters.minArea === null || item.area >= filters.minArea)
    ).sort((first, second) => first.pricePerMonth - second.pricePerMonth)
  }

  function render() {
    const listings = matchingListings()
    byId('result-count').textContent = listings.length ? `Найдено: ${number.format(listings.length)}` : ''
    let message = ''
    if (restricted) message = 'Этот запрос нельзя применить к открытому каталогу.'
    else if (!data.listings.length) message = 'Полные карточки пока не загружены.'
    else if (!listings.length) message = 'По этим фильтрам квартир нет. Измените условия или сбросьте фильтры.'
    notice('catalog-status', message)
    byId('listing-results').replaceChildren(...listings.map(item => {
      const row = node('li', 'result')
      const link = node('a', 'result-link')
      linkToListing(link, item)
      link.append(
        node('span', 'result-price', monthRent(item)),
        node('span', 'result-address', displayAddress(item)),
        node('span', 'result-meta', `${apartmentSpec(item)} · ${briefDistrict(item.district)}`),
      )
      row.append(link)
      return row
    }))
    updateMap(filters.districts, listings)
  }

  function setManual() {
    restricted = false
    matchIds = null
    syncForm()
    writeURL()
    render()
  }

  form.addEventListener('input', event => {
    const { name, value } = event.target
    if (name === 'district' && value !== '__combined') filters.districts = value ? [value] : []
    if (name === 'rooms' && value !== '__combined') filters.rooms = value ? [Number(value)] : []
    if (name === 'minArea' || name === 'maxPrice') filters[name] = positiveInteger(value)
    restricted = false
    matchIds = null
    writeURL()
    render()
  })
  form.addEventListener('submit', event => event.preventDefault())
  form.addEventListener('reset', event => {
    event.preventDefault()
    filters = createFilters()
    setManual()
  })
  byId('open-assistant').addEventListener('click', () => assistant.showModal())
  byId('show-results').addEventListener('click', () => assistant.close())
  assistantForm.addEventListener('submit', async event => {
    event.preventDefault()
    const input = assistantForm.elements.message
    const message = input.value.trim()
    if (!message || pending) return
    pending = true
    const submit = assistantForm.querySelector('button')
    submit.disabled = true
    input.value = ''
    chat.append(node('p', 'chat-user', message))
    const answer = node('p', 'chat-reply', 'Уточняю условия…')
    chat.append(answer)
    chat.scrollTop = chat.scrollHeight
    try {
      const result = await post('/api/catalog/filter', { message, previousFilters: filters })
      filters = result.filters
      matchIds = result.listingIds
      restricted = result.needsClarification === true
      answer.textContent = result.message
      syncForm()
      if (!restricted) writeURL()
      render()
    } catch {
      answer.textContent = 'Не удалось подобрать квартиры. Попробуйте ещё раз.'
      input.value = message
    } finally {
      pending = false
      submit.disabled = false
      chat.scrollTop = chat.scrollHeight
    }
  })

  syncForm()
  if (!closedRequested && !houseCheckPage && !listingId) writeURL()
  render()
  initMap(data, district => {
    filters.districts = filters.districts.length === 1 && filters.districts[0] === district ? [] : [district]
    setManual()
  }).then(update => {
    updateMap = update
    render()
  }).catch(() => {
    notice('map-status', 'Карта временно недоступна. Район можно выбрать в фильтре.')
  })
}

async function initMap(data, chooseDistrict) {
  const L = window.L
  if (!L) throw new Error('Map library is unavailable')
  const geometry = await getJSON('/assets/site/districts.geojson')
  const map = L.map('map', { scrollWheelZoom: false, attributionControl: true, zoomSnap: .5 })
  map.attributionControl.setPrefix(false)
  map.attributionControl.addAttribution('<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>')
  if (data.mapTiles) L.tileLayer(data.mapTiles, { maxZoom: 19 }).addTo(map)
  const zones = L.geoJSON(geometry, {
    filter: feature => data.districts.includes(feature.properties.district),
    onEachFeature(feature, layer) {
      const district = feature.properties.district
      layer.bindTooltip(briefDistrict(district))
      layer.on('click', () => chooseDistrict(district))
    },
  }).addTo(map)
  map.fitBounds(zones.getBounds(), { padding: [36, 36], maxZoom: 13 })
  const markerLayer = L.layerGroup().addTo(map)
  new ResizeObserver(() => map.invalidateSize()).observe(byId('map'))

  return (selected, listings) => {
    zones.setStyle(feature => {
      const active = selected.includes(feature.properties.district)
      return {color: active ? '#ff9b68' : '#8ab9d6', fillColor: active ? '#fa6a21' : '#578ba7',
        fillOpacity: active ? .37 : .22, weight: active ? 2.5 : 1.25}
    })
    markerLayer.clearLayers()
    for (const listing of listings) {
      if (!listing.location) continue
      const address = displayAddress(listing)
      const badge = node('a', 'map-price-link', `${number.format(listing.pricePerMonth / 1000)} тыс. ₽`)
      linkToListing(badge, listing)
      badge.setAttribute('aria-label', `${address}, ${monthRent(listing)}`)
      L.DomEvent.disableClickPropagation(badge)
      const marker = L.marker(listing.location, {
        icon: L.divIcon({ className: 'map-price', html: badge, iconSize: [0, 0] }),
        keyboard: false,
        riseOnHover: true,
      }).addTo(markerLayer)
      marker.bindTooltip(node('span', '', address), { direction: 'top', offset: [0, -34] })
    }
  }
}

async function start() {
  byId('catalog').hidden = false
  const dialog = byId('listing-page')
  dialog.addEventListener('close', () => {
    disposeListingAnalysis?.()
    disposeListingAnalysis = undefined
    if (listingId && location.pathname === siteBase + pagePath) {
      history.replaceState(null, '', siteRoot + location.search)
    }
  })
  if (listingId) {
    notice('listing-status', 'Загружаем объявление…')
    dialog.showModal()
  }
  byId('catalog-navigation').href = siteRoot
  if (listingId) byId('catalog-navigation').removeAttribute('aria-current')
  try {
    const data = await getJSON('/api/catalog')
    runCatalog(data)
    if (listingId && dialog.open) renderListing(data.listings.find(listing => listing.id === listingId))
  } catch {
    notice(listingId ? 'listing-status' : 'catalog-status', 'Не удалось загрузить каталог. Обновите страницу.')
  }
}

initHouseCheck()
start()
