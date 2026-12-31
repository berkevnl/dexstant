// İlk ekranın açılışı: logodaki imleç aşağıdan uçup gelir, tıkladığı yerde sarı "D" açılır, başlık oradan belirir.
// İlk istekte logo üst çubuktaki yerine uçar. Boştayken hiçbir şey dönmez; hareket azaltılmışsa her şey yerinde durur.
const greeting = (() => {
  const OUT = 'cubic-bezier(.16,1,.3,1)', SPRING = 'cubic-bezier(.34,1.56,.64,1)', FLY = 520
  const mark = $('isaret'), arrow = $('isaret-ok'), title = $('selam').querySelector('h1')
  let runs = [], birds = [], angle = 0, began = -1e9
  const seen = () => mark.isConnected && !calm.matches && !document.hidden && $('karsilama').hidden && !body.classList.contains('secim')
  const run = (el, frames, o) => { const a = el.animate(frames, { fill: 'backwards', ...o }); runs.push(a); return a }

  function stop() {  // yarıda kalan açılış yerine oturur
    for (const a of runs) a.cancel()
    for (const b of birds) b.remove()
    runs = []; birds = []; began = -1e9
  }

  function press(at) {  // tıklama: "D" imlecin ucundan açılır, halka yayılır
    run(mark.querySelector('.d'), [{ clipPath: 'circle(0 at 50% 50%)' }, { clipPath: 'circle(75% at 50% 50%)' }], { delay: at, duration: 340, easing: OUT })
    run(mark, [{ transform: 'scale(.86)' }, { transform: 'none' }], { delay: at, duration: 480, easing: SPRING, fill: 'none' })
    run(mark.querySelector('.halka'), [{ transform: 'scale(.55)', opacity: .7 }, { transform: 'scale(1.55)', opacity: 0 }], { delay: at + 40, duration: 620, easing: OUT, fill: 'none' })
  }

  function fly() {  // arkasında soluklaşan izleriyle bir kavis çizer: yatayda önce, dikeyde sonra hızlanır
    const to = mark.getBoundingClientRect(), size = to.width
    const x = innerWidth * .82 - to.left, y = innerHeight * .8 - to.top
    birds = [0, 1, 2, 3].map(i => {
      const b = document.createElement('div'), inner = document.createElement('div')
      b.className = 'ucan'
      b.setAttribute('aria-hidden', true)
      b.style.cssText = `left:${to.left}px;top:${to.top}px;width:${size}px;height:${to.height}px;opacity:${[1, .3, .16, .07][i]}`
      inner.innerHTML = '<svg viewBox="8.500 8 48.500 48"><path d="M-9 -7.500L9.500 0L-9 7.500L-5 0Z" transform="translate(31.720 32) scale(1.120)"/></svg>'
      b.append(inner)
      body.append(b)
      const o = { delay: i * 26, duration: FLY, fill: 'both' }
      b.animate([{ transform: `translateX(${x}px)` }, { transform: 'none' }], { ...o, easing: 'cubic-bezier(.3,.1,.2,1)' })
      inner.animate([{ transform: `translateY(${y}px)` }, { transform: 'none' }], { ...o, easing: 'cubic-bezier(.6,0,.25,1)' })
      inner.firstChild.animate([{ transform: 'rotate(-165deg) scale(1.25)' }, { transform: 'rotate(-110deg) scale(1.25)', offset: .55 }, { transform: 'none' }], { ...o, easing: 'ease-in-out' })
        .onfinish = () => b.remove()
      return b
    })
    run(arrow, [{ opacity: 0 }, { opacity: 0 }], { duration: FLY })
  }

  function play() {
    stop()
    if (!seen()) return
    fly()
    press(FLY)
    run(title, [{ maskPosition: '100% 0', transform: 'translateX(-14px)' }, { maskPosition: '0 0', transform: 'none' }], { delay: FLY + 60, duration: 620, easing: OUT })
    began = performance.now()
    rows()
  }

  function rows() {  // satırlar sırayla gelir; açılış sürerken yüklenen işler de kaldığı yerden katılır
    const past = performance.now() - began
    if (past > 1500 || !seen()) return
    ;[...home.querySelectorAll('.ana-ust, .ana-is, .ornek button')].forEach((el, i) =>
      run(el, [{ opacity: 0, transform: 'translateY(12px)' }, { opacity: 1, transform: 'none' }], { delay: FLY + 140 + i * 38 - past, duration: 420, easing: OUT }))
  }

  function nod() {  // pencere tepsiden yeniden açıldı: bekletmeyen kısa bir tıklama
    stop()
    if (!seen()) return
    run(arrow, [{ transform: 'translate(9px, 9px)' }, { transform: 'none' }], { duration: 260, easing: OUT })
    run(mark, [{ transform: 'none' }, { transform: 'scale(.9)' }, { transform: 'none' }], { delay: 160, duration: 380, easing: 'ease-out', fill: 'none' })
    run(mark.querySelector('.halka'), [{ transform: 'scale(.55)', opacity: .6 }, { transform: 'scale(1.5)', opacity: 0 }], { delay: 240, duration: 560, easing: OUT, fill: 'none' })
  }

  function leave() {  // ilk istek: logo üst çubuktaki yerine gider. İlk ekran kaldırılmadan hemen önce çağrılır
    if (!mark.isConnected) return
    const from = seen() && body.classList.contains('acik') && mark.getBoundingClientRect()
    stop()
    if (!from?.width) return
    requestAnimationFrame(() => {
      const img = $('marka').querySelector('img'), to = img.getBoundingClientRect()
      if (!to.width) return
      img.animate([{ transform: `translate(${from.left + from.width / 2 - to.left - to.width / 2}px, ${from.top + from.height / 2 - to.top - to.height / 2}px) scale(${from.width / to.width})`, opacity: 1 }, { transform: 'none', opacity: 1 }], { duration: 460, easing: 'cubic-bezier(.3,.7,.1,1)' })
    })
  }

  function turnTo(to) {  // kısa yoldan döner
    angle += ((to - angle) % 360 + 540) % 360 - 180
    arrow.style.rotate = `${angle}deg`
  }
  let frame = 0
  addEventListener('mousemove', e => {  // logodaki imleç gerçek imlece bakar
    if (frame || !seen()) return
    frame = requestAnimationFrame(() => {
      frame = 0
      const r = mark.getBoundingClientRect(), x = e.clientX - r.left - r.width / 2, y = e.clientY - r.top - r.height / 2
      if (Math.hypot(x, y) > 14) turnTo(Math.atan2(y, x) * 180 / Math.PI)
    })
  })
  document.documentElement.addEventListener('mouseleave', () => turnTo(0))
  document.addEventListener('visibilitychange', () => { if (document.hidden) { stop(); turnTo(0) } else if (body.classList.contains('acik')) nod() })
  return { play, rows, leave }
})()
