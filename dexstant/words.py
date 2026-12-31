"""Modelsiz komutların sözleri: pencere, sekme, tuş, güç, ayar. commands.parse kullanır; yeni bir söz eklemek için buraya bir satır yazmak yeter.

Her satır (kalıp, tür, değer). Kalıp sözün tamamını tutmalı; kesin olmayan söz buraya yazılmaz, modele gider.
"""
import re

SETTINGS = {  # Windows Ayarları sayfaları
    "wifi": "network-wifi", "bluetooth": "bluetooth", "display": "display", "sound": "sound", "notifications": "notifications", "power": "powersleep", "update": "windowsupdate",
    "apps": "appsfeatures", "mouse": "mousetouchpad", "keyboard": "easeofaccess-keyboard", "personal": "personalization", "background": "personalization-background", "language": "regionlanguage",
    "time": "dateandtime", "storage": "storagesense", "printer": "printers", "privacy": "privacy", "network": "network-status", "vpn": "network-vpn", "account": "yourinfo", "startup": "startupapps", "night": "nightlight", "colors": "colors", "": "",
}
_TOPICS = {  # ayar sayfasının dillerdeki adları
    "wifi": "wi-?fi|kablosuz(?: ağ)?|wireless|wlan", "bluetooth": "bluetooth", "display": "ekran|görüntü|display|screen|pantalla|écran|affichage|bildschirm|anzeige|tela", "sound": "ses|sound|audio|sonido|son|ton|som",
    "notifications": "bildirim|notifications?|notificaciones|benachrichtigungen|notificações", "power": "pil|güç|batarya|uyku|power|battery|sleep|batería|energía|batterie|akku|energie|bateria|energia",
    "update": "güncelleme|(?:windows )?updates?|actualización|mise à jour|atualização", "apps": "uygulama|apps?|aplicaciones|applications|aplicativos", "mouse": "fare|mouse|ratón|souris|maus", "keyboard": "klavye|keyboard|teclado|clavier|tastatur",
    "personal": "kişiselleştirme|tema|personali[sz]ation|themes?|personalización|personnalisation|personalisierung|personalização", "background": "arka ?plan|duvar kağıdı|background|wallpaper|fondo|fond d'écran|hintergrund|papel de parede",
    "language": "dil|language|idioma|langue|sprache?", "time": "saat|tarih(?: ve saat)?|time|date|hora|heure|uhrzeit|zeit", "storage": "depolama|storage|almacenamiento|stockage|speicher|armazenamento", "printer": "yazıcı|printers?|impresora|imprimante|drucker|impressora",
    "privacy": "gizlilik|privacy|privacidad|confidentialité|datenschutz|privacidade", "network": "ağ|internet|network|red|réseau|netzwerk|rede", "vpn": "vpn", "account": "hesap|account|cuenta|compte|konto|conta",
    "startup": "başlangıç|startup", "night": "gece ışığı|night light", "colors": "renk|colou?rs?",
}
RUN = {"tasks": "taskmgr.exe", "control": "control.exe", "bin": "shell:RecycleBinFolder", "pc": "shell:MyComputerFolder", "devices": "devmgmt.msc", "snip": "ms-screenclip:"}
WEB = {  # uygulaması kurulu değilse sitesi açılır
    "netflix": "https://www.netflix.com", "instagram": "https://www.instagram.com", "twitter": "https://x.com", "x": "https://x.com", "facebook": "https://www.facebook.com", "linkedin": "https://www.linkedin.com",
    "reddit": "https://www.reddit.com", "twitch": "https://www.twitch.tv", "whatsapp": "https://web.whatsapp.com", "whatsapp web": "https://web.whatsapp.com", "spotify": "https://open.spotify.com", "discord": "https://discord.com/app",
    "telegram": "https://web.telegram.org", "amazon": "https://www.amazon.com", "wikipedia": "https://www.wikipedia.org", "vikipedi": "https://tr.wikipedia.org", "trendyol": "https://www.trendyol.com", "hepsiburada": "https://www.hepsiburada.com",
    "sahibinden": "https://www.sahibinden.com", "pinterest": "https://www.pinterest.com", "tiktok": "https://www.tiktok.com", "gemini": "https://gemini.google.com", "outlook": "https://outlook.live.com", "e-devlet": "https://www.turkiye.gov.tr",
}


def site(name: str) -> str:
    """Bilinen sitenin adresi; büyük I ile yazılmış ad da bulunur ("Instagram"). Yoksa boş."""
    return WEB.get(name) or WEB.get(name.replace("ı", "i"), "")


DOMAIN = r"(?P<url>(?:[a-z0-9-]+\.)+(?:com|net|org|io|dev|ai|app|gov|edu|tr|de|fr|es|br|pt|uk|us|eu|me|tv|co|info|gg))"

_N = r"(\d{1,3})"
RULES = {
    "tr": [
        (r"iş geçmişi(?:m|mi|ni)? (?:göster|aç|listele)|yaptığın işleri (?:göster|listele)", "own", "gecmis"),
        (r"(?:zamanlanmış|planlanmış|planlı|zamanlı) (?:işler|görevler)(?:i|im|imi)? (?:göster|aç|listele|düzenle|sil)|hatırlatmalar(?:ı|ım|ımı)? (?:göster|aç|listele|düzenle|sil)|rutinler(?:i|im|imi)? (?:göster|aç|listele|düzenle)", "own", "zaman"), (r"kayıtlı işler(?:i|im|imi)? (?:göster|aç|listele|düzenle)", "own", "isler"), (r"talimatlar(?:ı|ım|ımı)? (?:göster|aç|düzenle)", "own", "talimat"),
        # ses, parlaklık, pil
        (r"sesi (?:biraz |azıcık |b[iı]r? tık )?(?:daha )?(?:aç|yükselt|artır|arttır)", "volume", "+10"), (r"sesi (?:biraz |azıcık |b[iı]r? tık )?(?:daha )?(?:kıs|kız|azalt|düşür)", "volume", "-10"),
        (r"sesi (?:çok|iyice) (?:aç|yükselt|artır|arttır)", "volume", "+25"), (r"sesi (?:çok|iyice) (?:kıs|azalt|düşür)", "volume", "-25"),
        (r"sesi (?:sonuna kadar|ful+|en sona kadar) (?:aç|yükselt)|sesi (?:en yükse(?:k|ğe)|maksimum|maksimuma|ful+)(?: seviyeye)? (?:yap|getir|çıkar|al)", "volume", "100"),
        (r"sesi yarıya (?:indir|getir|düşür|al)|sesi yarı yap", "volume", "50"),
        (rf"sesi (?:yüzde |%)?{_N} (?:artır|arttır|yükselt)", "volume", "+{}"), (rf"sesi (?:yüzde |%)?{_N} (?:azalt|kıs|düşür)", "volume", "-{}"),
        (rf"sesi (?:yüzde |%)?{_N}(?:'?\w{{1,3}})? (?:yap|getir|ayarla|indir|çıkar|düşür|yükselt|al)", "volume", "{}"),
        (r"ses(?: seviyesi)?(?: şu an)? (?:yüzde )?(?:kaç|ne kadar|kaçta)", "volume", "?"),
        (r"(?:ekran(?:ın)? )?parlaklığı(?:nı)? (?:biraz |azıcık )?(?:daha )?(?:aç|yükselt|artır|arttır)", "brightness", "+20"), (r"(?:ekran(?:ın)? )?parlaklığı(?:nı)? (?:biraz |azıcık )?(?:daha )?(?:kıs|azalt|düşür)", "brightness", "-20"),
        (r"(?:ekran(?:ın)? )?parlaklığı(?:nı)? (?:sonuna kadar|ful+) (?:aç|yap)|(?:ekran(?:ın)? )?parlaklığı(?:nı)? (?:en yükse(?:k|ğe)|maksimum|maksimuma) (?:yap|getir|çıkar|al)", "brightness", "100"),
        (rf"(?:ekran(?:ın)? )?parlaklığı(?:nı)? (?:yüzde |%)?{_N}(?:'?\w{{1,3}})? (?:yap|getir|ayarla|indir|çıkar|düşür|yükselt|al)", "brightness", "{}"),
        (r"(?:ekran )?parlaklı(?:k|ğı)(?: seviyesi)? (?:yüzde )?(?:kaç|ne kadar|kaçta)", "brightness", "?"),
        (r"(?:pil|şarj|batarya)(?:ım|im|m)? (?:yüzde )?(?:kaç|ne kadar|ne durumda|durumu|seviyesi)(?: ne| kaç| nasıl)?(?: kaldı)?|(?:ne kadar|yüzde kaç|kaç) (?:pil|şarj|batarya)(?:ım|im|m)?(?: kaldı| var)", "battery", ""),
        # güç
        (r"(?:bilgisayarı|pc'?yi|sistemi) kapat|bilgisayarı komple kapat", "power", "off"), (r"(?:bilgisayarı|pc'?yi|sistemi|windows'?u) (?:yeniden|tekrar) başlat|(?:bilgisayara|pc'?ye) reset at", "power", "restart"),
        (r"(?:(?:bilgisayarı|pc'?yi) )?uyku(?: modu|du)?(?:n?a|ya) (?:al|geç|geçir|sok)|bilgisayarı uyut", "power", "sleep"), (r"(?:windows|bilgisayar) oturumunu kapat", "power", "logout"), (r"(?:ekranı|monitörü) kapat", "power", "screen"),
        (r"pc'?yi kilitle|bilgisayarı kilitli hale getir", "lock", ""),
        # pencereler
        (r"(?:(?:bu|öndeki|açık) )?pencereyi (?:küçült|simge durumuna (?:küçült|al|getir)|indir|aşağı al|gizle)|bunu (?:küçült|simge durumuna küçült|aşağı al)", "window", "min"),
        (r"(?:(?:bu|öndeki|açık) )?pencereyi (?:büyüt|ekranı kapla(?:t|sın)?|tam boy yap|ekrana yay)", "window", "max"), (r"(?:bu )?pencereyi (?:eski haline getir|geri yükle|normal(?: boyuta| haline)? getir)", "window", "restore"),
        (r"(?:(?:bu )?pencereyi |bunu )?sağa (?:yasla|sabitle)|(?:bu )?pencereyi (?:ekranın )?sağ(?:a|ına| tarafa) (?:al|koy|taşı|yerleştir)", "window", "right"),
        (r"(?:(?:bu )?pencereyi |bunu )?sola (?:yasla|sabitle)|(?:bu )?pencereyi (?:ekranın )?sol(?:a|una| tarafa) (?:al|koy|taşı|yerleştir)", "window", "left"),
        (r"(?:önceki|diğer|öbür|son) pencereye (?:geç|dön|git)|pencere(?:yi)? değiştir", "window", "other"),
        (r"(?:(?:bütün|tüm|açık) )+(?:pencereleri|uygulamaları|programları) (?:küçült|simge durumuna (?:küçült|al)|indir|aşağı al|gizle)|her şeyi (?:küçült|indir|gizle)", "hotkey", "win+m"),
        (r"(?:(?:bütün|tüm|açık) )+(?:pencereleri|uygulamaları|programları) kapat|(?:açık olan )?her şeyi kapat", "close_all", ""),
        (r"(?:bütün|tüm) (?P<name>.+?) pencerelerini kapat|(?P<name2>.+?) tamamen kapat", "close_every", "name"),
        (r"(?P<name>.+?)(?: penceresini| uygulamasını)? (?:küçült|simge durumuna (?:küçült|al)|aşağı al)", "window", "min:name"), (r"(?P<name>.+?)(?: penceresini| uygulamasını)? (?:büyüt|ekranı kapla(?:t|sın)?|tam boy yap)", "window", "max:name"),
        (r"(?P<name>.+?)(?:'?(?:[yn]?[ae])| penceresine| uygulamasına) (?:geç|dön)|(?P<name2>.+?)(?: penceresini| uygulamasını)? öne (?:getir|al)", "focus", "name"),
        # tarayıcı
        (r"yeni (?:bir )?sekme(?: aç)?|sekme aç", "tab", "ctrl+t"), (r"(?:(?:bu|açık) )?sekmeyi kapat", "tab", "ctrl+w"), (r"(?:son )?(?:kapattığım|kapatılan|kapanan) (?:son )?sekmeyi (?:geri )?(?:aç|getir)|sekmeyi geri (?:aç|getir)", "tab", "ctrl+shift+t"),
        (r"(?:sonraki|diğer|öbür|sağdaki) sekme(?:ye)?(?: geç| git)?|sekme değiştir", "tab", "ctrl+tab"), (r"(?:önceki|soldaki) sekme(?:ye)?(?: geç| git| dön)?", "tab", "ctrl+shift+tab"),
        (r"(?:1\.|1'inci|birinci|ilk) sekmeye (?:geç|git)", "tab", "ctrl+1"), (r"(?:2\.|2'nci|ikinci) sekmeye (?:geç|git)", "tab", "ctrl+2"), (r"(?:3\.|3'üncü|üçüncü) sekmeye (?:geç|git)", "tab", "ctrl+3"),
        (r"(?:4\.|4'üncü|dördüncü) sekmeye (?:geç|git)", "tab", "ctrl+4"), (r"(?:5\.|5'inci|beşinci) sekmeye (?:geç|git)", "tab", "ctrl+5"), (r"(?:en )?son sekmeye (?:geç|git)", "tab", "ctrl+9"),
        (r"(?:yeni )?gizli (?:sekme|pencere) aç|gizli (?:moda geç|mod aç)", "tab", "private"), (r"yeni (?:bir )?(?:tarayıcı )?penceresi aç|yeni (?:bir )?pencere aç", "tab", "ctrl+n"),
        (r"(?:sayfayı|sekmeyi|siteyi) (?:yenile|tazele)", "tab", "f5"), (r"(?:önceki sayfaya |bir önceki sayfaya )(?:dön|git|geç)|(?:sayfada |bir sayfa )?geri (?:git|dön)", "tab", "alt+left"), (r"(?:sonraki sayfaya )(?:geç|git)|(?:bir sayfa )?ileri git", "tab", "alt+right"),
        (r"(?:sayfayı|yazıları|yazıyı) (?:biraz )?(?:yakınlaştır|büyüt)|yakınlaştır", "tab", "ctrl+plus"), (r"(?:sayfayı|yazıları|yazıyı) (?:biraz )?(?:uzaklaştır|küçült)|uzaklaştır", "tab", "ctrl+minus"), (r"(?:sayfayı|yakınlaştırmayı) (?:sıfırla|normal boyuta getir)", "tab", "ctrl+0"),
        (r"tarayıcıyı tam ekran yap", "tab", "f11"), (r"(?:sayfayı|siteyi|bu sayfayı) (?:yer imlerine|sık kullanılanlara|favorilere) ekle", "tab", "ctrl+d"),
        # düzenleme
        (r"(?:bunu |şunu |seçili(?: olanı| metni| yazıyı)? |seçtiğimi )?kopyala", "keys", "ctrl+c"), (r"(?:buraya |bunu |şuraya )?yapıştır", "keys", "ctrl+v"), (r"(?:hepsini|tümünü|her şeyi|bütün yazıyı|tüm metni) seç", "keys", "ctrl+a"),
        (r"(?:bu )?(?:dosyayı|belgeyi|sayfayı|değişiklikleri) kaydet", "keys", "ctrl+s"), (r"(?:bu )?(?:dosyayı|belgeyi|sayfayı) yazdır", "keys", "ctrl+p"),
        (r"(?:sayfanın |sayfayı )?en (?:alta|altına|aşağı|aşağıya|sona|sonuna) (?:in|git|kaydır)|sayfanın (?:sonuna|altına) (?:in|git)", "keys", "ctrl+end"), (r"(?:sayfanın |sayfayı )?en (?:üste|üstüne|yukarı|yukarıya|başa|başına) (?:çık|git|dön|kaydır)|sayfanın (?:başına|üstüne) (?:çık|git|dön)", "keys", "ctrl+home"),
        (r"(?:biraz |biraz daha )(?:aşağı(?:ya)?) (?:kaydır|in)|aşağı(?:ya)? (?:biraz )?kay(?:dır)?", "scroll", "down"), (r"(?:biraz |biraz daha )(?:yukarı(?:ya)?) (?:kaydır|çık)|yukarı(?:ya)? (?:biraz )?kay(?:dır)?", "scroll", "up"),
        # müzik
        (r"(?:müziği|şarkıyı|videoyu|parçayı) (?:oynat|başlat|devam ettir|sürdür|beklet)|müzi(?:k|ği) durdur|(?:müzik|şarkı|video) (?:dursun|devam etsin)|müziğe devam et", "media", "playpause"), (r"(?:bir sonraki|sıradaki|diğer|başka) (?:şarkı|parça)(?:ya|yı)?(?: geç| çal| aç)?|şarkıyı atla", "media", "next"), (r"(?:bir )?önceki (?:şarkı|parça)yı (?:çal|aç)", "media", "prev"),
        # Windows
        (r"görev yöneticisi(?:ni)?(?: aç| göster)", "run", "tasks"), (r"denetim masası(?:nı)?(?: aç| göster)", "run", "control"), (r"(?:çöp|geri dönüşüm) kutusu(?:nu)? (?:aç|göster)", "run", "bin"), (r"(?:bu bilgisayar|bilgisayarım)(?:ı)? aç", "run", "pc"),
        (r"aygıt yöneticisi(?:ni)? aç", "run", "devices"), (r"ekran alıntısı (?:al|yap|aracı(?:nı)? aç)|ekranın bir (?:kısmını|bölümünü) (?:al|kes|yakala)", "run", "snip"), (r"(?:çöp|geri dönüşüm) kutusunu (?:boşalt|temizle)|çöpü boşalt", "empty_bin", ""),
        (r"emoji (?:paneli(?:ni)?|penceresini|menüsünü|klavyesini) aç|emojileri aç", "hotkey", "win+period"), (r"bildirimleri(?:mi)? (?:aç|göster)|bildirim merkezini aç", "hotkey", "win+n"), (r"hızlı ayarları aç", "hotkey", "win+a"),
        (r"başlat(?: menüsünü)? aç|başlat menüsü(?:nü)?(?: aç)?", "hotkey", "win"), (r"pano(?: geçmişini|yu) (?:aç|göster)", "hotkey", "win+v"), (r"(?:görev görünümünü|açık pencereleri) (?:aç|göster)", "hotkey", "win+tab"), (r"çalıştır(?: penceresini| kutusunu) aç", "hotkey", "win+r"),
        (r"güncelleme(?:leri)? (?:denetle|kontrol et)|windows'?u güncelle", "settings", "update"), (r"(?:windows |bilgisayar(?:ın)? )ayarlar(?:ı|ını)? (?:aç|göster|gir)|ayarları aç|ayarlara (?:gir|git)", "settings", ""),
        (r"(?:windows )?(?P<topic>.+?) ayarlar(?:ı|ını|ına) (?:aç|göster|gir|git|getir)", "settings", "topic"),
        # internet
        (r"(?P<q>.+?)(?:'[yn]?[ıiuü])? (?P<site>google|internet|youtube)'?(?:da|de|ta|te) (?:ara|arat)|(?P<site2>google|internet|youtube)'?(?:da|de|ta|te) (?P<q2>.+?) arat", "find", ""),
        (r"(?:google )?harita(?:lar)?(?:'?da)? (?P<q>.+?)(?:'[yn]?[ıiuü])? (?:göster|ara|bul|aç)|(?P<q2>.+?)(?:'[yn]?[ıiuü])? harita(?:lar)?'?da (?:göster|ara|bul|aç)", "maps", ""),
        (rf"{DOMAIN}(?:'\w+)?(?: sitesini| sitesine| sayfasını| adresini| adresine)? (?:aç|git|gir)", "url", ""), (r"(?P<name>.+?)(?:'?(?:y?[ae])| sitesine| sitesini| sayfasını) (?:git|gir|aç)", "web", "name"),
    ],
    "en": [
        (r"(?:show|open) (?:the |my )?(?:job|task) history", "own", "gecmis"),
        (r"(?:show|open|list|edit) (?:the |my )?(?:scheduled (?:jobs|tasks)|reminders|routines|schedule)", "own", "zaman"), (r"(?:show|open|list|edit) (?:the |my )?saved (?:jobs|tasks)", "own", "isler"), (r"(?:show|open|edit) (?:the |my )?instructions", "own", "talimat"),
        (r"(?:turn (?:the )?(?:volume|sound) (?:all the way up|to (?:the )?max(?:imum)?)|(?:max(?:imum)?|full) volume)", "volume", "100"), (rf"(?:turn (?:the )?volume up|(?:raise|increase) the volume) by {_N} ?(?:%|percent)?", "volume", "+{}"), (rf"(?:turn (?:the )?volume down|(?:lower|decrease) the volume) by {_N} ?(?:%|percent)?", "volume", "-{}"),
        (r"unmute(?: the (?:sound|volume))?", "volume", "+0"), (r"(?:what's|what is|how loud is) the volume(?: level)?(?: at)?", "volume", "?"),
        (r"(?:increase|raise|turn up) the (?:screen )?brightness|(?:turn )?(?:the )?brightness up|brighter", "brightness", "+20"), (r"(?:decrease|lower|reduce|turn down|dim) the (?:screen )?(?:brightness|screen)|(?:turn )?(?:the )?brightness down|dimmer", "brightness", "-20"),
        (rf"(?:set |turn )?(?:the )?(?:screen )?brightness (?:to |at )?{_N} ?(?:%|percent)?", "brightness", "{}"), (r"(?:full|max(?:imum)?) brightness", "brightness", "100"), (r"(?:what's|what is) the brightness", "brightness", "?"),
        (r"(?:what's|what is|how's|how is|check) (?:the |my )?battery(?: level| percentage| status)?|how much battery (?:is|do i have)(?: left)?|battery (?:level|status)", "battery", ""),
        (r"(?:shut ?down|turn off|power off)(?: (?:the |my )?(?:computer|pc))|shut ?down", "power", "off"), (r"(?:restart|reboot)(?: (?:the |my )?(?:computer|pc))", "power", "restart"), (r"(?:put (?:the |my )?(?:computer|pc) to sleep|go to sleep mode|sleep mode)", "power", "sleep"),
        (r"(?:sign|log) out of windows", "power", "logout"), (r"turn off the (?:screen|monitor|display)", "power", "screen"),
        (r"minimi[sz]e(?: (?:this|the))?(?: window)?", "window", "min"), (r"maximi[sz]e(?: (?:this|the))?(?: window)?", "window", "max"), (r"restore (?:this|the) window", "window", "restore"), (r"(?:snap|move|dock) (?:this|the|it)?(?: window)? ?(?:to the )?right(?: side)?", "window", "right"),
        (r"(?:snap|move|dock) (?:this|the|it)?(?: window)? ?(?:to the )?left(?: side)?", "window", "left"), (r"(?:switch|go(?: back)?) to the (?:other|previous|last) window|switch windows?", "window", "other"),
        (r"minimi[sz]e (?:all|every)(?: (?:the |my )?(?:windows|apps))?|minimi[sz]e everything", "hotkey", "win+m"), (r"close (?:all|every)(?: (?:the |my |open )*(?:windows|apps|programs))|close everything", "close_all", ""),
        (r"close (?:all|every)(?: the| my)? (?P<name>.+?) windows?", "close_every", "name"), (r"minimi[sz]e (?:the )?(?P<name>.+?)(?: window)?", "window", "min:name"), (r"maximi[sz]e (?:the )?(?P<name>.+?)(?: window)?", "window", "max:name"),
        (r"(?:switch|go(?: back)?) to (?:the )?(?P<name>.+?)(?: window| app)?|bring (?:up |the )?(?P<name2>.+?) to (?:the )?front", "focus", "name"),
        (r"(?:open )?(?:a )?new tab", "tab", "ctrl+t"), (r"close (?:this |the )?tab", "tab", "ctrl+w"), (r"(?:reopen|restore) (?:the )?(?:last |closed )*tab", "tab", "ctrl+shift+t"), (r"(?:go to (?:the )?|switch to (?:the )?)?next tab", "tab", "ctrl+tab"), (r"(?:go to (?:the )?|switch to (?:the )?)?previous tab", "tab", "ctrl+shift+tab"),
        (r"(?:go|switch) to (?:the )?(?:first tab|tab (?:1|one))", "tab", "ctrl+1"), (r"(?:go|switch) to (?:the )?(?:second tab|tab (?:2|two))", "tab", "ctrl+2"), (r"(?:go|switch) to (?:the )?(?:third tab|tab (?:3|three))", "tab", "ctrl+3"), (r"(?:go|switch) to (?:the )?last tab", "tab", "ctrl+9"),
        (r"(?:open )?(?:a )?(?:new )?(?:incognito|private) (?:tab|window)", "tab", "private"), (r"(?:open )?(?:a )?new (?:browser )?window", "tab", "ctrl+n"), (r"(?:refresh|reload)(?: (?:this|the) (?:page|tab))?", "tab", "f5"), (r"go back(?: a page)?|previous page", "tab", "alt+left"), (r"go forward(?: a page)?|next page", "tab", "alt+right"),
        (r"zoom in", "tab", "ctrl+plus"), (r"zoom out", "tab", "ctrl+minus"), (r"reset (?:the )?zoom", "tab", "ctrl+0"), (r"bookmark (?:this|the) page", "tab", "ctrl+d"),
        (r"copy(?: (?:this|that|it))?", "keys", "ctrl+c"), (r"paste(?: (?:this|that|it))?(?: here)?", "keys", "ctrl+v"), (r"select (?:all|everything)", "keys", "ctrl+a"), (r"save (?:the |this |my )(?:file|document|page|changes)", "keys", "ctrl+s"), (r"print (?:the |this )(?:file|document|page)", "keys", "ctrl+p"),
        (r"(?:scroll|go) (?:all the way |to the )(?:down|bottom)(?: of the page)?", "keys", "ctrl+end"), (r"(?:scroll|go) (?:all the way |to the )(?:up|top)(?: of the page)?", "keys", "ctrl+home"),
        (r"open (?:the )?task manager", "run", "tasks"), (r"open (?:the )?control panel", "run", "control"), (r"open (?:the )?(?:recycle bin|trash)", "run", "bin"), (r"open (?:this|my) (?:pc|computer)", "run", "pc"), (r"open (?:the )?device manager", "run", "devices"), (r"(?:open (?:the )?snipping tool|take a snip)", "run", "snip"),
        (r"empty (?:the )?(?:recycle bin|trash)", "empty_bin", ""), (r"(?:open|show) (?:the )?emojis?(?: panel| picker)?", "hotkey", "win+period"), (r"(?:open|show) (?:the |my )?notifications?(?: center)?", "hotkey", "win+n"), (r"open (?:the )?quick settings", "hotkey", "win+a"), (r"open (?:the )?start(?: menu)?", "hotkey", "win"),
        (r"(?:open|show) (?:the )?clipboard(?: history)?", "hotkey", "win+v"), (r"(?:open|show) (?:the )?task view|show (?:all )?open windows", "hotkey", "win+tab"), (r"check for (?:windows )?updates", "settings", "update"), (r"open (?:the )?(?:windows |system )?settings", "settings", ""),
        (r"(?:open|show|go to) (?:the )?(?:windows )?(?P<topic>.+?) settings", "settings", "topic"),
        (r"(?:google|search) (?P<q>.+?) on (?P<site>google|youtube|the web|the internet)|(?:look up|search) (?P<q2>.+?) on (?P<site2>google|youtube|the web|the internet)", "find", ""),
        (r"(?:show|find|search|open) (?P<q>.+?) (?:on|in) (?:google )?(?:the )?maps?", "maps", ""), (rf"(?:open|go to|visit) (?:the )?(?:www\.)?{DOMAIN}", "url", ""), (r"(?:go to|visit) (?P<name>.+?)(?: website)?", "web", "name"),
    ],
    "es": [
        (r"(?:muestra|muéstrame|abre) (?:el |mi )?historial de tareas", "own", "gecmis"),
        (r"(?:muestra|muéstrame|abre) (?:las |mis )?(?:tareas programadas|recordatorios|rutinas)|(?:muestra|abre) los recordatorios", "own", "zaman"), (r"(?:muestra|muéstrame|abre) (?:las |mis )?tareas guardadas", "own", "isler"), (r"(?:muestra|muéstrame|abre) (?:las |mis )?instrucciones", "own", "talimat"),
        (r"(?:sube|pon) el volumen al máximo", "volume", "100"), (r"(?:sube|aumenta) el brillo", "brightness", "+20"), (r"(?:baja|reduce) el brillo", "brightness", "-20"), (rf"(?:pon|ajusta) el brillo al? {_N} ?(?:%|por ciento)?", "brightness", "{}"),
        (r"cuánta batería (?:queda|tengo)|nivel de (?:la )?batería", "battery", ""), (r"apaga (?:el (?:ordenador|equipo|computador|pc)|la computadora)", "power", "off"), (r"reinicia (?:el (?:ordenador|equipo|computador|pc)|la computadora)", "power", "restart"), (r"(?:suspende (?:el (?:ordenador|equipo|pc)|la computadora))", "power", "sleep"), (r"apaga la pantalla", "power", "screen"),
        (r"minimiza(?: (?:la|esta) ventana)?", "window", "min"), (r"maximiza(?: (?:la|esta) ventana)?", "window", "max"), (r"minimiza (?:todas las ventanas|todo)", "hotkey", "win+m"), (r"cierra (?:todas las ventanas|todo)", "close_all", ""), (r"minimiza (?P<name>.+)", "window", "min:name"), (r"maximiza (?P<name>.+)", "window", "max:name"), (r"(?:cambia|ve|vuelve) a (?P<name>.+)", "focus", "name"),
        (r"(?:abre )?(?:una )?(?:nueva pestaña|pestaña nueva)", "tab", "ctrl+t"), (r"cierra (?:la|esta) pestaña", "tab", "ctrl+w"), (r"(?:reabre|recupera) la (?:última )?pestaña(?: cerrada)?", "tab", "ctrl+shift+t"), (r"(?:ve a la )?(?:siguiente pestaña|pestaña siguiente)", "tab", "ctrl+tab"), (r"(?:ve a la )?pestaña anterior", "tab", "ctrl+shift+tab"),
        (r"(?:actualiza|recarga) la página", "tab", "f5"), (r"(?:vuelve|ve) atrás", "tab", "alt+left"), (r"ve adelante", "tab", "alt+right"), (r"copia(?:lo)?", "keys", "ctrl+c"), (r"pega(?:lo)?", "keys", "ctrl+v"), (r"selecciona todo", "keys", "ctrl+a"), (r"guarda el (?:archivo|documento)", "keys", "ctrl+s"),
        (r"abre el administrador de tareas", "run", "tasks"), (r"abre el panel de control", "run", "control"), (r"abre la papelera", "run", "bin"), (r"vacía la papelera", "empty_bin", ""), (r"abre (?:la )?configuración(?: de windows)?", "settings", ""), (r"abre (?:la )?configuración (?:de |del )(?:la |el )?(?P<topic>.+)", "settings", "topic"),
        (rf"(?:abre|ve a) {DOMAIN}", "url", ""),
    ],
    "fr": [
        (r"(?:affiche|montre|ouvre)(?:-moi)? (?:l['’]|mon )historique des tâches", "own", "gecmis"),
        (r"(?:affiche|montre|ouvre)(?:-moi)? (?:les |mes )?(?:tâches planifiées|rappels|routines)", "own", "zaman"), (r"(?:affiche|montre|ouvre)(?:-moi)? (?:les |mes )?tâches enregistrées", "own", "isler"), (r"(?:affiche|montre|ouvre)(?:-moi)? (?:les |mes )?instructions", "own", "talimat"),
        (r"mets le (?:son|volume) (?:à fond|au maximum)", "volume", "100"), (r"(?:augmente|monte)(?:z)? la luminosité", "brightness", "+20"), (r"(?:baisse|diminue|réduis)(?:z)? la luminosité", "brightness", "-20"), (rf"(?:mets|règle) la luminosité (?:à|sur) {_N} ?(?:%|pour ?cent)?", "brightness", "{}"),
        (r"(?:combien de batterie (?:reste-t-il|il reste)|niveau de (?:la )?batterie)", "battery", ""), (r"(?:éteins|arrête) (?:l'ordinateur|le pc)", "power", "off"), (r"redémarre (?:l'ordinateur|le pc)", "power", "restart"), (r"mets (?:l'ordinateur|le pc) en veille", "power", "sleep"), (r"éteins l'écran", "power", "screen"),
        (r"(?:réduis|minimise)(?: (?:la|cette) fenêtre)", "window", "min"), (r"(?:agrandis|maximise)(?: (?:la|cette) fenêtre)", "window", "max"), (r"(?:réduis|minimise) (?:toutes les fenêtres|tout)", "hotkey", "win+m"), (r"ferme (?:toutes les fenêtres|tout)", "close_all", ""), (r"(?:réduis|minimise) (?P<name>.+)", "window", "min:name"), (r"(?:agrandis|maximise) (?P<name>.+)", "window", "max:name"), (r"(?:passe|va|reviens) (?:à|sur) (?P<name>.+)", "focus", "name"),
        (r"(?:ouvre )?(?:un )?nouvel onglet", "tab", "ctrl+t"), (r"ferme (?:l'|cet )onglet", "tab", "ctrl+w"), (r"rouvre (?:le dernier |l')onglet(?: fermé)?", "tab", "ctrl+shift+t"), (r"onglet suivant", "tab", "ctrl+tab"), (r"onglet précédent", "tab", "ctrl+shift+tab"),
        (r"(?:actualise|recharge|rafraîchis) la page", "tab", "f5"), (r"(?:page précédente|retourne en arrière|reviens en arrière)", "tab", "alt+left"), (r"page suivante", "tab", "alt+right"), (r"copie(?: ça)?", "keys", "ctrl+c"), (r"colle(?: ça)?", "keys", "ctrl+v"), (r"sélectionne tout", "keys", "ctrl+a"), (r"enregistre le (?:fichier|document)", "keys", "ctrl+s"),
        (r"ouvre le gestionnaire des tâches", "run", "tasks"), (r"ouvre le panneau de configuration", "run", "control"), (r"ouvre la corbeille", "run", "bin"), (r"vide la corbeille", "empty_bin", ""), (r"ouvre les paramètres(?: windows| de windows)?", "settings", ""), (r"ouvre les paramètres (?:de |du |des |d')(?:la |l')?(?P<topic>.+)", "settings", "topic"),
        (rf"(?:ouvre|va sur) {DOMAIN}", "url", ""),
    ],
    "de": [
        (r"(?:zeige?|öffne) (?:mir )?(?:den |meinen )?aufgabenverlauf", "own", "gecmis"),
        (r"(?:zeige?|öffne) (?:mir )?(?:die |meine )?(?:geplanten aufgaben|erinnerungen|routinen)", "own", "zaman"), (r"(?:zeige?|öffne) (?:mir )?(?:die |meine )?gespeicherten aufgaben", "own", "isler"), (r"(?:zeige?|öffne) (?:mir )?(?:die |meine )?anweisungen", "own", "talimat"),
        (r"(?:volle lautstärke|lautstärke auf maximum)", "volume", "100"), (r"(?:erhöhe die helligkeit|heller|mach(?: es)? heller)", "brightness", "+20"), (r"(?:verringere|senke) die helligkeit|dunkler|mach(?: es)? dunkler", "brightness", "-20"), (rf"(?:stell(?:e)?|setz(?:e)?) die helligkeit auf {_N} ?(?:%|prozent)?", "brightness", "{}"),
        (r"(?:wie voll ist der akku|wie viel akku (?:habe ich|ist)(?: noch)?|akkustand)", "battery", ""), (r"(?:fahr(?:e)?|schalte?) (?:den |meinen )?(?:computer|pc|rechner) (?:herunter|runter|aus)|(?:computer|pc) (?:herunterfahren|ausschalten)", "power", "off"), (r"starte? (?:den )?(?:computer|pc|rechner) neu|(?:computer|pc) neu ?starten", "power", "restart"),
        (r"(?:versetze )?(?:den )?(?:computer|pc) in (?:den )?(?:ruhezustand|energiesparmodus)(?: versetzen)?", "power", "sleep"), (r"schalte? den bildschirm aus|bildschirm ausschalten", "power", "screen"),
        (r"(?:minimiere )(?:das|dieses) fenster|fenster minimieren", "window", "min"), (r"(?:maximiere )(?:das|dieses) fenster|fenster maximieren", "window", "max"), (r"(?:minimiere )(?:alle fenster|alles)|alle fenster minimieren", "hotkey", "win+m"), (r"schließe? (?:alle fenster|alles)|alle fenster schließen", "close_all", ""),
        (r"minimiere (?P<name>.+)|(?P<name2>.+) minimieren", "window", "min:name"), (r"maximiere (?P<name>.+)|(?P<name2>.+) maximieren", "window", "max:name"), (r"wechs(?:el|le) zu (?P<name>.+)", "focus", "name"),
        (r"(?:öffne )?(?:einen )?neue[rn]? tab(?: öffnen)?", "tab", "ctrl+t"), (r"schließe? (?:den|diesen) tab|tab schließen", "tab", "ctrl+w"), (r"(?:letzten |geschlossenen )+tab wieder öffnen", "tab", "ctrl+shift+t"), (r"nächster tab", "tab", "ctrl+tab"), (r"vorheriger tab", "tab", "ctrl+shift+tab"),
        (r"(?:aktualisiere|lade) die seite(?: neu)?|seite (?:aktualisieren|neu laden)", "tab", "f5"), (r"(?:geh(?:e)? )?zurück|vorherige seite", "tab", "alt+left"), (r"nächste seite", "tab", "alt+right"), (r"kopier(?:e|en)?(?: das)?", "keys", "ctrl+c"), (r"(?:füge? (?:das |es )?ein|einfügen)", "keys", "ctrl+v"), (r"(?:wähle alles aus|alles (?:auswählen|markieren)|markiere alles)", "keys", "ctrl+a"), (r"speicher(?:e)? (?:die datei|das dokument)", "keys", "ctrl+s"),
        (r"öffne den task-?manager|task-?manager öffnen", "run", "tasks"), (r"öffne die systemsteuerung|systemsteuerung öffnen", "run", "control"), (r"öffne den papierkorb|papierkorb öffnen", "run", "bin"), (r"(?:leere den papierkorb|papierkorb leeren)", "empty_bin", ""), (r"öffne die (?:windows-?)?einstellungen|einstellungen öffnen", "settings", ""), (r"öffne die (?P<topic>.+?)-?einstellungen|(?P<topic2>.+?)-?einstellungen öffnen", "settings", "topic"),
        (rf"(?:öffne|geh(?:e)? (?:zu|auf)) {DOMAIN}", "url", ""),
    ],
    "pt": [
        (r"(?:mostr[ea]|abr[ea]) (?:o |meu )?histórico de tarefas", "own", "gecmis"),
        (r"(?:mostr[ea]|abr[ea]) (?:as |os |minhas |meus )?(?:tarefas agendadas|lembretes|rotinas)", "own", "zaman"), (r"(?:mostr[ea]|abr[ea]) (?:as |minhas )?tarefas salvas", "own", "isler"), (r"(?:mostr[ea]|abr[ea]) (?:as |minhas )?instruções", "own", "talimat"),
        (r"(?:coloqu?[ea]|bot[ae]) o (?:volume|som) no máximo", "volume", "100"), (r"(?:aument(?:a|e)) o brilho", "brightness", "+20"), (r"(?:diminu(?:i|a)|abaix(?:a|e)|reduz(?:a)?) o brilho", "brightness", "-20"), (rf"(?:coloqu?[ea]|ajust[ea]) o brilho (?:em|para) {_N} ?(?:%|por cento)?", "brightness", "{}"),
        (r"quanta bateria (?:tenho|resta)|nível d[ae] bateria", "battery", ""), (r"deslig(?:a|ue) o (?:computador|pc)", "power", "off"), (r"reinici(?:a|e) o (?:computador|pc)", "power", "restart"), (r"(?:suspend[ea] o (?:computador|pc)|coloqu?[ea] o (?:computador|pc) para dormir)", "power", "sleep"), (r"deslig(?:a|ue) a tela", "power", "screen"),
        (r"minimiz(?:a|e)(?: (?:a|esta|essa) janela)?", "window", "min"), (r"maximiz(?:a|e)(?: (?:a|esta|essa) janela)?", "window", "max"), (r"minimiz(?:a|e) (?:todas as janelas|tudo)", "hotkey", "win+m"), (r"fech(?:a|e) (?:todas as janelas|tudo)", "close_all", ""), (r"minimiz(?:a|e) (?:o |a )?(?P<name>.+)", "window", "min:name"), (r"maximiz(?:a|e) (?:o |a )?(?P<name>.+)", "window", "max:name"), (r"(?:mud[ea]|vá|vai|volt[ea]) para (?:o |a )?(?P<name>.+)", "focus", "name"),
        (r"(?:abr[ea] )?(?:uma )?(?:nova (?:aba|guia))", "tab", "ctrl+t"), (r"fech(?:a|e) (?:a|esta|essa) (?:aba|guia)", "tab", "ctrl+w"), (r"reabr[ea] a (?:última )?(?:aba|guia)(?: fechada)?", "tab", "ctrl+shift+t"), (r"próxima (?:aba|guia)", "tab", "ctrl+tab"), (r"(?:aba|guia) anterior", "tab", "ctrl+shift+tab"),
        (r"(?:atualiz(?:a|e)|recarreg(?:a|ue)) a página", "tab", "f5"), (r"(?:volt[ea]|página anterior)", "tab", "alt+left"), (r"próxima página", "tab", "alt+right"), (r"copi(?:a|e)(?: isso)?", "keys", "ctrl+c"), (r"col(?:a|e)(?: isso)?", "keys", "ctrl+v"), (r"selecion(?:a|e) tudo", "keys", "ctrl+a"), (r"salv(?:a|e) o (?:arquivo|documento)", "keys", "ctrl+s"),
        (r"abr[ea] o gerenciador de tarefas", "run", "tasks"), (r"abr[ea] o painel de controle", "run", "control"), (r"abr[ea] a lixeira", "run", "bin"), (r"esvazi(?:a|e) a lixeira", "empty_bin", ""), (r"abr[ea] as configurações(?: do windows)?", "settings", ""), (r"abr[ea] as configurações (?:de |do |da )(?P<topic>.+)", "settings", "topic"),
        (rf"(?:abr[ea]|vá para|acess[ea]) (?:o )?{DOMAIN}", "url", ""),
    ],
}

AND = {"tr": r"ve(?: sonra| ardından)?|(?:daha )?sonra(?: da)?|ardından", "en": r"and(?: then)?|then", "es": r"y(?: luego| después)?|luego|después", "fr": r"et(?: puis| ensuite)?|puis|ensuite", "de": r"und(?: dann| danach)?|dann|danach", "pt": r"e(?: depois| então)?|depois|então"}
# Tek başına ad olamayan sözler: "ilkini aç", "bunu kapat" ne kastedildiğini bilmeyi gerektirir
POINTS = re.compile(r"(?:bunu|şunu|onu|bunları|şunları|onları|ilkini|\w+(?:ıncı|inci|uncu|üncü|ncı|nci)(?:sını|sini|yu|yü)|sonuncusunu|hepsini|ikisini(?: de)?|öbürünü|diğerini|it|this|that|them|these|those|first|(?:first|second|last) one|lo|la|ça|le|es|isso|\W*)")
# Uygulama adı çıkmadıysa bunlar bir ekranın, sayfanın ya da aygıtın parçasıdır: "bulamadım" demek yerine model bakar
THINGS = re.compile(r"\b(?:sekme|pencere|mod[uı]?\b|wi-?fi|bluetooth|mikrofon|kamera|altyazı|mesaj|mail|e-posta|video|şarkı|müzi|sayfa|link|bağlantı|menü|resm|resim|fotoğraf|liste|kanal|haber|tab\b|mode\b|music|song|page|menu|message|email|photo|playlist|news|modo|música|canción|mensaje|musique|chanson|musik|lied|nachricht|mensagem)")
_KEYS = {"enter": "enter|giriş|intro|entrée|eingabe(?:taste)?|return", "esc": "esc|escape|kaçış", "space": "boşluk|boşluğ|space|espacio|barra espaciadora|espace|leertaste|espaço", "tab": "tab", "delete": "delete|del|entf|supr|suppr", "backspace": "backspace|geri silme",
         "up": "yukarı(?: ok)?|up(?: arrow)?|arriba|haut|oben|cima", "down": "aşağı(?: ok)?|down(?: arrow)?|abajo|bas|unten|baixo", "left": "sol(?: ok)?|left(?: arrow)?|izquierda|gauche|links|esquerda", "right": "sağ(?: ok)?|right(?: arrow)?|derecha|droite|rechts|direita",
         "home": "home", "end": "end", "pageup": "page ?up", "pagedown": "page ?down", "ctrl": "ctrl|control|kontrol|strg", "alt": "alt", "shift": "shift|umschalt", "win": "win|windows"}
PRESS = {"tr": r"(.+?)(?: (?:tuşuna|tuşlarına|tuşu|kısayoluna))? bas", "en": r"(?:press|hit)(?: the)? (.+?)(?: keys?)?", "es": r"(?:pulsa|presiona)(?: la tecla)? (.+)", "fr": r"appuie(?:z)? sur(?: la touche)? (.+)", "de": r"drück(?:e)?(?: die taste)? (.+)", "pt": r"(?:apert[ea]|pression[ea])(?: a tecla)? (.+)"}


def keys(said: str) -> str:
    """"ctrl shift t'ye" → "ctrl+shift+t"; bilinmeyen bir parça varsa boş."""
    said = re.sub(r"'\w{1,3}$", "", said.strip())
    said = re.sub(r"\s*(?:\+| artı | ile | ve | and | plus )\s*", " ", said)
    out = []
    while said:
        for name, words in _KEYS.items():
            if m := re.match(rf"(?:{words})(?:y?[ae])?(?= |$)", said):
                out.append(name)
                break
        else:
            m = re.match(r"(f(?:1[0-2]|[1-9])|[a-z0-9])(?:y?[ae])?(?= |$)", said)
            if not m:
                return ""
            out.append(m[1])
        said = said[m.end():].strip()
    mods = {"ctrl", "alt", "shift", "win"}
    if not out or any(k not in mods for k in out[:-1]) or len(set(out)) != len(out) or out[-1] in mods and out != ["win"] or out == ["ctrl", "alt", "delete"] or len(out) == 1 and len(out[0]) == 1:
        return ""
    return "+".join(out)


def topic(said: str) -> str | None:
    return next((k for k, words in _TOPICS.items() if re.fullmatch(rf"(?:{words})(?:'?s[ıiuü]|lar|ler)?", said.strip())), None)


_OPS = {"+": r"\+|artı|plus|más|mais", "-": r"-|eksi|minus|menos|moins", "*": r"\*|x|×|kere|çarpı|kez|times|por|fois|mal|vezes", "/": r"/|÷|:|bölü|divided by|over|entre|dividido por|divisé par|geteilt durch"}
_NUM = r"(\d{1,12}(?:[.,]\d{1,6})?)"
_ASK = r"(?:'?\w{1,3})? ?(?:kaç(?: eder| yapar| ediyor)?|eder|ne eder|ne kadar(?: eder)?|=)"
_ASKED = re.compile(rf"(?:what(?:'s| is) |how much is |cuánto es |combien font |(?:wie ?viel|was) ist |quanto é )?{_NUM} ?({'|'.join(_OPS.values())}) ?{_NUM}({_ASK})?", re.I)


def calc(raw: str) -> str:
    """İki sayılık hesap: "25 kere 4 kaç eder" → "25 × 4 = 100". Hesap değilse boş."""
    num = lambda t: float(t.replace(",", "."))
    show = lambda v: f"{round(v, 6):.6f}".rstrip("0").rstrip(".")
    comma = "," if re.search(r"\d,\d", raw) or not re.search(r"\d\.\d", raw) else "."
    if m := re.fullmatch(rf"{_NUM}(?:'?\w{{1,3}})? (?:yüzde |%){_NUM}(?:'?\w{{1,3}})?(?: (?:kaç(?: eder| yapar)?|ne kadar|eder))?", raw, re.I) or re.fullmatch(rf"(?:what(?:'s| is) )(?P<p>\d+(?:\.\d+)?) ?(?:%|percent) of (?P<n>\d+(?:\.\d+)?)", raw, re.I):
        n, p = (m["n"], m["p"]) if "n" in m.groupdict() else m.groups()
        return f"{n} × %{p} = {show(num(n) * num(p) / 100).replace('.', comma)}"
    m = _ASKED.fullmatch(raw)
    if not m:
        return ""
    op = next(k for k, words in _OPS.items() if re.fullmatch(words, m[2], re.I))
    if not m[4] and m[2] in "-/:" and raw[0].isdigit():  # "5-3", "3/4" tek başına hesap olmayabilir
        return ""
    a, b = num(m[1]), num(m[3])
    if op == "/" and not b:
        return ""
    value = {"+": a + b, "-": a - b, "*": a * b, "/": a / b if b else 0}[op]
    return f"{m[1]} {dict(zip('+-*/', '+−×÷'))[op]} {m[3]} = {show(value).replace('.', comma)}"

# Anlık komut sanılmaması gereken sözler: "her gün Chrome aç", "10 dakika sonra sesi kapat"
TIMED = re.compile(r"\b(?:her (?:gün|sabah|akşam|gece|hafta|ay|saat|\d|pazar|salı|çarşamba|perşembe|cuma)|hergün|yarın|saat \d|\d+ (?:dakika|dk|saat|gün|saniye)|every (?:day|morning|evening|night|week|month|hour|\d)|tomorrow|in \d+ (?:min|hour|day)|at \d|"
                   r"cada |mañana|en \d+ (?:min|hora)|a las \d|chaque |tous les|demain|dans \d+ (?:min|heure)|à \d|jeden |jede |täglich|morgen|in \d+ (?:stunde|tag)|um \d|todo dia|todos os|amanhã|em \d+ (?:min|hora)|às \d)", re.I)
