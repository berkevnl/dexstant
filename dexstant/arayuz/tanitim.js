// Karşılamadaki örnek: Dexstant'ın göstergesi gerçekteki gibi davranır, küçük masaüstünde birkaç iş yapılır
const demo = (() => {
  const box = $('ekran'), pill = $('kap'), words = $('kap-yazi'), hand = $('imlec'), ROUNDS = 3
  const ruler = document.createElement('canvas').getContext('2d')
  let turn = 0, at = [330, 300]

  function say(mode, text) {
    pill.dataset.hal = mode
    words.textContent = text
    ruler.font = getComputedStyle(words).font
    pill.style.width = Math.max(164, Math.ceil(14 + 24 + 10 + ruler.measureText(text).width + 12 + 30 + 5)) + 'px'
  }
  const spot = el => { const a = el.getBoundingClientRect(), b = box.getBoundingClientRect(); return [a.left - b.left + a.width / 2 - 4, a.top - b.top + a.height / 2 - 3] }
  const place = () => { hand.style.transform = `translate(${at[0]}px, ${at[1]}px)` }
  const show = name => { box.dataset.is = name }

  async function play() {
    const mine = ++turn
    const wait = ms => new Promise((go, stop) => setTimeout(() => mine === turn ? go() : stop('durdu'), ms))
    const move = async el => { at = spot(el); place(); await wait(720) }
    const press = async () => { hand.classList.add('bas'); await wait(130); hand.classList.remove('bas'); await wait(90) }
    async function ask(text) {  // önce ses, sonra anlaşılan söz
      say('dinle', L('Dinliyorum'))
      await wait(500)
      pill.classList.add('konusuyor')
      await wait(1300)
      pill.classList.remove('konusuyor')
      await wait(250)
      say('is', text)
      await wait(1100)
    }
    const answer = async text => { say('cevap', text); await wait(1900) }

    show('')
    box.classList.remove('caliyor', 'isaretli', 'secili')
    $('yazilan').textContent = ''
    at = [330, 300]
    place()
    say('bekle', L('Bekliyorum'))
    if (calm.matches) { show('notlar'); return say('cevap', L('Ders notları açıldı.')) }
    try {
      await wait(1100)
      for (let round = 0; round < ROUNDS; round++) {
        await ask(L('Ders notlarını aç'))
        say('is', L('Çift tıklanıyor: Ders notları'))
        await move($('hedef-dosya'))
        box.classList.add('secili')
        await press()
        await press()
        show('notlar')
        await wait(450)
        await answer(L('Ders notları açıldı.'))

        await ask(L('Sakin bir şarkı çal'))
        box.classList.remove('secili')
        say('is', L('Açılıyor: Müzik'))
        show('muzik')
        await wait(900)
        say('is', L('Tıklanıyor: Çal'))
        await move($('hedef-cal'))
        await press()
        box.classList.add('caliyor')
        await answer(L('Sakin bir liste çalıyor.'))

        await ask(L('Cuma onda toplantı var, not al'))
        say('is', L('Açılıyor: Not Defteri'))
        $('yazilan').textContent = ''
        show('yazi')
        await wait(900)
        say('is', L('Yazılıyor: Cuma 10.00, toplantı'))
        for (const c of L('Cuma 10.00, toplantı')) { $('yazilan').textContent += c; await wait(45) }
        box.classList.remove('caliyor')
        await answer(L('Notunuzu yazdım.'))

        await ask(L('Kaydet düğmesi nerede, göster'))
        say('is', L('Ekrana çiziliyor: Burada'))
        box.classList.add('isaretli')
        await wait(1100)
        await answer(L('Kaydet düğmesini işaretledim.'))
        say('dinle', L('Dinliyorum'))
        await wait(900)
        box.classList.remove('isaretli')  // yeni iş başlarken çizim silinir
        if (round < ROUNDS - 1) show('')
      }
      say('bekle', L('Bekliyorum'))
    } catch (e) { if (e !== 'durdu') throw e }
  }
  return { play, stop: () => { turn++ } }
})()
