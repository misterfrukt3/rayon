const sections = [
  { scope: 'building', title: 'Дом', empty: 'Сведений о доме пока нет.', missing: 'Сведений о состоянии дома пока нет.' },
  { scope: 'area', title: 'Рядом', empty: 'Сведений о местах рядом пока нет.' },
  { scope: 'yard', title: 'Двор', empty: 'Сведений о дворе пока нет.', missing: 'Состояние двора в источниках не описано.' },
]

const statusLabels = {
  planned: 'В плане',
  completed: 'Работы завершены',
  observed: 'По итогам осмотра',
  in_progress: 'В работе на дату сообщения',
  listed: 'Запись в реестре',
}

const dateLabels = {
  snapshot: 'Срез данных',
  published: 'Опубликовано',
  publication: 'Опубликовано',
  checked: 'Проверено по источнику',
  document: 'Дата документа',
  observed: 'Дата наблюдения',
  updated: 'Обновлено',
}

const dateFormatter = new Intl.DateTimeFormat('ru-RU', {
  day: 'numeric',
  month: 'long',
  year: 'numeric',
  timeZone: 'UTC',
})

const mountedCards = new WeakMap()

function element(document, tag, className, text) {
  const node = document.createElement(tag)
  if (className) node.className = className
  if (text !== undefined) node.textContent = text
  return node
}

function sourceNote(document, item, { showMissingDate = false, short = false, sourceBase = '' } = {}) {
  const note = element(document, 'div', 'rayon-card__source')
  const title = item.sourceTitle || 'Источник'
  let url
  if (item.sourceUrl) {
    try {
      const path = /^\/(?!\/)/.test(item.sourceUrl) ? sourceBase + item.sourceUrl : item.sourceUrl
      url = new URL(path, document.baseURI)
    } catch {
      // Preserve the source title if the address is invalid.
    }
  }
  if (url && ['http:', 'https:'].includes(url.protocol)) {
    const link = element(document, 'a', '', short ? title.split(' — ')[0] : title)
    if (short) link.title = title
    link.href = url.href
    link.target = '_blank'
    link.rel = 'noopener noreferrer'
    note.append(link)
  } else {
    note.append(element(document, 'span', '', title))
  }
  if (/^\d{4}-\d{2}-\d{2}$/.test(item.sourceDate)) {
    const date = new Date(item.sourceDate + 'T00:00:00Z')
    if (!Number.isNaN(date.getTime())) {
      const label = item.sourceType === 'public_search' && item.dateKind === 'checked'
        ? 'Найдено при поиске'
        : dateLabels[item.dateKind] || 'Дата источника'
      const time = element(document, 'time', '', label + ' ' + dateFormatter.format(date))
      time.dateTime = item.sourceDate
      note.append(time)
    }
  } else if (showMissingDate || item.kind === 'condition' || item.status === 'observed') {
    note.append(element(document, 'span', '', 'Дата источника не указана'))
  }
  return note
}

function publicReport(document, item, { topic, heading, sourceBase } = {}) {
  const row = element(document, 'li', 'rayon-card__fact rayon-card__report')
  const scope = item.scope === 'district' ? 'О районе' : 'По этому адресу'
  const kind = item.reportKind === 'complaint' ? 'Жалоба' : 'Публикация'
  const sources = sourceNote(document, item, { showMissingDate: true, short: true, sourceBase })
  if (item.originalUrl) {
    const original = sourceNote(document, { sourceUrl: item.originalUrl, sourceTitle: 'Запись ВКонтакте' }, { sourceBase })
    sources.append(...original.children)
  }
  if (topic && topic !== 'Другое') row.append(element(document, heading, 'rayon-card__topic', topic))
  const isExcerpt = item.sourceKind === 'article_excerpt' || item.sourceKind === 'search_snippet'
  row.append(
    element(document, 'span', 'rayon-card__kind', scope + ' · ' + (isExcerpt ? 'Цитата' : kind)),
    sources,
    element(document, isExcerpt ? 'blockquote' : 'p', 'rayon-card__fact-text', item.text),
  )
  return row
}

function briefFact(item, text) {
  const planned = item.kind === 'repair_plan' && /^В программе указан (\d{4}) год \((.+)\)\./.exec(text)
  if (planned) {
    const [first, ...others] = planned[2].split('; ')
    return `В ${planned[1]} году — ${first}${others.length ? ' и другие работы' : ''}. Даты завершения нет.`
  }
  if (item.kind === 'passport') {
    const passport = /^В архивном городском реестре за (\d{4}) год по этому адресу указан паспорт благоустройства № (\d+)\./.exec(text)
    if (passport) return `В реестре за ${passport[1]} год указан паспорт благоустройства № ${passport[2]}.`
  }
  if (item.kind === 'facilities' && text.startsWith('По реестру ФРТ — ')) {
    return text.replace(/^По реестру ФРТ — (.+)\. Даты вывода из эксплуатации не указаны\.$/, 'В реестре указаны лифты: $1.')
  }
  return text
}

function fact(document, item, text, { short = false, sourceBase } = {}) {
  const row = element(document, 'li', 'rayon-card__fact')
  const status = statusLabels[item.status] || (
    item.kind === 'repair_plan' ? statusLabels.planned : undefined
  )
  if (status) row.append(element(document, 'span', 'rayon-card__kind', status))
  row.append(element(document, 'p', 'rayon-card__fact-text', text), sourceNote(document, item, { short, sourceBase }))
  return row
}

function renderSection(document, { scope, title, empty, missing }, result, { heading, sourceBase }) {
  const section = element(document, 'section', 'rayon-card__panel')
  section.append(element(document, heading, 'rayon-card__section-title', title))
  const items = (result.items || []).filter(item => item.scope === scope)
  if (!items.length || result.coverage?.[scope]?.status === 'no_data') {
    section.append(element(document, 'p', 'rayon-card__note', empty))
    return section
  }
  if (missing && result.coverage?.[scope]?.conditionStatus === 'no_data') {
    section.append(element(document, 'p', 'rayon-card__note', missing))
  }

  const itemsById = new Map(items.map(item => [item.id, item]))
  const featured = new Map()
  for (const entry of result.brief?.[scope] || []) {
    const item = itemsById.get(entry.itemId)
    if (item && !featured.has(item) && entry.text && featured.size < 2) {
      featured.set(item, briefFact(item, entry.text))
    }
  }
  if (!featured.size) {
    const item = items.find(item => item.highlight) || items[0]
    featured.set(item, briefFact(item, item.summary))
  }

  const lead = element(document, 'ul', 'rayon-card__lead')
  for (const [item, text] of featured) lead.append(fact(document, item, text, { short: true, sourceBase }))
  section.append(lead)

  const evidence = items.filter(item => featured.get(item) !== item.summary)
  if (evidence.length) {
    const disclosure = element(document, 'details', 'rayon-card__details')
    const list = element(document, 'ul', 'rayon-card__evidence')
    for (const item of evidence) list.append(fact(document, item, item.summary, { sourceBase }))
    disclosure.append(element(document, 'summary', '', 'Источники и детали'), list)
    section.append(disclosure)
  }
  return section
}

export function renderAnalysisCard(container, result, { heading = 'h2', sourceBase } = {}) {
  const document = container.ownerDocument
  const card = element(document, 'div', 'rayon-card')
  if (result.modelStatus === 'unavailable') {
    card.append(element(document, 'p', 'rayon-card__notice', 'Показаны сведения из источников. ИИ временно недоступен.'))
  }
  if (result.status === 'no_data') {
    card.append(element(document, 'p', 'rayon-card__note', 'По этому адресу пока нет сведений.'))
  } else {
    const panels = element(document, 'div', 'rayon-card__panels')
    panels.append(...sections.map(section => renderSection(document, section, result, { heading, sourceBase })))
    card.append(panels)
  }
  container.replaceChildren(card)
}

export function renderPublicReports(container, result, { heading = 'h2', sourceBase } = {}) {
  const document = container.ownerDocument
  const panel = element(document, 'section', 'rayon-card rayon-card__panel rayon-card__public')
  panel.append(element(document, heading, 'rayon-card__section-title', 'Что пишут люди'))
  if (!result.items?.length) {
    const emptyMessages = {
      loading: 'Ищем публикации по адресу…',
      unavailable: 'Не удалось загрузить публикации.',
      not_configured: 'Поиск публикаций пока не подключён.',
    }
    const message = emptyMessages[result.status] || 'В доступных источниках публикаций об этом адресе пока нет.'
    panel.append(element(document, 'p', 'rayon-card__note', message))
  } else {
    const note = result.searchStatus === 'unavailable'
      ? 'Показаны сохранённые публикации. Поиск временно недоступен.'
      : 'Сообщения авторов на дату публикации.'
    panel.append(element(document, 'p', 'rayon-card__note', note))
    if (result.items.every(item => item.scope === 'district')) {
      const limited = ['unavailable', 'not_configured'].includes(result.searchStatus)
      panel.append(element(document, 'p', 'rayon-card__note', limited
        ? 'В подборке нет публикаций по этому адресу.'
        : 'По этому адресу публикаций пока не нашли.'))
    }
    const lead = element(document, 'ul', 'rayon-card__lead')
    const highlighted = result.items.find(item => item.id === result.brief?.itemId)
    const first = highlighted || result.items[0]
    lead.append(publicReport(document, first, {
      topic: highlighted ? result.brief.topic : undefined,
      heading: heading === 'h3' ? 'h4' : 'h3',
      sourceBase,
    }))
    panel.append(lead)
    if (result.items.length > 1) {
      const disclosure = element(document, 'details', 'rayon-card__details')
      const list = element(document, 'ul', 'rayon-card__evidence')
      for (const item of result.items.filter(item => item.id !== first.id)) list.append(publicReport(document, item, { sourceBase }))
      disclosure.append(element(document, 'summary', '', 'Другие публикации'), list)
      panel.append(disclosure)
    }
  }
  if (result.partial) panel.append(element(document, 'p', 'rayon-card__availability', 'Часть источников сейчас недоступна.'))
  container.replaceChildren(panel)
}

export function mountAnalysisCard(container, { address, apiBase = '', autoLoad = true, onAddressSelect }) {
  mountedCards.get(container)?.()
  const base = apiBase.replace(/\/+$/, '')
  const document = container.ownerDocument
  const panel = element(document, 'section', 'rayon-card rayon-card--mounted')
  const heading = element(document, 'h2', 'rayon-card__title', 'О доме и районе')
  const button = element(document, 'button', 'rayon-card__button', 'Показать сведения')
  button.type = 'button'
  const status = element(document, 'p', 'rayon-card__status')
  status.setAttribute('role', 'status')
  const results = element(document, 'div', 'rayon-card__results')
  const reports = element(document, 'div', 'rayon-card__reports')
  const controls = element(document, 'div', 'rayon-card__controls')
  controls.append(heading, button)
  const layout = element(document, 'div', 'rayon-card__layout')
  layout.append(reports, results)
  const suggestions = element(document, 'ul', 'rayon-card__suggestions')
  panel.append(controls, status, suggestions, layout)
  container.replaceChildren(panel)

  let request
  function dispose() {
    request?.abort()
    button.removeEventListener('click', load)
    if (mountedCards.get(container) === dispose) mountedCards.delete(container)
    panel.remove()
  }
  mountedCards.set(container, dispose)

  const propertyAddress = typeof address === 'string' ? address.trim() : ''
  if (!propertyAddress) {
    button.hidden = true
    status.textContent = 'В объявлении не указан адрес дома.'
    return dispose
  }
  if (onAddressSelect) heading.textContent = propertyAddress
  button.addEventListener('click', load)
  if (autoLoad) load()
  return dispose

  function postAddress(path, signal) {
    return fetch(base + path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ address: propertyAddress }),
      signal,
    })
  }

  async function loadAnalysis(signal) {
    try {
      const response = await postAddress('/api/address-analysis', signal)
      if (signal.aborted) return false
      if (!response.ok) {
        const messages = {
          400: onAddressSelect ? 'Проверьте адрес дома.' : 'Проверьте адрес дома в объявлении.',
          404: onAddressSelect ? 'Адрес не найден в открытых районах.' : 'По этому адресу пока нет сведений.',
          422: 'Уточните номер корпуса или строения.',
        }
        status.textContent = messages[response.status] || 'Сервис временно недоступен. Попробуйте ещё раз.'
        if (response.status === 422 || (onAddressSelect && response.status === 404)) {
          const data = await response.json()
          if (!signal.aborted && Array.isArray(data.suggestions)) {
            for (const suggestion of data.suggestions.slice(0, 3)) {
              const candidate = typeof suggestion === 'string' ? suggestion : suggestion?.address
              if (!candidate) continue
              const row = element(document, 'li')
              if (onAddressSelect) {
                const option = element(document, 'button', 'button quiet', candidate)
                option.type = 'button'
                option.addEventListener('click', () => onAddressSelect(candidate))
                row.append(option)
              } else {
                row.textContent = candidate
              }
              suggestions.append(row)
            }
          }
        }
        return !(response.status in messages)
      }
      const result = await response.json()
      if (signal.aborted) return false
      if (onAddressSelect && result.address) heading.textContent = result.address
      renderAnalysisCard(results, result, { heading: 'h3', sourceBase: base })
      status.textContent = result.status === 'no_data' ? 'Сведений по адресу нет.' : 'Сведения загружены.'
      status.classList.add('rayon-card__visually-hidden')
      return result.modelStatus === 'unavailable'
    } catch {
      if (signal.aborted) return false
      status.textContent = 'Не удалось загрузить сведения. Попробуйте ещё раз.'
      return true
    } finally {
      if (!signal.aborted) results.removeAttribute('aria-busy')
    }
  }

  async function loadReports(signal) {
    function display(result) {
      renderPublicReports(reports, result, { heading: 'h3', sourceBase: base })
    }
    try {
      const response = await postAddress('/api/public-reports', signal)
      if (signal.aborted) return false
      if (response.ok) {
        const result = await response.json()
        if (signal.aborted) return false
        display(result)
        return result.status === 'unavailable' || result.searchStatus === 'unavailable'
      }
      if ([400, 404, 422].includes(response.status)) {
        reports.replaceChildren()
        return false
      }
    } catch {
      if (signal.aborted) return false
    }
    display({ status: 'unavailable' })
    return true
  }

  async function load() {
    const controller = new AbortController()
    request = controller
    button.disabled = true
    if (autoLoad) button.hidden = true
    suggestions.replaceChildren()
    status.classList.remove('rayon-card__visually-hidden')
    status.textContent = 'Подбираем сведения по адресу…'
    results.setAttribute('aria-busy', 'true')
    renderPublicReports(reports, { status: 'loading' }, { heading: 'h3' })
    const [retryAnalysis, retryReports] = await Promise.all([
      loadAnalysis(controller.signal),
      loadReports(controller.signal),
    ])
    if (controller.signal.aborted) return
    button.disabled = false
    button.hidden = !retryAnalysis && !retryReports
    button.textContent = 'Повторить'
    request = undefined
  }
}
