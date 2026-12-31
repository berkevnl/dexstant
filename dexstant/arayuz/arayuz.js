const $ = id => document.getElementById(id)
const api = () => window.pywebview?.api
const body = document.body, log = $('log')
const calm = matchMedia('(prefers-reduced-motion: reduce)')
let shortcut = null, windowKey = null, voice = 'loading', wake = true, account = null, turn = null, muted = false
const state = () => body.dataset.state
const free = () => ['idle', 'listening'].includes(state())  // dinlerken yazılabilir de
const logo = id => {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), letter = id.startsWith('harf:') && id.slice(5)
  s.setAttribute('viewBox', BOX[id] || '0 0 24 24')
  s.setAttribute('class', `logo ${letter ? 'harf' : id}`)
  s.innerHTML = letter ? '<circle cx="12" cy="12" r="11"/><text x="12" y="16.500" text-anchor="middle"></text>' : id === 'gemini' ? geminiLogo() : `<path ${id === 'gemma' ? 'fill-rule="evenodd"' : ''} d="${LOGO[id]}"/>`
  if (letter) s.lastElementChild.textContent = letter
  return s
}
const icon = id => { const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); s.innerHTML = `<use href="#i-${id}"/>`; return s }

const STATUS = { loading: 'Hazırlanıyor', idle: 'Hazır', listening: 'Dinliyorum', thinking: 'Yapıyorum', confirm: 'Onay bekliyor' }

function setState(s) {
  body.dataset.state = s
  const busy = s === 'thinking'
  body.classList.toggle('mesgul', busy)
  $('status').textContent = L(muted && s === 'listening' ? 'Mikrofon kapalı' : STATUS[s])
  $('onay').inert = s !== 'confirm'
  const was = $('text').disabled
  $('text').disabled = s === 'confirm' || s === 'loading'
  if (was && !$('text').disabled && document.activeElement === body && $('karsilama').hidden && !body.classList.contains('secim')) $('text').focus()
  $('go').setAttribute('aria-label', L(busy ? 'Durdur' : 'Gönder'))
  $('model').disabled = !free()
  if (!free()) closeMenu()
  $('mic').disabled = voice !== 'ready' || !['idle', 'listening'].includes(s)
  $('mic').querySelector('use').setAttribute('href', s === 'listening' ? '#i-stop' : '#i-konus')
  $('mic').title = L(s === 'listening' ? 'Dinlemeyi bırak' : 'Tıklayıp konuşun')
  $('mic').setAttribute('aria-label', $('mic').title)
  showLink(s)
}

function showVoice() {
  $('wake').disabled = voice !== 'ready'
  $('voice-note').hidden = voice === 'ready' && !!shortcut  // kısayol giriş ekranında yazar
  $('voice-note').textContent = voice === 'loading' ? L('Hazırlanıyor') : voice === 'ready' ? (shortcut ? L('Kısayol: {0}', shortcut) : L('Kısayollar dolu, ses düğmesine tıklayarak konuşun')) : L('Bu kurulumda ses paketleri yok')
  if ($('kisayol')) $('kisayol').textContent = voice === 'ready' && shortcut ? L('Konuşmak için {0}', shortcut) : ''
  if ($('ac-kapa')) $('ac-kapa').textContent = windowKey ? L('Bu pencereyi açıp kapatmak için {0}', windowKey) : ''
  setState(state())
  showLessons()
}

const empty = $('bos'), home = $('ana')  // ilk ekran
const toEnd = () => log.scrollTo({ top: log.scrollHeight, behavior: calm.matches ? 'auto' : 'smooth' })
function newTurn(text) {
  greeting.leave()
  $('bos')?.remove()
  turn = document.createElement('article')
  turn.className = 'tur'
  log.append(turn)
  while (log.children.length > 50) log.firstElementChild.remove()
  if (!text) return
  add('h2', text)
  const b = document.createElement('button'), icon = name => { b.innerHTML = `<svg><use href="#${name}"/></svg>` }
  b.type = 'button'
  b.className = 'kopya'
  b.title = L('Mesajı kopyala')
  b.setAttribute('aria-label', b.title)
  icon('i-kopya')
  b.onclick = async () => {
    if (!await copyText(text)) return
    b.classList.add('oldu')
    b.setAttribute('aria-label', L('Kopyalandı'))
    icon('i-check')
    clearTimeout(b.back)
    b.back = setTimeout(() => { b.classList.remove('oldu'); b.setAttribute('aria-label', b.title); icon('i-kopya') }, 1500)
  }
  turn.append(b)
  toEnd()
}
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true } catch {}  // izin yoksa eski yol
  const box = document.createElement('textarea'), was = document.activeElement
  box.value = text
  box.style.cssText = 'position:fixed;opacity:0'
  document.body.append(box)
  box.select()
  const done = document.execCommand('copy')
  box.remove()
  was?.focus()
  return done
}
const MIN_SHOW = 450  // anlık işler de görülebilsin; bilgisayardaki işi bekletmez
let active = null, rowAt = 0, waiting = [], timer = 0
function step(s) { waiting.push(s); pump() }
function pump(now = false) {
  clearTimeout(timer)
  while (waiting.length) {
    const left = active && active.dataset.kind !== 'think' ? rowAt + MIN_SHOW - performance.now() : 0
    if (left > 0 && !now) { timer = setTimeout(pump, left); return }
    showStep(waiting.shift())
  }
}
// Sohbette yalnızca işi anlatan adımlar kalır; bekleme, pencereye geçme, enter gibi ara hareketler sürerken görünür, bitince silinir
const PASSING = ['hand', 'wait', 'use_window', 'look', 'minimize_others', 'hover', 'scroll']
const RETRIED = ['click', 'double_click', 'right_click', 'type_text', 'press_key', 'open_app', 'open_url', 'web_search', 'drag']
const isPassing = (kind, text) => PASSING.includes(kind) || kind === 'press_key' && /: (?:(?:shift\+)?tab|enter|esc|space|backspace|delete|up|down|left|right|home|end|pageup|pagedown|ctrl\+[altn])$/i.test(text)
function think(li, text) {
  if (li.dataset.kind === 'think' && li.dataset.text === text) return  // aynı düşünme sürüyor: süre baştan başlamasın
  li.className = 'suruyor'
  li.dataset.kind = 'think'
  li.dataset.text = text
  li.dataset.since = performance.now()
  clock ||= setInterval(tickThink, 250)
  li.querySelector('.is').innerHTML = DRAW.think
  li.lastElementChild.textContent = text
}
let clock = 0
function tickThink() {  // düşünürken geçen süre; yalnızca düşünme sürerken çalışır
  if (active?.dataset.kind !== 'think') { clearInterval(clock); clock = 0; return }
  const s = Math.floor((performance.now() - active.dataset.since) / 1000)
  if (s > 0) active.lastElementChild.textContent = `${active.dataset.text}, ${L('{0} sn', s)}`
}
function showStep({ kind, text, state: s }) {
  if (s !== 'start' && !active) return
  if (!active) {
    if (!turn) newTurn('')
    let ul = turn.lastElementChild
    if (ul?.tagName !== 'UL') turn.append(ul = document.createElement('ul'))
    active = document.createElement('li')
    active.innerHTML = '<span class="sembol"><svg class="is" viewBox="0 0 20 20"></svg><svg class="son" viewBox="0 0 20 20"><path pathLength="1"/></svg></span><span></span>'
    ul.append(active)
    toEnd()
  }
  if (s === 'start' && kind === 'think') { think(active, text); rowAt = performance.now(); return }
  if (s !== 'start' && isPassing(kind, text)) return think(active, L('Düşünüyor'))
  active.lastElementChild.textContent = text
  if (s === 'start') {
    if (kind === 'hand') active.lastElementChild.append(textButton('Devam et', () => api()?.resume(), 'surdur'))
    active.dataset.kind = kind
    active.className = 'suruyor'
    active.querySelector('.is').innerHTML = DRAW[kind] || DRAW.think
    rowAt = performance.now()
  } else {
    active.querySelector('.son path').setAttribute('d', s === 'done' ? 'M4.5 10.5l3.5 3.5 7.5-8' : 'M6 6l8 8M14 6l-8 8')
    active.className = s === 'done' ? 'bitti' : 'olmadi'
    if (s === 'done') {
      for (const old of [...active.parentElement.querySelectorAll('.olmadi')]) if (RETRIED.includes(old.dataset.kind)) old.remove()  // başka yoldan başarıldı; silme gibi işlerin hatası görünür kalır
      const before = active.previousElementSibling
      if (kind === 'type_text' && before?.dataset.kind === 'click') before.remove()  // yazmak için kutuya tıklamak ayrı adım sayılmaz
    }
    active = null
  }
}
function settle(all) {  // cevap ya da soru gelince bekleyen adımlar hemen yerine oturur
  pump(true)
  if (active && (all || active.dataset.kind === 'think')) {
    const ul = active.parentElement
    active.remove()
    if (!ul.children.length) ul.remove()
    active = null
  }
}

function add(tag, text) {
  if (!turn) newTurn('')
  const el = document.createElement(tag)
  el.textContent = text
  turn.append(el)
  toEnd()
}

// Modelin cevabındaki biçim: madde, numara, başlık, kalın, eğik, kod. Metin hiçbir zaman HTML olarak okunmaz
const INLINE = /`([^`\n]+)`|\*\*(?=\S)([^\n]*?\S)\*\*|__(?=\S)([^\n]*?\S)__|(?<![\w*])\*(?=[^\s*])([^*\n]*[^\s*])\*(?![\w*])|(?<![\w_])_(?=[^\s_])([^_\n]*[^\s_])_(?![\w_])|\[([^\]\n]+)\]\((https?:[^\s)]+)\)/
function inline(text) {
  const out = []
  for (let m; (m = INLINE.exec(text));) {
    if (m.index) out.push(text.slice(0, m.index))
    const [all, code, bold, bold2, slant, slant2, name, url] = m
    if (url) out.push(name === url ? url : `${name} (${url})`)
    else {
      const el = document.createElement(code ? 'code' : bold || bold2 ? 'strong' : 'em')
      el.append(...(code ? [code] : inline(bold || bold2 || slant || slant2)))
      out.push(el)
    }
    text = text.slice(m.index + all.length)
  }
  if (text) out.push(text)
  return out
}
function formatted(text) {
  const out = [], lines = String(text).replace(/\r/g, '').split('\n')
  const block = (tag, content, className) => { const el = document.createElement(tag); if (className) el.className = className; el.append(...content); return el }
  let lists = [], para = []  // açık listeler: [girinti, öğe]
  const close = () => { if (para.length) out.push(block('p', inline(para.join('\n')))); para = [] }
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i], item = /^(\s*)(?:[-*•+]|(\d{1,3})[.)])\s+(.+)$/.exec(line)
    if (/^\s*```/.test(line)) {
      const code = []
      while (++i < lines.length && !/^\s*```/.test(lines[i])) code.push(lines[i])
      close()
      lists = []
      out.push(block('pre', [block('code', [code.join('\n')])]))
    } else if (item) {
      close()
      const deep = item[1].replace(/\t/g, '    ').length, tag = item[2] ? 'OL' : 'UL'
      while (lists.length && (deep < lists.at(-1)[0] || deep === lists.at(-1)[0] && lists.at(-1)[1].tagName !== tag)) lists.pop()
      if (!lists.length || deep > lists.at(-1)[0]) {
        const list = block(tag, [])
        if (item[2] && item[2] !== '1') list.start = Number(item[2])
        lists.length && lists.at(-1)[1].lastElementChild ? lists.at(-1)[1].lastElementChild.append(list) : out.push(list)
        lists.push([deep, list])
      }
      lists.at(-1)[1].append(block('li', inline(item[3])))
    } else if (!line.trim()) close()
    else {
      const head = /^#{1,6}\s+(.+)$/.exec(line)
      if (lists.length && /^\s+/.test(line) && !para.length) { lists.at(-1)[1].lastElementChild.append(' ', ...inline(line.trim())); continue }  // maddenin devamı
      lists = []
      if (head) { close(); out.push(block('p', inline(head[1]), 'baslik')) }
      else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) close()
      else para.push(line)
    }
  }
  close()
  return out
}

const FEW = 10  // bugün bu kadar ya da daha az ücretsiz istek kalınca ünlem çıkar
let using = null  // { provider, id, title, left }
function showModel(m) {
  using = m
  const few = m?.left != null && m.left <= FEW
  $('model-logo').replaceChildren(...(m ? [logo(m.provider === 'openrouter' ? maker(m.id) : m.provider === 'ollama' ? 'qwen' : m.provider === 'antigravity' ? 'gemini' : m.provider === 'openai' ? 'chatgpt' : m.provider === 'claude_code' ? 'claude' : m.provider)] : []))
  $('model-full').textContent = !m ? '' : m.provider === 'ollama' ? L('Yerelde') : m.title
  $('az').hidden = !few
  $('model').title = few ? leftText(m.left) : ''
  $('model').setAttribute('aria-label', [account || L('Model seç'), m?.title, few && leftText(m.left)].filter(Boolean).join(', '))
}
const leftText = n => n > 0 ? L('Bugün {0} ücretsiz istek kaldı', n) : L('Bugünkü ücretsiz istekler bitti')

const ON = {
  state: setState,
  muted: on => { muted = on; setState(state()) },
  heard: t => { settle(true); closeModels(); newTurn(t) },
  step,
  reply: t => { settle(true); add('div', ''); turn.lastElementChild.className = 'cevap'; turn.lastElementChild.append(...formatted(t)); toEnd() },
  took: ({ thought }) => {
    settle(true)
    if (!turn || thought < 0.1) return
    add('p', L('{0} sn düşündü', tr(thought)))
    turn.lastElementChild.className = 'sure'
  },
  question: t => { settle(false); add('p', t) },
  aside: t => { settle(true); if (!turn) newTurn(''); add('p', t); turn.lastElementChild.className = 'sure'; toEnd() },  // cevabın yanına düşülen not
  notice: t => { if (welcome()) { said = t; return showLink(state()) } settle(true); closeModels(); newTurn(''); add('p', t) },
  voice: v => { voice = v ? 'ready' : 'missing'; showVoice(); drawSound(); if (body.classList.contains('secim') || body.dataset.sayfa === '3') loadSound() },
  mic_level: d => showLevel(d),
  enrol: d => showEnrol(d),
  enrol_level: d => { hearTrace(d); $('tanit-duzey').classList.toggle('duydu', d.speech); $('tanit-duzey').firstElementChild.style.transform = `scaleX(${d.level})` },
  stranger: () => { if (body.dataset.sayfa === '4' && phrase && !phraseNote) $('ders-ses').textContent = L('Bu ses tanınmadı. Mikrofona biraz yaklaşıp yeniden deneyin.') },
  keys: names => { shortcut = names.talk; windowKey = names.window; showVoice(); if (body.classList.contains('secim')) loadKeys() },
  write: () => { if (!welcome() && !body.classList.contains('secim')) $('text').focus() },
  mic: v => { wake = v; $('wake').setAttribute('aria-checked', v && !!phrase) },
  account: a => {
    account = a
    $('model-name').textContent = a || L('Model seç')
    if (!a) showModel(null)
    refresh()
  },
  model: showModel,
  marks: on => { $('sil').hidden = !on },  // ekranda çizim ya da yazı varken görünür
  saved_job: ({ name, state: s }) => {
    if (s === 'start') { add('p', ''); turn.lastElementChild.className = 'kayitli' }
    const line = turn?.querySelector('.kayitli')
    if (line) line.textContent = L(s === 'start' ? 'Kayıtlı iş “{0}” yapılıyor' : s === 'done' ? 'Kayıtlı iş “{0}” yapıldı' : 'Kayıtlı iş “{0}” tamamlanamadı', name)
  },
  timed_job: ({ name, state: s }) => {
    if (s === 'start') { settle(true); newTurn(''); add('p', ''); turn.lastElementChild.className = 'kayitli' }
    const line = turn?.querySelector('.kayitli')
    if (line) line.textContent = L(s === 'start' ? 'Zamanlanmış iş “{0}” yapılıyor' : s === 'done' ? 'Zamanlanmış iş “{0}” yapıldı' : 'Zamanlanmış iş “{0}” tamamlanamadı', name)
  },
  timed: () => loadTimed(),
  update: showUpdate,
  memory: () => { if (body.classList.contains('secim')) loadMemory() },
  history: () => { if (body.classList.contains('secim')) loadHistory() },
  jobs: () => loadJobs(),
  chat: () => { if (!welcome()) { closeModels(); toText() } },  // bildirime tıklandı
  settings: part => { if (!welcome()) openModels(part) },  // tepsi menüsünden
  lesson: tick,
  unheard: text => { if (body.dataset.sayfa === '4' && phrase && !phraseNote) $('ders-ses').textContent = L('“{0}” diye duydum. Yeniden deneyin ya da başka söz yazın.', text) },
  voice_pull: p => { if (info?.speech) { info.speech.percent = p; renderModels() } if (p == null) refresh() },
  gpu: p => { sound.gpu = { ...sound.gpu, percent: p }; drawCard(); if (p == null && choosing()) loadSound() },
  pull: p => { pulling = p; renderModels(); if (!p && choosing()) refresh() },
}
window.dexstant = (kind, data) => ON[kind]?.(data)

// Komut
$('text').oninput = () => { const any = !!$('text').value.trim(); if (any && !body.classList.contains('dolu')) api()?.awake?.(); body.classList.toggle('dolu', any) }
$('form').onsubmit = e => {
  e.preventDefault()
  if (body.classList.contains('mesgul')) { if (e.submitter === $('go') && !$('text').value.trim() || document.activeElement === $('go')) api()?.stop(); return }
  const t = $('text').value.trim()
  if (!t || !free()) return
  $('text').value = ''
  $('text').oninput()
  api()?.submit(t)
}
$('yes').onclick = () => api()?.answer(true)
$('no').onclick = () => api()?.answer(false)
$('mic').onclick = () => api()?.talk()
let phrase = '', phraseNote = ''  // kullanıcının yazdığı seslenme sözü
const PHRASE_NOTES = { short: 'Bu söz çok kısa, konuşurken kendiliğinden açılabilir', bad: 'Yalnızca harf kullanın, en çok dört kelime', command: 'Bu söz bir komut, başka söz yazın' }
function showPhrase() {
  $('wake').setAttribute('aria-checked', wake && !!phrase)
  $('wake-ad').textContent = phrase ? L('“{0}” deyince dinle', phrase) : L('Seslenince dinle')
  $('soz-not').textContent = L(PHRASE_NOTES[phraseNote] || 'Söyleyince dinlemeye başlar. “Hey” ile başlarsa daha az karışır.')
  $('ders-ses').textContent = PHRASE_NOTES[phraseNote] ? L(PHRASE_NOTES[phraseNote]) : voice === 'loading' ? L('Ses hazırlanıyor, birazdan deneyebilirsiniz.') : voice !== 'ready' ? L('Bu kurulumda ses paketleri yok.') : phrase ? L('Şimdi “{0}” deyin, dinleme açılır.', phrase) : L('Bir söz yazıp Enter’a basın, sonra yüksek sesle söyleyin.')
  for (const box of [$('soz'), $('ders-soz')]) {
    box.setAttribute('aria-invalid', !!phraseNote)
    if (!phraseNote && box !== document.activeElement) box.value = phrase
  }
}
async function savePhrase(box) {
  const typed = box.value.trim()
  if (typed !== phrase) $('dersler').querySelector('[data-ders="wake"]').classList.remove('tamam')
  phraseNote = typed === phrase ? '' : await api()?.set_wake_phrase(typed) || ''
  if (!phraseNote) phrase = await api()?.wake_phrase() ?? typed
  showPhrase()
}
for (const box of [$('soz'), $('ders-soz')]) {
  box.onchange = () => savePhrase(box)
  box.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); box.blur() } }
}
$('wake').onclick = () => phrase ? api()?.set_mic(!wake) : $('soz').focus()
$('ask').onclick = () => { const on = $('ask').getAttribute('aria-checked') !== 'true'; $('ask').setAttribute('aria-checked', on); if (info) info.ask = on; api()?.set_asks(on) }
$('gecis').onclick = () => { const on = $('gecis').getAttribute('aria-checked') !== 'true'; $('gecis').setAttribute('aria-checked', on); if (info) info.switch = on; api()?.set_switches(on) }
$('web').onclick = () => { const on = $('web').getAttribute('aria-checked') !== 'true'; $('web').setAttribute('aria-checked', on); if (info) info.web = on; api()?.set_web(on) }
$('min').onclick = () => api()?.minimize()
$('close').onclick = () => api()?.close()
addEventListener('keydown', e => { if (reading) return readKeys(e); if (e.key === 'Escape') { if (!$('menu').hidden) { closeMenu(); return $('model').focus() } const list = closeLanguages(); if (list) return list.focus(); closeModels(); api()?.stop() } })
// Pencere öne gelince WebView ilk düğmeyi (dişli) seçiyor; kullanıcı dokunmadıysa imleç yazı kutusunda beklesin
let touched = false
for (const kind of ['keydown', 'pointerdown']) addEventListener(kind, () => { touched = true }, true)
addEventListener('blur', () => { touched = false })
function toText() { if (!welcome() && !body.classList.contains('secim') && !$('text').disabled) $('text').focus() }
document.addEventListener('focusin', e => { if (!touched && e.target.closest('header') && !body.classList.contains('secim')) { e.target.blur(); toText() } })
function open() {  // açılış hareketi
  if (body.classList.contains('acik')) return
  body.classList.add('acik')
  greeting.play()
}
// Bilgisayar yavaşken "hazır" haberi sayfa dinlemeye başlamadan gelebiliyor ya da ilk soru cevapsız kalabiliyor: başlayana dek yeniden denenir
let begun = false
async function begin() {
  if (begun || !api()?.first_time) return
  const [language, first, said, look] = await Promise.all([api().language(), api().first_time(), api().wake_phrase(), api().theme?.()])
  if (begun) return
  begun = true
  phrase = said || phrase
  theme = look || theme
  clearInterval(begin.again)
  setLanguage(language || 'tr')
  api().version?.().then(v => { $('surum').textContent = v ? 'v' + v : '' })
  if (first) showWelcome()
  loadJobs()
  loadTimed()
  api().ready()
  if (!welcome()) $('text').focus()
  requestAnimationFrame(open)
}
begin.again = setInterval(begin, 1000)
addEventListener('pywebviewready', begin)
setTimeout(open, 1500)

// Güncelleme: yeni yayın bulununca dişlinin yanında görünür; tıklayınca iner, yerine konur ve yeniden açılır
function showUpdate({ state: s, version, percent, why }) {
  const b = $('guncelle'), text = b.querySelector('span')
  b.hidden = false
  b.disabled = s !== 'new' && s !== 'error'
  text.className = s === 'loading' ? 'yuzde' : ''
  text.textContent = s === 'loading' ? `%${percent}` : L({ new: 'Güncelle', waiting: 'Sırada', opening: 'Yeniden açılıyor', error: 'Yeniden dene' }[s])
  b.title = why || L(s === 'waiting' ? 'Süren iş bitince Dexstant {0} açılacak' : 'Dexstant {0} çıktı. Tıklayınca indirilir ve yeniden açılır.', version)
  b.setAttribute('aria-label', `${text.textContent}. ${b.title}`)
  if (why && !body.classList.contains('mesgul') && !welcome()) ON.notice(why)
}
$('guncelle').onclick = () => api()?.update()

// Kısayollar: düğmeye basılır, yeni tuşlara basılır
let reading = null, keyNames = null
async function loadKeys() { keyNames = await api()?.shortcuts() || keyNames; if (!reading) drawKeys() }
function drawKeys() {
  for (const b of document.querySelectorAll('[data-tus]')) {
    const on = reading === b.dataset.tus
    b.textContent = on ? L('Tuşlara basın') : keyNames?.names[b.dataset.tus] || L('Yok')
    b.classList.toggle('okuyor', on)
  }
  $('tus-sifirla').hidden = !keyNames?.custom.length
}
function readShortcut(which) {
  if (reading === which) return stopReading()
  reading = which
  $('tus-not').textContent = L('Ctrl, Alt ve Shift’ten ikisiyle bir harf, rakam ya da boşluk. Vazgeçmek için Esc.')
  api()?.read_shortcut(true)
  drawKeys()
}
function stopReading(note = '') {
  if (!reading) return
  reading = null
  $('tus-not').textContent = note
  api()?.read_shortcut(false)
  drawKeys()
}
async function readKeys(e) {
  e.preventDefault()
  e.stopImmediatePropagation()
  if (e.key === 'Escape') return stopReading()
  const code = e.keyCode, key = code === 32 ? 'Space' : code >= 112 && code <= 123 ? 'F' + (code - 111) : code >= 48 && code <= 57 || code >= 65 && code <= 90 ? String.fromCharCode(code) : ''
  if (!key || e.repeat) return
  const which = reading, name = [e.ctrlKey && 'Ctrl', e.altKey && 'Alt', e.shiftKey && 'Shift', key].filter(Boolean).join(' + ')
  const out = await api()?.set_shortcut(which, name)
  if (reading !== which) return
  if (out === 'bad') return  // birleşim eksik: beklemeyi sürdür, kural altta yazıyor
  if (out) { $('tus-not').textContent = L('{0} başka bir yerde kullanılıyor, başka tuşlar deneyin.', name); api()?.read_shortcut(true); return }
  stopReading()
  loadKeys()
}
for (const b of document.querySelectorAll('[data-tus]')) b.onclick = () => readShortcut(b.dataset.tus)
$('tus-sifirla').onclick = async () => { stopReading(); for (const which of [...keyNames.custom]) await api()?.set_shortcut(which, null); loadKeys() }
addEventListener('blur', () => stopReading())

// Kayıtlı işler: solda komutu, sağda içeriği ve adımları
let savedJobs = [], editing = null, removing = null
const JOB_NOTES = { empty: 'Komut ve içerik boş olamaz.', command: 'Bu söz bir komut, başka söz yazın', taken: 'Bu komutla kayıtlı başka bir iş var.', gone: 'Bu iş artık kayıtlı değil.' }
async function loadJobs() { savedJobs = await api()?.jobs?.() || savedJobs; drawHome(); if (!editing) drawJobs() }
function make(tag, className, text) { const el = document.createElement(tag); if (className) el.className = className; if (text) el.textContent = text; return el }
function jobButton(name, icon, act) {
  const b = make('button', 'is-dugme')
  b.type = 'button'
  b.title = L(name)
  b.setAttribute('aria-label', L(name))
  b.innerHTML = `<svg><use href="#${icon}"/></svg>`
  b.onclick = act
  return b
}
function textButton(name, act, className = '') { const b = make('button', className, L(name)); b.type = 'button'; b.onclick = act; return b }
function drawJobs(focus) {
  $('is-yok').hidden = savedJobs.length > 0
  $('is-liste').replaceChildren(...savedJobs.map(j => {
    const li = make('li')
    li.dataset.is = j.id
    if (editing === j.id) { li.append(jobForm(j)); return li }
    const left = make('b', '', j.phrase), right = make('div', 'is-ic'), goal = make('span', '', j.goal), tools = make('div', 'is-arac')
    left.title = j.phrase
    goal.title = j.goal
    right.append(goal)
    if (j.steps.length) { const steps = make('small', '', j.steps.join(', ')); steps.title = j.steps.join('\n'); right.append(steps) }
    if (removing === j.id) tools.append(textButton('Sil', async () => { await api()?.delete_job(j.id); removing = null; await loadJobs(); $('b-isler').querySelector('.is-dugme')?.focus() }, 'is-sil'), textButton('Vazgeç', () => { removing = null; drawJobs(j.id) }))
    else tools.append(jobButton('Düzenle', 'i-kalem', () => { editing = j.id; removing = null; drawJobs(); $('is-liste').querySelector('input').focus() }), jobButton('Sil', 'i-cop', () => { removing = j.id; drawJobs(j.id) }))
    li.append(left, right, tools)
    return li
  }))
  if (focus) $('is-liste').querySelector(`[data-is="${focus}"] .is-arac button`)?.focus()
}
function jobForm(j) {
  const form = make('form'), field = (name, box, value) => { const l = make('label'); l.append(make('span', '', L(name)), box); box.value = value; form.append(l); return box }
  const phraseBox = field('Komut', make('input'), j.phrase), goal = field('İçerik', make('textarea'), j.goal), steps = field('Adımlar (her satıra bir adım)', make('textarea'), j.steps.join('\n'))
  phraseBox.maxLength = 120
  goal.maxLength = 1000
  goal.rows = 2
  steps.rows = Math.min(8, Math.max(3, j.steps.length))
  const note = make('p'), row = make('div', 'is-arac'), save = textButton('Kaydet', null, 'is-kaydet')
  note.setAttribute('role', 'status')
  save.type = 'submit'
  const leave = () => { editing = null; drawJobs(j.id); loadJobs() }
  row.append(save, textButton('Vazgeç', leave))
  form.append(note, row)
  form.onkeydown = e => { if (e.key === 'Escape') { e.stopPropagation(); leave() } }
  form.onsubmit = async e => {
    e.preventDefault()
    const out = await api()?.save_job(j.id, phraseBox.value, goal.value, steps.value)
    if (out) { note.textContent = L(JOB_NOTES[out] || out); return }
    editing = null
    await loadJobs()
    drawJobs(j.id)
  }
  return form
}

// İlk ekran: sıradaki işler ve tek tıkla yapılan kayıtlı işler. Biri boşsa yerini örnekler doldurur
const EXAMPLES = ['Bugünün haberlerini bul ve özetle', 'Ekranımda ne olduğunu anlat', 'İndirilenler klasörümdeki en eski dosyaları bul', 'Yarın 09:00’da toplantımı hatırlat']
const NEXT = 2, SAVED = 4
function drawHome() {
  const part = (title, rows, more) => { const s = make('section'), top = make('div', 'ana-ust'); top.append(make('h2', '', L(title))); if (more) top.append(more); s.append(top, ...rows); return s }
  const row = (name, act, title) => { const b = make('button', 'ana-is'); b.type = 'button'; b.title = title; b.append(make('b', '', name)); b.onclick = act; return b }
  const next = timedJobs.filter(j => j.on && j.next && new Date(j.next) > new Date()).sort((a, b) => a.next < b.next ? -1 : 1).slice(0, NEXT)
  const kept = savedJobs.slice(-SAVED).reverse()
  const parts = []
  if (next.length) parts.push(part('Sıradaki', next.map(j => { const b = row(goalText(j.goal), () => openModels('zaman'), goalText(j.goal)); b.append(make('small', '', dateText(j.next))); return b })))
  if (kept.length) parts.push(part('Kayıtlı işleriniz', kept.map(j => {
    const b = row(j.phrase, () => { if (free()) api()?.submit(j.phrase) }, j.goal)
    b.insertAdjacentHTML('beforeend', '<svg><use href="#i-yap"/></svg>')
    return b
  }), savedJobs.length > SAVED && textButton('Tümü', () => { jobView = 'kayitli'; drawJobView(); openModels('isler') }, 'ana-tum')))
  if (parts.length < 2) {
    const box = make('div', 'ornek')
    box.append(...EXAMPLES.filter((_, i) => !next.length || i < 3).map(text => {
      const b = make('button', '', L(text))
      b.type = 'button'
      // Hatırlatma kişiye göre değişir: hemen yapılmaz, düzeltilsin diye yazı kutusuna gelir
      b.onclick = text === EXAMPLES[3] ? () => { $('text').value = L(text); $('text').oninput(); $('text').focus() } : () => { if (free()) api()?.submit(L(text)) }
      return b
    }))
    parts.push(parts.length ? part('Şunları da isteyebilirsiniz', [box]) : box)
  }
  home.replaceChildren(...parts)
  greeting.rows()
}
document.addEventListener('visibilitychange', () => { if (!document.hidden && empty.isConnected) drawHome() })  // geçen saat ve değişen gün

// İş geçmişi: satıra basınca sonucu ve adımları açılır
let jobView = 'kayitli', past = [], pastOpen = null, pastClearing = false, pastNote = ''
async function loadHistory() { past = await api()?.history?.() || past; drawHistory() }
function drawJobView() {
  segments($('is-sec'), 'İşler', [['kayitli', 'Kayıtlı'], ['zaman', 'Zamanlanmış'], ['gecmis', 'Geçmiş']], jobView, v => { jobView = v; pastClearing = false; drawJobView(); drawHistory() })
  $('is-kayitli').hidden = jobView !== 'kayitli'
  $('is-zaman').hidden = jobView !== 'zaman'
  $('is-gecmis').hidden = jobView !== 'gecmis'
}
function drawHistory(focus) {
  $('ge-yok').hidden = past.length > 0
  const wipe = $('ge-temizle')
  wipe.hidden = jobView !== 'gecmis' || !past.length
  wipe.replaceChildren(...pastClearing
    ? [textButton('Hepsini sil', async () => { await api()?.clear_history(); past = []; pastClearing = false; drawHistory(); $('is-sec').querySelector('[aria-checked="true"]')?.focus() }, 'is-sil'), textButton('Vazgeç', () => { pastClearing = false; drawHistory(); wipe.firstElementChild.focus() })]
    : [textButton('Geçmişi temizle', () => { pastClearing = true; drawHistory(); wipe.lastElementChild.focus() })])
  $('ge-liste').replaceChildren(...past.map(j => {
    const li = make('li'), head = make('button', 'ge-bas'), on = pastOpen === j.id, title = goalText(j.goal)
    li.dataset.is = j.id
    head.type = 'button'
    head.setAttribute('aria-expanded', on)
    const state = { ok: 'yapıldı', fail: 'yapılamadı', stopped: 'iptal edildi' }[j.state]
    head.append(make('b', '', title), make('small', j.state === 'fail' ? 'olmadi' : '', [dateText(j.time), j.kind === 'timed' && L('zamanlanmış'), j.state === 'ok' && j.count > 1 ? L('{0} kez yapıldı', j.count) : L(state)].filter(Boolean).join(', ')))
    head.onclick = () => { pastOpen = on ? null : j.id; pastNote = ''; drawHistory(j.id) }
    li.append(head)
    if (!on) return li
    const more = make('div', 'ge-ic'), tools = make('div', 'is-arac'), note = make('p', 'ge-not', pastNote)
    note.setAttribute('role', 'status')
    if (j.reply) { const reply = make('div', 'cevap'); reply.append(...formatted(j.reply)); more.append(reply) }
    if (j.steps?.length) { const steps = make('ol'); steps.append(...j.steps.map(s => make('li', '', s))); more.append(steps) }
    if (j.model) more.append(make('small', '', L('Model: {0}', j.model)))
    if (j.kind !== 'remind') tools.append(textButton('Yeniden yap', async () => { if (await api()?.repeat_history(j.id) === false) note.textContent = L('Şu an başka bir iş sürüyor, bitince yeniden deneyin.') }),
      textButton('Kayıtlı işlere ekle', async () => { const out = await api()?.keep_history(j.id); pastNote = L(out ? JOB_NOTES[out] || out : 'Kayıtlı işlere eklendi.'); note.textContent = pastNote; loadJobs() }))
    tools.append(textButton('Sil', async () => { await api()?.delete_history(j.id); pastOpen = null; await loadHistory(); $('ge-liste').querySelector('button')?.focus() }))
    more.append(tools, note)
    li.append(more)
    return li
  }))
  if (focus) $('ge-liste').querySelector(`[data-is="${focus}"] .ge-bas`)?.focus()
}

// Talimatlar: yazdıkça kaydedilir
let memorySaved = null, memoryTimer = 0
function countMemory() { const n = $('ta-kutu').value.length; $('ta-sayi').textContent = n > 3000 ? n + ' / 4000' : '' }
async function loadMemory() {
  const now = await api()?.memory?.()
  if (now === undefined || (memorySaved !== null && $('ta-kutu').value !== memorySaved)) return  // yazılmakta olanın üstüne gelmesin
  $('ta-kutu').value = memorySaved = now
  $('ta-kutu').readOnly = false  // yüklenmeden yazılan silinmesin
  countMemory()
}
async function saveMemory() {
  clearTimeout(memoryTimer)
  const now = $('ta-kutu').value
  if (memorySaved === null || now === memorySaved) return
  await api()?.set_memory(now)
  memorySaved = now
  $('ta-durum').textContent = L('Kaydedildi')
}
$('ta-kutu').oninput = () => { countMemory(); $('ta-durum').textContent = ''; clearTimeout(memoryTimer); memoryTimer = setTimeout(saveMemory, 700) }
$('ta-kutu').onblur = saveMemory

// Zamanlanmış işler
let timedJobs = [], timedEditing = null, timedRemoving = null, timedDraft = null  // timedDraft: açık formda yazılmakta olan
const TIMED_NOTES = { empty: 'Yapılacak işi yazın.', time: 'Tarihi ve saati kontrol edin.', past: 'Bu zaman geçmiş, ileri bir zaman seçin.', days: 'En az bir gün seçin.', gone: 'Bu iş artık listede değil.' }
const locale = () => ({ tr: 'tr-TR', en: 'en-GB', es: 'es-ES', fr: 'fr-FR', de: 'de-DE', pt: 'pt-BR' })[lang]
const pad = n => String(n).padStart(2, '0'), isoDay = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
const dayName = (n, size = 'short') => new Date(2024, 0, n).toLocaleDateString(locale(), { weekday: size })  // 1 Ocak 2024 pazartesi
function dateText(iso) {
  const d = new Date(iso), days = Math.round((new Date(isoDay(d)) - new Date(isoDay(new Date()))) / 864e5), clock = `${pad(d.getHours())}:${pad(d.getMinutes())}`
  return `${days === 0 ? L('Bugün') : days === 1 ? L('Yarın') : days === -1 ? L('Dün') : d.toLocaleDateString(locale(), { day: 'numeric', month: 'long', ...(d.getFullYear() !== new Date().getFullYear() && { year: 'numeric' }) })} ${clock}`
}
function rhythm(j) {
  if (j.kind === 'daily') return L('Her gün {0}', j.time)
  if (j.kind === 'weekly') return j.days.join() === '1,2,3,4,5' ? L('Hafta içi {0}', j.time) : `${j.days.map(d => dayName(d)).join(', ')} ${j.time}`
  if (j.kind === 'monthly') return L('Her ayın {0}. günü {1}', j.day, j.time)
  if (j.kind === 'every') return j.minutes % 60 ? L('{0} dakikada bir', j.minutes) : L('{0} saatte bir', j.minutes / 60)
  return L('Bir kez')
}
async function loadTimed() {
  const got = await api()?.timed?.()
  if (!got) return
  timedJobs = got.jobs
  drawHome()
  $('acilis').hidden = got.autostart === null
  $('acilis').firstElementChild.setAttribute('aria-checked', !!got.autostart)
  if (timedEditing === null) drawTimed()
}
$('acilis').firstElementChild.onclick = async e => { const b = e.currentTarget; b.setAttribute('aria-checked', !!await api()?.set_autostart(b.getAttribute('aria-checked') !== 'true')) }
$('za-yeni').onclick = () => { timedEditing = ''; timedRemoving = null; drawTimed(); $('za-liste').querySelector('textarea').focus() }
const goalText = goal => goal.replace(/^\s*(?:hatırlat(?:ma)?|remind(?:er)?|recordar|recordatorio|rappel|erinnerung|lembrete)\s*:\s*/i, () => L('Hatırlatma') + ': ')
function drawTimed(focus) {
  if (timedDraft && timedDraft.id !== timedEditing) timedDraft = null
  $('za-yeni').hidden = timedEditing === ''
  $('za-yok').hidden = timedJobs.length > 0 || timedEditing === ''
  const rows = timedJobs.map(j => {
    const li = make('li')
    li.dataset.is = j.id
    if (timedEditing === j.id) { li.append(timedForm(j)); return li }
    const words = make('div', 'is-ic'), name = make('b', '', goalText(j.goal)), tools = make('div', 'is-arac')
    const over = !j.on && j.kind === 'once', failed = j.last && j.ok === false
    const when = j.kind === 'once' ? dateText(`${j.date}T${j.time}:00`) : rhythm(j)
    const state = over ? L(failed ? 'yapılamadı' : 'yapılıyor') : !j.on ? L('durduruldu') : failed ? L('son kez yapılamadı') : ''
    const line = make('small', failed ? 'olmadi' : '', [when, state].filter(Boolean).join(', '))
    name.title = goalText(j.goal)
    line.title = j.result || (j.next ? L('Sıradaki: {0}', dateText(j.next)) : '')
    words.append(name, line)
    li.classList.toggle('sonuk', !j.on)
    if (timedRemoving === j.id) tools.append(textButton('Sil', async () => { await api()?.delete_timed(j.id); timedRemoving = null; await loadTimed(); $('za-yeni').focus() }, 'is-sil'), textButton('Vazgeç', () => { timedRemoving = null; drawTimed(j.id) }))
    else tools.append(jobButton('Düzenle', 'i-kalem', () => { timedEditing = j.id; timedRemoving = null; drawTimed(); $('za-liste').querySelector('textarea').focus() }), jobButton('Sil', 'i-cop', () => { timedRemoving = j.id; drawTimed(j.id) }))
    li.append(words, tools)
    return li
  })
  if (timedEditing === '') { const li = make('li'); li.append(timedForm({ goal: '', kind: 'once' })); rows.unshift(li) }
  $('za-liste').replaceChildren(...rows)
  if (focus) $('za-liste').querySelector(`[data-is="${focus}"] .is-arac button`)?.focus()
}
function timedForm(j) {
  const soon = new Date(Date.now() + 36e5), form = make('form')
  const now = timedDraft ??= { id: j.id || '', goal: goalText(j.goal), kind: j.kind, date: j.date || isoDay(soon), time: j.time || `${pad(soon.getHours())}:00`, days: j.days || [1, 2, 3, 4, 5], day: j.day || soon.getDate(), count: j.minutes ? j.minutes % 60 ? j.minutes : j.minutes / 60 : 1, unit: j.minutes && j.minutes % 60 ? 1 : 60, screen: !!j.screen, on: !j.id || j.on }
  const field = (name, box) => { const l = make('label'); l.append(make('span', '', L(name)), box); return l }
  const input = (type, value, put, more = {}) => { const b = Object.assign(make('input'), { type, value, ...more }); b.oninput = () => put(b.value); return b }
  const choose = (choices, value, pick) => { const b = make('select'); for (const [id, text] of choices) { const o = make('option', '', L(text)); o.value = id; b.append(o) } b.value = value; b.onchange = () => pick(b.value); return b }
  const flip = (name, key) => { const b = make('button', 'acma'); b.type = 'button'; b.setAttribute('role', 'switch'); b.setAttribute('aria-checked', now[key]); b.append(make('span', '', L(name)), make('i')); b.onclick = () => { now[key] = !now[key]; b.setAttribute('aria-checked', now[key]) }; return b }
  const goal = make('textarea'), when = make('div', 'za-zaman'), note = make('p', 'za-uyari'), row = make('div', 'is-arac'), save = textButton('Kaydet', null, 'is-kaydet')
  goal.value = now.goal
  goal.oninput = () => { now.goal = goal.value }
  goal.rows = 2
  goal.maxLength = 1000
  goal.placeholder = L('Örneğin: Bugünün haberlerini bul ve özetle')
  function drawWhen() {
    const out = [field('Ne zaman', choose([['once', 'Bir kez'], ['daily', 'Her gün'], ['weekly', 'Haftanın günleri'], ['monthly', 'Her ay'], ['every', 'Belirli aralıkla']], now.kind, k => { now.kind = k; drawWhen(); when.querySelector('select').focus() }))]
    if (now.kind === 'once') out.push(field('Tarih', input('date', now.date, v => { now.date = v }, { min: isoDay(new Date()) })))
    if (now.kind === 'monthly') out.push(field('Ayın günü', input('number', now.day, v => { now.day = v }, { min: 1, max: 31 })))
    if (now.kind === 'every') out.push(field('Aralık', input('number', now.count, v => { now.count = v }, { min: 1, max: 10080 })), field('Birim', choose([[1, 'dakika'], [60, 'saat']], now.unit, v => { now.unit = +v })))
    else out.push(field('Saat', input('time', now.time, v => { now.time = v })))
    if (now.kind === 'weekly') {
      const days = make('div', 'za-gunler')
      days.setAttribute('role', 'group')
      days.setAttribute('aria-label', L('Haftanın günleri'))
      for (let n = 1; n < 8; n++) {
        const b = make('button', '', dayName(n))
        b.type = 'button'
        b.setAttribute('aria-label', dayName(n, 'long'))
        b.setAttribute('aria-pressed', now.days.includes(n))
        b.onclick = () => { now.days = now.days.includes(n) ? now.days.filter(d => d !== n) : [...now.days, n]; b.setAttribute('aria-pressed', now.days.includes(n)) }
        days.append(b)
      }
      out.push(days)
    }
    when.replaceChildren(...out)
  }
  drawWhen()
  note.setAttribute('role', 'status')
  save.type = 'submit'
  const leave = () => { timedEditing = null; drawTimed(j.id); loadTimed() }
  row.append(save, textButton('Vazgeç', leave))
  if (j.id) row.append(textButton('Şimdi yap', async () => { if (await api()?.run_timed(j.id) === false) note.textContent = L('Şu an başka bir iş sürüyor, bitince yeniden deneyin.'); else leave() }, 'za-simdi'))
  form.noValidate = true
  form.append(field('Yapılacak iş', goal), when, flip('Ekran ve imleç kontrolüyle yap', 'screen'))
  if (j.id && j.kind !== 'once') form.append(flip('Rutin açık', 'on'))
  form.append(note, row)
  form.onkeydown = e => { if (e.key === 'Escape') { e.stopPropagation(); leave() } }
  form.onsubmit = async e => {
    e.preventDefault()
    const out = await api()?.save_timed({ id: j.id || null, goal: goal.value, kind: now.kind, date: now.date, time: now.time, days: now.days, day: +now.day, minutes: Math.round(now.count * now.unit), screen: now.screen })
    if (out) { note.textContent = L(now.kind === 'every' && out === 'time' ? 'Aralık en az 5 dakika, en çok 7 gün olabilir.' : TIMED_NOTES[out] || out); return }
    if (j.id && !now.on) await api()?.switch_timed(j.id, false)
    timedEditing = null
    await loadTimed()
    drawTimed(j.id)
    if (!j.id) $('za-yeni').focus()
  }
  return form
}

// Model seçimi
let info = null, pulling = null, poll = 0
const tr = n => lang === 'en' ? String(n) : String(n).replace('.', ',')
const NOTE = { 'önerilen': 'Sizin için önerilen', uygun: 'Hızlı çalışır', 'yavaş': 'Yavaş çalışır', 'büyük': 'Bu bilgisayara büyük' }
async function openModels(part) {  // ayarlar ekranı
  const first = !body.classList.contains('secim')
  body.classList.add('secim')
  $('konusma').inert = true
  $('models').inert = false
  $('ayar').setAttribute('aria-expanded', true)
  if (first) $('back').focus({ preventScroll: true })
  showPart(part === 'isler' ? 'kayitli' : typeof part === 'string' ? part : part ? 'modeller' : 'genel')
  loadSound()
  loadKeys()
  loadJobs()
  loadHistory()
  loadMemory()
  loadTimed()
  await refresh()
}
const parts = [...document.querySelectorAll('[data-ac]')]
function showPart(name) {  // ayarların bölümleri
  const view = { kayitli: 'kayitli', zaman: 'zaman', gecmis: 'gecmis' }[name]
  if (view) { jobView = view; pastClearing = false; drawJobView(); drawHistory(); name = 'isler' }
  for (const b of parts) {
    const on = b.dataset.ac === name
    b.setAttribute('aria-selected', on)
    b.tabIndex = on ? 0 : -1
    $('b-' + b.dataset.ac).hidden = !on
  }
  $('models').scrollTop = 0
  if (name !== 'ses' && testing) $('dene').click()
  if (name !== 'genel') stopReading()
  if (name !== 'talimat') saveMemory()
}
for (const b of parts) b.onclick = () => showPart(b.dataset.ac)
$('kat-tuslar').ontoggle = () => { if (!$('kat-tuslar').open) stopReading() }
for (const k of document.querySelectorAll('.kat')) k.addEventListener('toggle', () => { if (k.open) k.scrollIntoView({ block: 'nearest', behavior: calm.matches ? 'auto' : 'smooth' }) })
$('bolumler').onkeydown = e => {
  const at = parts.indexOf(document.activeElement), to = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: -1 }[e.key]
  if (to === undefined) return
  e.preventDefault()
  const b = parts.at(to % parts.length)
  showPart(b.dataset.ac)
  b.focus()
}
let installing = null  // kurulum sayfası açılan program: codex ya da claude_code
function install(what) {
  installing = what
  what === 'codex' ? api()?.get_codex() : api()?.get_claude_code()
  refresh()
}
const choosing = () => body.classList.contains('secim') || body.dataset.sayfa === '2'
async function refresh() {
  clearTimeout(poll)
  info = await api()?.models() || info
  renderModels()
  if (!$('menu').hidden) { const at = [...$('menu').children].indexOf(document.activeElement); fillMenu(); $('menu').children[at]?.focus() }
  if (installing && info?.[installing]) { installing = null; renderModels() }
  if (info && (!info.ollama || installing) && choosing()) poll = setTimeout(() => document.hidden ? document.addEventListener('visibilitychange', refresh, { once: true }) : refresh(), 4000)  // kurulan program kendiliğinden görünsün
}
function closeModels() {
  clearTimeout(poll)
  if (!body.classList.contains('secim')) return
  body.classList.remove('secim')
  $('konusma').inert = false
  $('models').inert = true
  $('ayar').setAttribute('aria-expanded', false)
  if (testing) { api()?.test_mic(false); showLevel(null) }
  leaveEnrol()
  stopReading()
}
$('ayar').onclick = () => openModels()
$('sil').onclick = () => { $('sil').hidden = true; api().clear_marks() }

const uses = (id, m) => info.current.provider === id && info.ids[id] === m.id
// Kutunun yanındaki menü: bağlanmış modeller arasında tek tıkla geçiş
function fillMenu() {
  const { current, ids = {}, lists = {}, models } = info, menu = $('menu'), id = current.provider  // yalnızca seçili ailenin modelleri
  const mark = { antigravity: 'gemini', ollama: 'qwen', openai: 'chatgpt', claude_code: 'claude' }[id] || id
  const all = id === 'ollama' ? models.filter(m => m.installed).map(m => ({ ...m, on: current.model === m.id }))
    : (id === 'openrouter' ? router?.models : lists[id] || []) || []
  const ready = all.map(m => ({ title: m.title, mark: id === 'openrouter' ? maker(m.id) : mark, on: m.on ?? uses(id, m), pick: () => choose(id, m.id) }))
  if (id && !ready.some(m => m.on)) ready.unshift({ title: using?.title || account || '', mark: id === 'openrouter' ? maker(ids.openrouter) : mark, on: true })  // liste gelene kadar yalnızca seçili olan
  const item = (role, first, text, act) => { const b = document.createElement('button'), s = document.createElement('span'); b.type = 'button'; b.setAttribute('role', role); b.tabIndex = -1; s.textContent = text; b.append(first, s); b.onclick = () => { closeMenu(); act() }; return b }
  menu.replaceChildren(...ready.map(m => { const b = item('menuitemradio', logo(m.mark), m.title, () => m.on || m.pick()); b.setAttribute('aria-checked', m.on); if (m.on) b.append(icon('check')); return b }))
  if (using?.left != null) {
    const p = document.createElement('p')
    p.textContent = leftText(using.left)
    p.classList.toggle('az', using.left <= FEW)
    menu.append(p)
  }
  const more = item('menuitem', icon('ayar'), L('Başka modele geç'), () => openModels(true))
  more.className = 'yonet'
  menu.append(more)
  return ready.length
}
function closeMenu() { $('menu').hidden = true; $('model').setAttribute('aria-expanded', false) }
$('model').onclick = async () => {
  if (!$('menu').hidden) return closeMenu()
  if (!info) await refresh()
  if (!info || !fillMenu()) return openModels(true)
  $('menu').hidden = false
  $('model').setAttribute('aria-expanded', true)
  ;($('menu').querySelector('[aria-checked="true"]') || $('menu').firstElementChild).focus()
  refresh()
  const id = info.current.provider  // listesi henüz gelmediyse şimdi istenir
  if (id === 'openrouter' && !router?.models?.length) router = await api()?.router() || router
  else if (['chatgpt', 'antigravity', 'claude_code'].includes(id) && !info.lists?.[id]?.length) info.lists[id] = await api()?.account_models(id)
  else return
  if (!$('menu').hidden && info.current.provider === id) fillMenu()
}
$('menu').onkeydown = walkMenu
function walkMenu(e) {  // açılır listelerde ok tuşları
  const all = [...e.currentTarget.querySelectorAll('button')], at = all.indexOf(document.activeElement), to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: -1 }[e.key]
  if (e.key === 'Tab') { closeMenu(); closeLanguages() }
  if (to === undefined) return
  e.preventDefault()
  all.at(to % all.length).focus()
}
addEventListener('pointerdown', e => { if (!e.target.closest('#menu, #model')) closeMenu(); if (!e.target.closest('.dil-sec')) closeLanguages() })
$('back').onclick = closeModels
let router = null, routerOpen = false  // OpenRouter modelleri
async function openRouter() {
  routerOpen = !routerOpen
  renderModels()
  $('openrouter-ac')?.focus()
  if (routerOpen) { router = await api()?.router() || router || { models: [], left: null, failed: true }; renderModels() }
}
const listOpen = {}, listFailed = {}  // hesapların model listeleri
async function openList(id) {
  listOpen[id] = !listOpen[id]
  listFailed[id] = false
  renderModels()
  $(id + '-ac')?.focus()
  if (!listOpen[id] || info.lists[id]?.length) return
  const found = await api()?.account_models(id)
  if (found?.length) info.lists[id] = found
  else listFailed[id] = true
  renderModels()
}
// Codex listesindeki resmî OpenAI tanımlarının kısası (26 Aralık 2026); Gemini'de adın sonundaki düşünme düzeyi
const GPT_NOTE = { 'gpt-6.1-terra': 'Bilgisayar kullanmada güçlü', 'gpt-6.1-sol': 'Günlük işler, önceki nesil', 'gpt-6-astra': 'Zor işler, önceki nesil', 'gpt-6-sol': 'Günlük işler, eski', 'gpt-6-luna': 'Hızlı ve hesaplı', 'gpt-5.6-luna': 'Hızlı, basit işler, eski' }
const CLAUDE_NOTE = [[/haiku/, 'En hızlı, basit işler'], [/sonnet/, 'Hızlı, günlük işler'], [/opus/, 'Güçlü, zor işler'], [/fable/, 'En güçlü, en yavaş']]
const LEVEL = { low: 'Az düşünür', medium: 'Orta düzeyde düşünür', high: 'Çok düşünür, yavaş', xhigh: 'En çok düşünür, en yavaş' }
function opener(b, id, isOpen) {  // düğme değil, altındaki listeyi açan başlık
  b.id = id
  b.className = 'acar'
  b.setAttribute('aria-expanded', isOpen)
  b.append(icon('down'))
}
let keyFor = null  // anahtar kutusu açık olan hesap
function choose(provider, model, key) { if (free()) { said = ''; keyFor = null; closeModels(); api()?.use(provider, model, key) } }
function row(box, mark, title, note, label, act, { using, off } = {}) {
  const d = document.createElement('div'), h = document.createElement('h3'), b = document.createElement('button'), p = document.createElement('p')
  d.className = 'secenek'
  h.textContent = title
  p.textContent = L(note)
  b.append(L(using ? 'Seçili' : label))
  if (using) b.className = 'bagli'
  b.disabled = !!(using || off)
  b.onclick = act
  b.setAttribute('aria-label', `${title}: ${b.textContent}`)
  d.append(logo(mark), h, b, p)
  box.append(d)
  return d
}
function keyForm(id, title) {
  const f = document.createElement('form'), i = document.createElement('input'), go = document.createElement('button'), link = document.createElement('button')
  f.className = 'anahtar'
  Object.assign(i, { id: 'key', type: 'password', autocomplete: 'off', placeholder: L('API anahtarı') })
  i.dataset.id = id
  i.setAttribute('aria-label', L('{0} API anahtarı', title))
  go.textContent = L('Bağlan')
  Object.assign(link, { type: 'button', textContent: L('Anahtar al'), className: 'baglanti', onclick: () => api()?.get_key(id) })
  f.onsubmit = e => { e.preventDefault(); if (i.value.trim()) id === 'elevenlabs' ? connectVoice(i.value.trim()) : choose(id, null, i.value.trim()) }
  f.append(i, go, link)
  return f
}
function toggleKey(id) {  // açılışı nasılsa kapanışı da öyle: kutu solarak yukarı çekilir
  const open = keyFor === id, form = open && $('key')?.form
  keyFor = open ? null : id
  const done = () => { renderModels(); (keyFor ? $('key') : document.querySelector(`[data-anahtar="${id}"]`))?.focus() }
  if (!form) return done()
  form.classList.add('gidiyor')
  setTimeout(() => { if (!keyFor) done() }, 200)
}
function keyLink(id) {
  const b = textLink(keyFor === id ? 'Vazgeç' : 'API anahtarı kullan', () => toggleKey(id))
  b.dataset.anahtar = id
  return b
}
// Bağlanmamış aile: tek "Bağla" düğmesi. Bağlanmış aile: yalnızca "Modeller" oku; seçim alttaki ince satırlardan yapılır
function family(id, title, mark, models, { invite, act, label = 'Bağla', known, isOpen, toggle, before = [] }) {
  const on = info.current.provider === id
  if (!known) return fresh(row($('cloud'), mark, title, invite, label, act))
  const d = row($('cloud'), mark, title, on ? using?.provider === id && using.title || models?.find(m => m.on)?.title || 'Şu an bunu kullanıyorsunuz' : 'Bağlandı', 'Modeller', toggle)
  if (on) d.classList.add('kullanilan')
  opener(d.querySelector('button'), id + '-ac', isOpen)
  if (!isOpen) { shownLists.delete(id); return d }
  const list = document.createElement('div')
  list.className = shownLists.has(id) ? 'alt' : 'alt yeni'
  shownLists.add(id)
  list.append(...before)
  for (const m of models || []) {
    const r = document.createElement('div'), name = document.createElement('span'), note = document.createElement('small'), b = document.createElement('button')
    name.textContent = m.title
    note.textContent = L(m.note || '')
    if (m.hint) note.title = m.hint
    b.type = 'button'
    b.disabled = m.on
    b.append(...(m.on ? [icon('check')] : []), L(m.on ? 'Seçili' : 'Seç'))
    b.setAttribute('aria-label', `${m.title}: ${L(m.on ? 'Seçili' : 'Seç')}`)
    b.onclick = () => choose(id, m.id)
    if (m.mark) r.append(logo(m.mark))
    r.append(name, note, b)
    list.append(r)
  }
  $('cloud').append(list)
  return d
}
// Bağlı bir model varken bağlanmamış bulut hesapları tek satırın altında toplanır
let moreCloud = false
const fresh = d => { d.dataset.yeni = ''; return d }
function foldCloud() {
  const box = $('cloud'), rows = [...box.querySelectorAll(':scope > [data-yeni]')]
  if (welcome() || !rows.length || rows.length === box.querySelectorAll(':scope > .secenek').length && info.current.provider !== 'ollama') return
  const isOpen = moreCloud || rows.some(d => d.querySelector('form, .giris')), b = document.createElement('button')
  b.id = 'cloud-more'
  b.type = 'button'
  b.className = 'daha'
  b.setAttribute('aria-expanded', isOpen)
  b.append(Object.assign(document.createElement('span'), { textContent: L('Başka model bağla ({0})', rows.length) }), icon('down'))
  b.onclick = () => { moreCloud = !isOpen; if (isOpen && rows.some(d => d.querySelector('form'))) keyFor = null; if (isOpen && rows.some(d => d.querySelector('.giris'))) loginOpen = false; renderModels(); $('cloud-more')?.focus() }
  box.append(b, ...rows)
  for (const d of rows) d.hidden = !isOpen
}
function textLink(text, act) { return Object.assign(document.createElement('button'), { type: 'button', textContent: L(text), className: 'baglanti', onclick: act }) }
const keyed = { chatgpt: 'openai', antigravity: 'gemini', claude_code: 'claude' }  // hesabın yanında API anahtarıyla da kullanılabilenler; OpenRouter anahtarını girişte kendisi alır
const KEY_NAME = { openai: 'OpenAI', gemini: 'Gemini', claude: 'Claude' }
function offerKey(d, id) {  // bağlanmamış hesabın altındaki küçük seçenek; anahtar bağlıysa kendi satırı vardır
  const k = keyed[id]
  if (info.keys?.[k]) return
  d.append(keyLink(k))
  if (keyFor === k) d.append(keyForm(k, KEY_NAME[k]))
}
// Bilgisayarda kayıtlı bir anahtar ya da bulut girişi varsa Claude Code'un hangisini kullanacağını kullanıcı seçer
let loginOpen = false
function loginChoice() {
  const s = document.createElement('section'), p = document.createElement('p'), key = info.claude_found === 'key'
  s.className = 'giris'
  p.textContent = L(key ? 'Bilgisayarınızda bir API anahtarı kayıtlı. Claude Code hangisini kullansın?' : 'Bilgisayarınızda bir bulut hesabı ayarlı. Claude Code hangisini kullansın?')
  s.append(p, ...[['account', 'Claude hesabım', 'Aboneliğinizin hakkından düşer'], ['own', key ? 'Kayıtlı API anahtarım' : 'Bulut hesabım', 'Kullandıkça ücret yazılır']].map(([way, name, note]) => {
    const b = document.createElement('button'), n = document.createElement('small')
    b.type = 'button'
    n.textContent = L(note)
    b.setAttribute('aria-pressed', info.claude_login === way)
    b.append(L(name), n)
    b.onclick = () => { if (free()) { said = ''; loginOpen = false; closeModels(); api()?.claude_login(way, info.last?.claude_code) } }
    return b
  }))
  return s
}
const toggleLogin = () => { loginOpen = !loginOpen; renderModels(); document.querySelector('.giris button')?.focus() }
function accountRow(id, title, mark, invite) {  // modelleri hesaptan gelen aile
  const found = info.lists?.[id], before = [], known = info.known?.includes(id), k = keyed[id]
  if (known && !info.keys?.[k]) before.push(keyLink(k), ...(keyFor === k ? [keyForm(k, KEY_NAME[k])] : []))
  const asks = id === 'claude_code' && info.claude_found, undecided = asks && !info.claude_login
  if (known && asks) before.push(...(undecided ? [] : [textLink(loginOpen ? 'Vazgeç' : 'Girişi değiştir', toggleLogin)]), ...(undecided || loginOpen ? [loginChoice()] : []))
  if (!found?.length && !undecided) {
    const p = document.createElement('p')
    p.textContent = L(listFailed[id] ? 'Model listesi alınamadı.' : 'Modeller getiriliyor')
    before.push(p)
    if (listFailed[id]) before.push(textLink('Yeniden bağla', () => choose(id, info.last?.[id])))
  }
  const d = family(id, title, mark, found?.map(m => ({ id: m.id, title: m.title.replace(/^Gemini /, ''), note: id === 'antigravity' ? LEVEL[m.id.split('-').pop()] : id === 'claude_code' ? m.extra ? 'Max ve Ultra’da dahil, Pro’da ek kredi ister' : CLAUDE_NOTE.find(([k]) => k.test(m.id))?.[1] : GPT_NOTE[m.id] || m.about, on: uses(id, m) })),
    { invite, act: undecided ? toggleLogin : () => choose(id, info.last?.[id]), label: undecided && loginOpen ? 'Vazgeç' : 'Bağla', known, isOpen: !!listOpen[id], toggle: () => openList(id), before })
  if (!known) offerKey(d, id)
  if (!known && undecided && loginOpen) d.append(loginChoice())
}
function keyRow(id, title, mark) {  // yalnızca API anahtarıyla çalışan aile
  const found = info.lists?.[id], known = info.keys?.[id] && keyFor !== id, p = document.createElement('p')
  p.textContent = L(listFailed[id] ? 'Model listesi alınamadı.' : 'Modeller getiriliyor')
  const d = family(id, title, mark, found?.map(m => ({ id: m.id, title: m.title.replace(/^Gemini /, ''), note: id === 'openai' && GPT_NOTE[m.id] || '', on: uses(id, m) })),
    { invite: 'API anahtarıyla bağlanın', label: keyFor === id ? 'Vazgeç' : 'Bağla', known, isOpen: !!listOpen[id],
      act: () => toggleKey(id), toggle: () => openList(id),
      before: [...(found?.length ? [] : [p]), textLink('Anahtarı değiştir', () => toggleKey(id))] })
  if (!known) d.querySelector('button').dataset.anahtar = id
  if (info.keys?.[id]) delete d.dataset.yeni  // anahtarı değiştirilen hesap bağlıdır, yerinde kalır
  if (keyFor === id) d.append(keyForm(id, KEY_NAME[id]))
}
// Sesli yanıt: düşünen model değildir, o yüzden model listesine karışmaz
let voiceOpen = false, voiceList = null, voiceNote = '', voiceBusy = false, voiceTrying = false
async function connectVoice(key) {
  if (voiceBusy) return
  voiceBusy = true
  voiceNote = ''
  renderModels()
  const why = await api()?.voice_connect(key) || ''
  voiceBusy = false
  voiceNote = why
  if (!why) { keyFor = null; voiceOpen = true; voiceList = null }
  await refresh()
  if (why) $('key')?.focus()
  else { $('ses-ac')?.focus(); loadVoices() }
}
async function loadVoices() { voiceNote = ''; voiceList = await api()?.voice_options() || null; renderModels() }
function openVoice() {
  voiceOpen = !voiceOpen
  renderModels()
  $('ses-ac')?.focus()
  if (voiceOpen && info.speech.engine === 'elevenlabs') loadVoices()
}
function setVoice(name, value) { info.speech[name] = value; api()?.set_voice(name, value); renderModels() }
async function tryVoice() {
  if (voiceTrying) return api()?.voice_test()  // okurken basılırsa susar
  voiceTrying = true
  voiceNote = ''
  renderModels()
  $('ses-dene')?.focus()
  voiceNote = await api()?.voice_test() || ''
  voiceTrying = false
  renderModels()
  $('ses-dene')?.focus()
}
const mayRead = v => v.on ? 'Seçili' : 'Kapalı'
function useVoice(engine) { info.speech.engine = engine; voiceOpen = true; voiceNote = ''; api()?.set_voice('engine', engine); renderModels(); $('ses-ac')?.focus(); if (engine === 'elevenlabs') loadVoices() }
function voiceOptions(box, d, id, { voices, chosen, save, note, links }) {  // seçili sesin ayarları; ElevenLabs'te ve yerelde aynı
  const v = info.speech
  if (v.on) d.classList.add('kullanilan')
  opener(d.querySelector('button'), 'ses-ac', voiceOpen)
  if (!voiceOpen) { shownLists.delete(id); return }
  const list = document.createElement('div'), on = document.createElement('button'), first = document.createElement('div')
  list.className = shownLists.has(id) ? 'alt' : 'alt yeni'
  shownLists.add(id)
  on.type = 'button'
  on.className = 'acma'
  on.setAttribute('role', 'switch')
  on.setAttribute('aria-checked', !!v.on)
  on.append(Object.assign(document.createElement('span'), { textContent: L('Cevapları sesli oku') }), document.createElement('i'))
  on.onclick = () => { setVoice('on', !v.on); box.querySelector('.acma')?.focus() }
  first.append(on)
  list.append(first)
  if (voices?.length) {
    const pick = document.createElement('div'), sec = document.createElement('div'), go = document.createElement('button')
    sec.className = 'dil-sec'
    sec.id = 'ses-sec'
    dropdown(sec, L('Konuşan ses'), [...(voices.some(o => o[0] === chosen) ? [] : [[chosen, L('Ses seçin')]]), ...voices], chosen, to => { setVoice(save, to); $('ses-sec')?.firstElementChild.focus() })
    go.id = 'ses-dene'
    go.type = 'button'
    go.textContent = L(voiceTrying ? 'Bitir' : 'Dene')
    go.onclick = tryVoice
    pick.append(sec, go)
    list.append(pick)
  }
  if (note) list.append(Object.assign(document.createElement('p'), { textContent: note }))
  list.append(...links)
  box.append(list)
}
function speechRow() {
  const id = 'elevenlabs', v = info.speech || {}, known = v.key && keyFor !== id, using = known && v.engine === id, box = $('speech')
  box.replaceChildren()
  const d = row(box, id, 'ElevenLabs', !known ? 'API anahtarıyla bağlanın' : using ? mayRead(v) : 'Bağlandı', using ? 'Seçenekler' : known ? 'Seç' : keyFor === id ? 'Vazgeç' : 'Bağla',
    using ? openVoice : known ? () => useVoice(id) : () => { voiceNote = ''; toggleKey(id) })
  if (known && !using) return
  if (!known) {
    d.querySelector('button').dataset.anahtar = id
    if (keyFor !== id) return
    const f = keyForm(id, 'ElevenLabs')
    if (voiceBusy) { f.querySelector('button').disabled = true; f.querySelector('button').textContent = L('Deneniyor') }
    d.append(f)
    if (voiceNote) { const e = Object.assign(document.createElement('p'), { textContent: voiceNote, className: 'hata' }); e.setAttribute('role', 'alert'); d.append(e) }
    return
  }
  voiceOptions(box, d, id, { voices: voiceList?.voices.map(o => [o.id, o.title]), chosen: v.id, save: 'id',
    note: voiceNote || voiceList?.problem || (!voiceList ? L('Sesler getiriliyor') : voiceList.left != null ? L('Bu dönem {0} karakter kaldı', tr(voiceList.left)) : ''),
    links: [textLink('Anahtarı değiştir', () => toggleKey(id)), textLink('Anahtarı sil', async () => { await api()?.voice_forget(); voiceOpen = false; voiceList = null; voiceNote = ''; await refresh(); document.querySelector(`[data-anahtar="${id}"]`)?.focus() })] })
}
function localVoiceRow() {
  const v = info.speech || {}, box = $('local-voice'), now = v.percent != null, using = v.local && v.engine === 'local'
  box.replaceChildren()
  const d = row(box, 'harf:S', v.title || '', now ? L('İndiriliyor, %{0}', v.percent) : using ? mayRead(v) : v.local ? 'İndirildi' : L('Sesli yanıt için önerilen, {0} GB', tr(v.size)),
    now ? 'İptal' : using ? 'Seçenekler' : v.local ? 'Seç' : 'İndir', now ? () => api()?.voice_cancel() : using ? openVoice : v.local ? () => useVoice('local') : () => api()?.voice_download())
  if (now) d.append(progressBar(v.percent))
  else if (!v.local) d.append(textLink('Kullanım koşulları', () => api()?.voice_terms()))
  if (using) voiceOptions(box, d, 'local', { voices: v.voices.map(id => [id, L(id[0] === 'F' ? 'Kadın sesi {0}' : 'Erkek sesi {0}', id[1])]), chosen: v.local_id, save: 'local_id', note: voiceNote,
    links: [textLink('Modeli bilgisayardan sil', async () => { await api()?.voice_remove(); voiceOpen = false; voiceNote = ''; await refresh(); $('local-voice').querySelector('button')?.focus() })] })
}
function progressBar(percent) {
  const bar = document.createElement('div'), fill = document.createElement('i')
  bar.className = 'cubuk'
  bar.setAttribute('role', 'progressbar')
  bar.setAttribute('aria-valuenow', percent)
  fill.style.transform = `scaleX(${percent / 100})`
  bar.append(fill)
  return bar
}
let drawn = ''  // ekrandaki listenin durumu
const shownLists = new Set()  // açık duran listeler: yalnızca yeni açılan yumuşak belirir
function renderModels() {
  if (!info) return
  const now = JSON.stringify([lang, info, installing, using, account, router, routerOpen, listOpen, listFailed, keyFor, loginOpen, moreOpen, moreCloud, welcome(), pulling, voiceOpen, voiceList, voiceNote, voiceBusy, voiceTrying])
  if (now === drawn) return  // değişen bir şey yok: düzenli denetim listeyi yeniden çizip titretmesin
  drawn = now
  const scrolled = $('models').scrollTop
  $('ask').setAttribute('aria-checked', !!info.ask)
  $('web').setAttribute('aria-checked', !!info.web)
  $('gecis').setAttribute('aria-checked', info.switch !== false)
  const typed = $('key')?.dataset.id === keyFor && $('key')?.value  // indirme ilerlerken yazılan anahtar silinmesin, başka hesabın kutusuna da geçmesin
  const { hardware: hw, current } = info
  $('cloud').replaceChildren()
  if (info.codex !== false || info.known?.includes('chatgpt')) accountRow('chatgpt', 'ChatGPT', 'chatgpt', 'Hesabınızla giriş yapın')
  else offerKey(fresh(row($('cloud'), 'chatgpt', 'ChatGPT', installing === 'codex' ? 'Açılan sayfada Windows’u seçin, komutu kopyalayıp PowerShell’e yapıştırın ve Enter’a basın. Kurulum bitince burada “Bağla” çıkar.' : 'ChatGPT hesabı için önce Codex programını kurun.', 'Kur', () => install('codex'))), 'chatgpt')
  if (info.keys?.openai) keyRow('openai', 'OpenAI API', 'chatgpt')
  if (info.claude_code || info.known?.includes('claude_code')) accountRow('claude_code', 'Claude', 'claude', 'Claude hesabınızla, Claude Code üzerinden')
  else offerKey(fresh(row($('cloud'), 'claude', 'Claude', 'Claude hesabı için önce Claude Code programını kurun.', 'Kur', () => install('claude_code'))), 'claude_code')
  if (info.keys?.claude) keyRow('claude', 'Claude API', 'claude')
  if (info.known?.includes('antigravity')) accountRow('antigravity', 'Gemini', 'gemini', 'Google hesabınızla, Antigravity üzerinden')
  if (info.keys?.gemini || !info.known?.includes('antigravity')) keyRow('gemini', 'Gemini API', 'gemini')
  const orUsing = current.provider === 'openrouter', note = document.createElement('p')
  note.textContent = !router ? L('Modeller getiriliyor') : !router.models.length ? L('Model listesi alınamadı. Kapatıp yeniden açın.')
    : (router.left != null ? L('Bugün {0} ücretsiz istek kaldı. ', router.left) : '') + L('Her adım bir istektir. Ücretsiz modeller, gönderilen metin ve ekran görüntülerini eğitimde kullanabilir. Fiyatlar 1 milyon birim içindir: giriş / çıkış.')
  const start = !current.provider && !info.keys?.openrouter  // hiçbir model bağlı değilken kurulumsuz yol olduğu yazılır
  family('openrouter', 'OpenRouter', 'openrouter', router?.models.map(m => ({ id: m.id, title: m.title, mark: maker(m.id), on: orUsing && (current.model || info.router_default) === m.id,
    note: m.free ? 'Ücretsiz' : `${tr(m.price[0])} $ / ${tr(m.price[1])} $`, hint: m.free ? '' : L('1 milyon birim: giriş {0} $, çıkış {1} $', tr(m.price[0]), tr(m.price[1])) })),
    { invite: start ? 'Ücretsiz başlayın, kurulum gerekmez. Günlük istek sınırı vardır; ücretsiz modeller gönderdiklerinizi eğitimde kullanabilir.' : 'Farklı modeller için giriş yapın', act: () => choose('openrouter'), known: info.keys?.openrouter, isOpen: routerOpen, toggle: openRouter, before: [note, textLink('Gizlilik ayarını aç', () => api()?.router_privacy())] })
  foldCloud()
  speechRow()
  localVoiceRow()
  const mem = tr(Math.round(hw.ram))
  $('hw').textContent = hw.gpu ? L('Ücretsizdir, veriler bilgisayarınızdan çıkmaz. Bilgisayarınızda {0} ({1} GB) ve {2} GB bellek var.', hw.gpu.replace(/NVIDIA |GeForce | GPU/g, ''), tr(Math.round(hw.vram)), mem) : L('Ücretsizdir, veriler bilgisayarınızdan çıkmaz. Bilgisayarınızda uygun ekran kartı yok, {0} GB bellek var.', mem)
  $('local').replaceChildren()
  $('others').replaceChildren()
  const best = info.models.find(m => m.rating === 'önerilen')
  const inUse = m => current.provider === 'ollama' && current.model === m.id
  const others = info.ollama ? info.models.filter(m => m !== best && (m.rating !== 'büyük' || m.installed)) : []  // sığmayan model gösterilmez
  if (!info.ollama) row($('local'), 'qwen', best?.title || 'Ollama', best ? 'Sizin için önerilen yerel model. Önce Ollama’yı kurun.' : 'Yerel modelleri çalıştıran ücretsiz program', 'Ollama’yı kur', () => api()?.get_ollama())
  else if (best) localRow($('local'), best)
  for (const m of others) localRow(inUse(m) || pulling?.model === m.id ? $('local') : $('others'), m)  // kullanılan ya da inen model hep görünür
  const n = $('others').children.length
  $('more').hidden = !n
  $('more').firstElementChild.textContent = moreOpen ? L('Diğer modelleri gizle') : L('Diğer modeller ({0})', n)
  $('more').setAttribute('aria-expanded', moreOpen)
  $('others').hidden = !moreOpen || !n
  if (typed && $('key')) $('key').value = typed
  $('models').scrollTop = scrolled
}
let moreOpen = false
$('more').onclick = () => { moreOpen = !moreOpen; renderModels() }
function localRow(box, m) {
  const now = pulling?.model === m.id, using = info.current.provider === 'ollama' && info.current.model === m.id
  const d = row(box, 'qwen', m.title, now ? L('İndiriliyor, %{0}', pulling.percent) : `${L(NOTE[m.rating])}, ${tr(m.size)} GB`,
    now ? 'İptal' : m.installed ? 'Seç' : 'İndir',
    () => now ? api()?.cancel_download() : m.installed ? choose('ollama', m.id) : api()?.download(m.id),
    { using, off: pulling && !now && !m.installed })
  if (now) d.append(progressBar(pulling.percent))
}

// Karşılama: tanıtım, model bağlama, deneme
const welcome = () => !$('karsilama').hidden
let said = ''  // bağlanma sonucu
function showWelcome() {
  body.classList.add('karsilama')
  $('karsilama').hidden = false
  $('bagla').append($('secenekler'))
  $('secenekler').append($('sesli'))  // burada asıl iş model bağlamak: sesli yanıtın iki seçeneği en altta bir arada durur
  $('speech').after($('local-voice'))
  $('tanit-yer').append($('tanit'))
  for (const li of $('dersler').querySelectorAll('[data-ders]')) li.append(icon('check'))
  goTo(1)
}
let moving = false
async function goTo(n) {  // eski sayfa gidiş yönüne çekilir, yenisi karşıdan gelir
  if (moving) return
  const from = +body.dataset.sayfa || 0, way = n > from ? 1 : -1
  const parts = p => [...$('karsilama').querySelectorAll(`.adim[data-adim="${p}"]`)]
  const slide = from && !calm.matches
  if (slide) {
    moving = true
    const out = parts(from).map(e => e.animate([{ opacity: 1, transform: 'none' }, { opacity: 0, transform: `translateX(${-20 * way}px)` }], { duration: 150, easing: 'ease-in', fill: 'forwards' }))
    await Promise.all(out.map(a => a.finished))
    moving = false
    body.dataset.sayfa = n
    out.forEach(a => a.cancel())
    parts(n).forEach((e, i) => e.animate([{ opacity: 0, transform: `translateX(${32 * way}px)` }, { opacity: 1, transform: 'none' }], { duration: 380, delay: i * 60, easing: 'cubic-bezier(.22, 1, .36, 1)', fill: 'backwards' }))
  } else body.dataset.sayfa = n
  if (n === 1) demo.play()
  else demo.stop()
  if (n === 2) refresh()
  if (n === 3) loadSound()
  if (from === 3) { if (testing) { api()?.test_mic(false); showLevel(null) } leaveEnrol() }
  if (n === 4 || from === 4) api()?.practise(n === 4)  // denemeler gerçektir: üstteki gösterge bu sayfada çıkar
  showLink(state())
}
function showLink(s) {
  if (!welcome()) return
  const page = body.dataset.sayfa
  $('bag-durum').textContent = page !== '2' ? '' : s === 'thinking' ? L('Bağlanıyor. Tarayıcı açılırsa girişi orada tamamlayın.') : said
  $('sonraki').textContent = L(page === '1' ? 'Başla' : page === '4' ? 'Tamam' : (page === '3' ? sound.person : account) ? 'Devam' : 'Şimdilik geç')
}
function showLessons() {
  if (!welcome()) return
  $('tuslar').replaceChildren(...(shortcut || L('Ses düğmesi')).split(' + ').map(k => Object.assign(document.createElement('kbd'), { textContent: k })))
  $('ders-kisayol').textContent = L(voice === 'loading' ? 'Ses hazırlanıyor, birazdan deneyebilirsiniz.' : 'Dinlemeyi açar ve kapatır. Üstteki göstergeden izleyin.')
  showPhrase()
  $('ders-tepsi').textContent = L('Pencereyi kapatınca sistem tepsisinde çalışmayı sürdürür. Simgesine tıklayınca yeniden açılır.') + (windowKey ? ` ${L('Kısayol: {0}', windowKey)}` : '')
}
function tick(what) {
  if (body.dataset.sayfa === '4') $('dersler').querySelector(`[data-ders="${what}"]`)?.classList.add('tamam')
}
$('onceki').onclick = () => goTo(+body.dataset.sayfa - 1)
$('sonraki').onclick = async () => {
  if (body.dataset.sayfa !== '4') return goTo(+body.dataset.sayfa + 1)
  if (moving) return
  moving = true
  await api()?.start()  // pencere solar, sağ alta geçer
  moving = false
  clearTimeout(poll)
  body.classList.remove('acik')
  settle(true)
  log.replaceChildren(empty)  // denemede söylenenler sohbete taşınmasın
  turn = null
  showVoice()
  $('karsilama').hidden = true
  body.classList.remove('karsilama')
  delete body.dataset.sayfa
  $('b-modeller').append($('secenekler'))
  $('cloud').after($('sesli'))
  $('more').after($('local-voice'))
  $('tanima').append($('tanit'))
  body.offsetWidth  // sohbetin açılış hareketi baştan oynasın
  api()?.appear()
  requestAnimationFrame(open)
  $('text').focus()
}

// Dil
function setLanguage(to) {
  translatePage(to)
  drawLanguages()
  drawTheme()
  drawSound()
  showLevel(testing ? { level: 0 } : null)
  showVoice()
  showPhrase()
  ON.account(account)
  showModel(using)
  renderModels()
  drawKeys()
  drawJobs()
  drawJobView()
  pastNote = ''
  drawHistory()
  drawTimed()
  drawHome()
  for (const b of document.querySelectorAll('.kopya')) { b.title = L('Mesajı kopyala'); b.setAttribute('aria-label', b.title) }
  $('ta-durum').textContent = ''
  if (body.dataset.sayfa === '1') demo.play()
}
const LANGUAGES = [['tr', 'Türkçe'], ['en', 'English'], ['es', 'Español'], ['fr', 'Français'], ['de', 'Deutsch'], ['pt', 'Português']]  // yeni dil buraya, diller.js ile diller.py'ye ve semboller.js'teki bayraklara eklenir
const flag = id => { const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); s.setAttribute('viewBox', '0 0 42 30'); s.setAttribute('class', 'bayrak'); s.innerHTML = FLAG[id]; return s }
function fit(b, list) {  // aşağıda yer yoksa yukarı açılır, pencereden taşmaz
  list.classList.remove('yukari')
  list.style.maxHeight = ''
  const at = b.getBoundingClientRect(), below = innerHeight - at.bottom - 14, above = at.top - 14
  const up = list.offsetHeight > below && above > below
  list.classList.toggle('yukari', up)
  list.style.maxHeight = Math.min(320, up ? above : below) + 'px'
}
function dropdown(box, label, options, current, pick) {  // options: [değer, ad, simge üreten işlev]
  const b = document.createElement('button'), list = document.createElement('div'), now = options.find(o => o[0] === current) || options[0], name = document.createElement('span')
  b.type = 'button'
  b.setAttribute('aria-haspopup', 'listbox')
  b.setAttribute('aria-expanded', false)
  b.setAttribute('aria-label', `${label}: ${now[1]}`)
  name.textContent = now[1]
  b.append(...(now[2] ? [now[2]()] : []), name, icon('down'))
  b.onclick = () => { const open = list.hidden; closeLanguages(); if (open) { list.hidden = false; b.setAttribute('aria-expanded', true); fit(b, list); list.querySelector('[aria-selected="true"]').focus() } }
  list.className = 'acilir'
  list.hidden = true
  list.setAttribute('role', 'listbox')
  list.setAttribute('aria-label', label)
  list.onkeydown = walkMenu
  for (const [id, text, mark, code] of options) {
    const o = document.createElement('button'), t = document.createElement('span')
    o.type = 'button'
    if (code) o.lang = code
    o.tabIndex = -1
    o.title = text
    o.setAttribute('role', 'option')
    o.setAttribute('aria-selected', id === now[0])
    t.textContent = text
    o.append(...(mark ? [mark()] : []), t)
    if (id === now[0]) o.append(icon('check'))
    o.onclick = () => { closeLanguages(); if (id !== now[0]) pick(id); box.firstElementChild.focus() }
    list.append(o)
  }
  box.replaceChildren(b, list)
}
function drawLanguages() {
  for (const box of document.querySelectorAll('.dil-sec:not(#mik-sec, #tanit-mik, #ses-sec)'))
    dropdown(box, L('Dil'), LANGUAGES.map(([id, name]) => [id, name, () => flag(id), id]), lang, id => { said = ''; api()?.set_language(id)?.then(() => { loadTimed(); loadHistory() }); setLanguage(id) })
}

// Tema: "system" iken Windows'un açık ya da koyu ayarı izlenir; üstteki gösterge de aynı renge geçer
let theme = 'system'
const night = matchMedia('(prefers-color-scheme: dark)')
function drawTheme() {
  const root = document.documentElement, shade = theme === 'system' ? (night.matches ? 'dark' : 'light') : theme
  root.style.colorScheme = root.dataset.ton = shade
  if (begun) api()?.show_theme(shade === 'light')
  segments($('tema'), 'Tema', [['system', 'Sistem'], ['light', 'Açık'], ['dark', 'Koyu']], theme, t => { theme = t; api()?.set_theme(t); drawTheme() })
}
night.onchange = drawTheme

// Yan yana seçenekler: biri seçilidir, ok tuşlarıyla da gezilir
function segments(box, label, choices, now, pick) {
  const had = box.contains(document.activeElement), ids = choices.map(c => c[0])
  box.setAttribute('role', 'radiogroup')
  box.setAttribute('aria-label', L(label))
  box.replaceChildren(...choices.map(([id, text]) => {
    const b = document.createElement('button')
    b.type = 'button'
    b.textContent = L(text)
    b.setAttribute('role', 'radio')
    b.setAttribute('aria-checked', now === id)
    b.tabIndex = now === id ? 0 : -1
    b.onclick = () => pick(id)
    return b
  }))
  box.onkeydown = e => {
    const way = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key]
    if (way) { e.preventDefault(); pick(ids.at((ids.indexOf(now) + way) % ids.length)) }
  }
  if (had) box.querySelector('[aria-checked="true"]').focus()
}

// Ayarlar > Ses
let sound = { mic: null, sense: 'normal', pause: 'normal', chime: 'soft', mics: [] }, testing = false
const CHOICES = { sense: [['low', 'Düşük'], ['normal', 'Normal'], ['high', 'Yüksek']], pause: [['short', 'Kısa'], ['normal', 'Normal'], ['long', 'Uzun']], chime: [['off', 'Kapalı'], ['soft', 'Kısık'], ['loud', 'Yüksek']] }
function setSound(name, value) { sound[name] = value; api()?.set_sound(name, value); drawSound() }
function drawSound() {
  const missing = sound.mic && !sound.mics.includes(sound.mic)  // seçilen çıkarılmışsa varsayılan dinlenir
  for (const id of ['mik-sec', 'tanit-mik']) dropdown($(id), L('Mikrofon'), [[null, L('Windows varsayılanı')], ...(missing ? [[sound.mic, L('{0} (takılı değil)', sound.mic)]] : []), ...sound.mics.map(m => [m, m])], sound.mic, m => setSound('mic', m))
  drawEnrol()
  drawCard()
  for (const box of document.querySelectorAll('[data-ses]')) {
    const name = box.dataset.ses
    box.setAttribute('aria-describedby', 'ses-' + name)
    segments(box, { sense: 'Hassasiyet', pause: 'Duraklama payı', chime: 'Dinleme sesi' }[name], CHOICES[name], sound[name], id => setSound(name, id))
  }
}
function drawCard() {  // NVIDIA kartı var ama dosyaları inmemişse görünür
  const { offer, percent = null, size } = sound.gpu || {}, now = percent != null
  $('kart').hidden = !offer && !now
  $('kart-not').textContent = !now ? L('Konuşmanız NVIDIA kartınızda daha hızlı ve doğru yazıya çevrilir. Bir kez {0} GB iner.', tr(size || 0)) : percent < 100 ? L('İndiriliyor, %{0}', percent) : L('Ekran kartı hazırlanıyor')
  $('kart-dugme').textContent = L(now ? 'İptal' : 'İndir')
  $('kart-dugme').disabled = percent === 100
}
$('kart-dugme').onclick = () => { if (sound.gpu?.percent != null) return api()?.gpu_cancel(); sound.gpu = { ...sound.gpu, percent: 0 }; drawCard(); api()?.gpu_download() }
async function loadSound() { sound = await api()?.sound() || sound; const wasOpen = !!document.querySelector('#mik-sec .acilir:not([hidden])'); drawSound(); if (wasOpen) $('mik-sec').firstElementChild.click() }
// Ses tanıma: beş cümle okunur; süren adımı enrolment tutar (null: tanıtma yok)
const SENTENCES = ['Bugün hava çok güzel, pencereyi açıp biraz müzik dinlemek istiyorum.', 'Yarın sabah saat dokuzda toplantım var, bana bir saat önce hatırlat.', 'Masaüstündeki fotoğrafları yeni bir klasöre taşı ve adını tatil koy.', 'Akşam yemeği için kolay bir tarif bul, malzemeleri de sırayla yaz.', 'Bu benim sesim, bundan sonra yalnızca benim söylediklerimi dinle.']
const ENROL_NOTES = { short: 'Kayıt kısa kaldı. Cümlenin tamamını yeniden okuyun.', quiet: 'Sesiniz çok az geldi. Mikrofona yaklaşıp yeniden okuyun.', different: 'Bu kayıt öncekilere benzemedi. Çevrede başka ses yokken yeniden okuyun.', restart: 'Kayıtlar birbirine uymadı, baştan alıyoruz. Cümleleri tek kişi okumalı.' }
let enrolment = null, enrolNote = ''
function showEnrol(d) {
  keepTrace(d)
  enrolNote = d.state === 'failed' ? d.why : d.state === 'done' ? 'done' : ''
  enrolment = d.state === 'read' || d.state === 'download' ? d : null
  if (d.state === 'done') sound = { ...sound, person: true, only_me: true, person_mic: sound.mic }
  drawEnrol()
  showLink(state())
}
function drawEnrol() {
  const reading = enrolment?.state === 'read', has = !!sound.person, elsewhere = has && (sound.person_mic || null) !== (sound.mic || null)
  $('yalniz').setAttribute('aria-checked', has && sound.only_me !== false)
  $('yalniz').disabled = voice !== 'ready' || !!enrolment
  $('yalniz-not').textContent = L(!has ? 'Önce sesinizi tanıtın: beş kısa cümle okursunuz.' : elsewhere ? 'Sesinizi başka bir mikrofonla tanıttınız. Tanınmıyorsanız yeniden tanıtın.' : 'Başka insanların sesine yanıt vermez.')
  $('tanit-oku').hidden = !reading
  if (reading) {
    $('tanit-cumle').textContent = L(SENTENCES[enrolment.step])
    ;[...$('tanit-sayac').children].forEach((dot, i) => dot.classList.toggle('tamam', i < enrolment.step))
    $('tanit-sayac').setAttribute('aria-valuenow', enrolment.step)
  }
  const problem = reading && ENROL_NOTES[enrolment.problem]
  $('tanit-not').classList.toggle('uyari', !!problem || !!enrolNote && enrolNote !== 'done')
  $('tanit-not').textContent = problem ? L(problem) : reading ? L('Cümleyi her zamanki sesinizle okuyun, sonra bir an susun.') : enrolment ? L('Ses tanıma indiriliyor, %{0}', enrolment.percent) : enrolNote === 'done' ? L('Sesiniz tanıtıldı. Dexstant artık yalnızca sizi dinliyor.') : enrolNote || (welcome() && voice !== 'ready' ? L(voice === 'loading' ? 'Ses hazırlanıyor, birazdan deneyebilirsiniz.' : 'Bu kurulumda ses paketleri yok.') : welcome() && !has ? L('Önce mikrofonunuzu deneyin: konuştukça çizgiler hareket etmeli.') : '')
  $('tanit-basla').textContent = L(enrolment ? 'İptal' : has ? 'Yeniden tanıt' : 'Sesimi tanıt')
  $('tanit-basla').disabled = voice !== 'ready'
  drawTrace()
  $('tanit').dataset.hal = reading ? 'oku' : enrolment ? 'indir' : has ? 'tamam' : 'bekle'
  for (const id of ['mik-sec', 'tanit-mik']) if ($(id).firstElementChild) $(id).firstElementChild.disabled = voice !== 'ready' || !!enrolment
  $('tanit-dene').disabled = $('dene').disabled = voice !== 'ready' || !!enrolment
  $('tanit-basla').classList.toggle('asil', !enrolment && !has)
  $('tanit-sil').hidden = !has || !!enrolment || welcome()
}
// Karşılamadaki ses izi: çizgiler ortadan yanlara yayılarak sesi izler, okunan her cümleden kendi izi kalır
const BARS = 45, SLOT = 13, WAVE = [...Array(BARS)].map((_, i) => .1 + .14 * Math.abs(Math.sin(i * .55) * Math.cos(i * .21)))
let heardNow = [], sentence = [], traces = []
for (let i = 0; i < BARS; i++) $('iz').append(document.createElement('i'))
for (let i = 0; i < SENTENCES.length; i++) { const s = document.createElement('div'); s.append(...[...Array(SLOT)].map(() => document.createElement('i'))); $('izler').append(s) }
const loud = v => Math.min(1, Math.sqrt(v) * 1.05)  // kısık konuşma da görünsün
function hearTrace(d) {
  if (body.dataset.sayfa !== '3') return
  heardNow = d ? [loud(d.level), ...heardNow].slice(0, BARS) : []
  if (d?.speech && enrolment?.state === 'read') sentence.push(loud(d.level))
  $('iz').classList.toggle('duydu', !!d?.speech)
  drawTrace()
}
function keepTrace(d) {  // cümle bitti: izi yerine oturur; kayıt beğenilmediyse atılır
  const step = d.state === 'done' ? SENTENCES.length : d.state === 'read' ? d.step : 0
  if (step > traces.length) {
    const top = Math.max(.01, ...sentence), size = sentence.length / SLOT
    traces.push([...Array(SLOT)].map((_, i) => sentence.length ? Math.max(.14, Math.max(...sentence.slice(Math.floor(i * size), Math.floor(i * size) + Math.ceil(size))) / top) : WAVE[i * 3] * 3))
  }
  traces.length = Math.min(traces.length, step)
  sentence = []
  heardNow = []
  $('iz').classList.remove('duydu')
}
function drawTrace() {
  const box = $('iz'), done = !enrolment && !!sound.person, part = enrolment?.state === 'download' ? enrolment.percent / 100 * BARS : 0, whole = done && traces.length === SENTENCES.length && traces.flat()
  ;[...box.children].forEach((bar, i) => {
    const h = whole ? whole[Math.floor(i * whole.length / BARS)] : heardNow.length ? Math.max(.05, heardNow[Math.abs(i - (BARS >> 1)) >> 1] || 0) : done ? WAVE[i] * 3 : WAVE[i]
    bar.style.transform = `scaleY(${h.toFixed(3)})`
    bar.classList.toggle('dolu', i < part)
  })
  ;[...$('izler').children].forEach((slot, i) => {
    const t = traces[i]
    slot.className = t || done ? 'tamam' : enrolment?.state === 'read' && i === enrolment.step ? 'simdi' : ''
    ;[...slot.children].forEach((bar, n) => { bar.style.transform = `scaleY(${(t ? t[n] : done ? WAVE[(i * 7 + n) % BARS] * 3.4 : .1).toFixed(3)})` })
  })
}
function startEnrol() { enrolNote = ''; if (testing) { api()?.test_mic(false); showLevel(null) } api()?.enrol(true) }
function leaveEnrol() { enrolNote = ''; if (enrolment) { enrolment = null; api()?.enrol(false) } drawEnrol() }
$('tanit-basla').onclick = () => enrolment ? leaveEnrol() : startEnrol()
$('yalniz').onclick = () => { if (!sound.person) return startEnrol(); enrolNote = ''; setSound('only_me', sound.only_me === false) }
$('tanit-sil').onclick = async () => { await api()?.forget_person(); sound.person = false; enrolNote = ''; drawEnrol() }

function showLevel(d) {
  testing = !!d
  hearTrace(d)
  $('tanit-dene').textContent = L(testing ? 'Bitir' : 'Dene')
  $('duzey').hidden = !testing
  $('duzey').classList.toggle('duydu', !!d?.speech)
  $('dene').textContent = L(testing ? 'Bitir' : 'Dene')
  $('duzey').setAttribute('aria-valuenow', Math.round((d?.level || 0) * 100))
  $('duzey').firstElementChild.style.transform = `scaleX(${d?.level || 0})`
}
$('tanit-dene').onclick = $('dene').onclick = () => { api()?.test_mic(!testing); showLevel(testing ? null : { level: 0 }) }
$('win-ses').onclick = () => api()?.sound_settings()
function closeLanguages() {
  let was = null
  for (const list of document.querySelectorAll('.dil-sec .acilir:not([hidden])')) { list.hidden = true; was = list.previousElementSibling; was.setAttribute('aria-expanded', false) }
  return was
}
showVoice()
