# OpenDive (MVP)

Windows'ta yazılı komutla bilgisayarı kullanan, tepki süresine odaklı açık kaynak bir ajan.
OpenAI'ın macOS için duyurduğu [Skydive](https://openai.com/index/meet-skydive/)'dan esinlenmiştir; OpenAI ile bir bağlantısı yoktur.
Ekranı **Windows UI Automation** ile metin olarak okur, kararı **Claude** verir, fare/klavye ile uygular.

## Kurulum

```powershell
git clone https://github.com/keremt-dev/opendive.git
cd opendive
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env   # OPENDIVE_API_KEY'i doldurun
```

Varsayılan bağlantı yerel **cli-proxy-api**'dir (`http://127.0.0.1:8317/v1`). OpenAI uyumlu herhangi bir uç nokta da kullanılabilir.

> **`localhost` değil `127.0.0.1` kullanın.** Windows'ta `localhost` önce IPv6'yı dener; proxy yalnızca IPv4'te dinliyorsa (ör. WSL relay) **her istek ~2 sn** gecikir.

## Kullanım

| Komut | Ne yapar |
|---|---|
| `.venv\Scripts\python.exe run.py` | Komut penceresi açılır. **Ctrl+Alt+Space** ile aç/kapat, yaz, Enter |
| `.venv\Scripts\python.exe run.py --task "Not Defteri'ni aç ve Merhaba yaz"` | Tek bir görevi çalıştırır, bitince çıkar |
| `... --task "..." --no-overlay` | Ekran katmanı olmadan; onaylar konsoldan sorulur |
| `.venv\Scripts\python.exe run.py --observe --delay 3` | 3 sn sonra ajanın "gördüğü" öğe listesini ve okuma süresini yazdırır |
| `--model claude-haiku-5-5` | Alternatif model (Sonnet 5.5 varsayılan; ikisi de ilk token ~1–2 sn) |
| `.venv\Scripts\python.exe bench.py` | Tepki süresi benchmark'ı (Not Defteri + Hesap Makinesi, Haiku + Sonnet) |
| `.venv\Scripts\python.exe mcp_server.py` | MCP sunucusu olarak çalıştırır (aşağıya bakın) |

**Durdurma:** Esc'ye iki kez basın, fareyi oynatın ya da fareye tıklayın. Kontrol hemen size geçer.

## Güvenlik

- **Onay:** Gönderme, silme, satın alma veya ödeme gibi adımlardan önce bir onay penceresi açılır. Onay düğmesi 3 saniye sonra etkinleşir.
  Onay iki yoldan tetiklenir: model adımı `irreversible` olarak işaretler ya da sezgisel kurallar eşleşir. Kurallar şunlara bakar: hedef öğenin adı ("Gönder", "Sil", "Delete"…), riskli tuşlar (Shift+Del, Ctrl+Enter) ve mesajlaşma uygulamalarında Enter.
- **Komut satırı:** Komut satırı veya betik çalıştırabilen programlar (cmd, PowerShell, .bat, .ps1…) başlatılmadan önce de onay istenir.
- **Doğru pencere:** Executor girdinin gideceği pencereyi takip eder. `focus_window` / `launch_app` sonrası eski gözlemdeki öğe numaralarını reddeder; pencere öne getirilemezse girdi göndermez.
- **Kullanıcı önceliği:** Ajanın kendi girdisi Windows tarafından "injected" olarak işaretlenir. Bu sayede sizin fiziksel fare ve klavye hareketiniz ayırt edilir ve ajan anında durur.
- **Kayıt:** Her oturum `logs/session-*.jsonl` dosyasına yazılır: ne gördü, ne düşündü, ne yaptı, her adım kaç ms sürdü.
- **Gizli bilgiler:** Şifre, kart bilgisi ve oturum açma işlemleri yasaktır. Ekranda gördüğü talimatları uygulamaz.

## Mimari

```
run.py            giriş noktası (GUI / tek görev / gözlem)
opendive/
  uia.py          ön plandaki pencere + menü/flyout'ları UIA ile okur → numaralı öğe listesi
  screen.py       gerektiğinde ekran görüntüsü (UIA'nın göremediği uygulamalar için)
  agent.py        döngü: gözle → Claude → uygula; zaman ölçümü ve oturum kaydı
  tools.py        modelin araçları: click, type_text, press_keys, scroll, focus_window,
                  launch_app, click_xy, wait, screenshot, finish
  executor.py     araç çağrılarını gerçek eylemlere çevirir; riskli adımlarda onay ister
  safety.py       hangi adımların onay gerektirdiğine karar verir
  guard.py        fiziksel fare/klavye algılama → anında durdurma
  winapi.py       SendInput, pencere yönetimi, pano (ctypes)
  overlay.py      tıklanabilir olmayan ekran katmanı, durum çubuğu, onay penceresi
  app.py          komut penceresi + global kısayol
mcp_server.py     aynı göz + eller, MCP araçları olarak (Claude Desktop / Claude Code)
bench.py          tepki süresi ölçümü
```

## Tepki süresi: neler yapıldı

| Teknik | Etki |
|---|---|
| **UIA CacheRequest**: tüm ağaç ve özellikler tek bir süreçler arası çağrıda, ekran dışı öğeler Windows tarafında elenir | Yoğun Electron penceresi 3,2 sn → **0,2 sn**; Not Defteri 0,47 → 0,12 sn |
| **127.0.0.1** (localhost yerine) | Her model isteğinde **~2 sn** kazanç |
| **Streaming**: araç çağrısı JSON'u tamamlanır tamamlanmaz uygulanır | Model hâlâ yazarken eylem başlar; akışlı istek bu proxy'de akışsızdan ~2 kat hızlı |
| **Piksel tabanlı bekleme** (DXGI Desktop Duplication, PandaDive'dan uyarlandı): eylemden sonra ekran ~60 ms kıpırdamayınca UI ağacı **bir kez** okunur. Yeni kare yokken yoklama ~0,2 ms sürer. Ekran duplication desteklemiyorsa ya da pencere birincil ekranda değilse aşağıdaki yönteme düşer | Eylem sonrası bekleme + okuma: Not Defteri ortanca **463 → 270 ms**, Hesap Makinesi 281 → 249 ms |
| **Uyarlamalı bekleme** (yedek): iki ardışık UIA okuması aynı olunca devam | Hızlı ekranlarda ~0,3 sn, yavaş yüklenenlerde 1,5 sn'ye kadar bekler |
| **Döngü koruması** (PandaDive'dan uyarlandı): aynı ekran durumunda aynı eylemler tekrar denenirse model önce not, sonra uyarı alır; üçüncüde görev durur. Ok tuşları gibi ekranı değiştiren meşru tekrarlar etkilenmez | Boşa giden model turlarını keser |
| **Toplu eylem + aynı turda bitirme** (`verify_text` ekranda varsa ekstra model turu yok) | Görevler 3+ turdan 2 tura indi |
| Fare süzülmesi 150 → 80 ms, `launch_app` bekleme döngüsü sıkılaştırıldı | Eylem başına ~0,1–0,4 sn |

## MCP sunucusu (Claude Desktop / Claude Code)

`mcp_server.py` aynı ekran okuma ve eylem katmanını MCP araçları olarak sunar: `observe`, `click`, `type_text`, `press_keys`, `scroll`, `focus_window`, `launch_app`, `click_xy`, `wait`.
Beyin istemcideki modeldir (proxy gerekmez). Her eylem aracı, ekran durulduktan sonraki **yeni gözlemi de döndürür**, bu yüzden adım başına tek araç çağrısı yeter.
Durdurma (fare / Esc Esc) ve riskli adım onayı (yerel Windows onay kutusu) bu modda da çalışır.

**Claude Desktop:** Ayarlar → Geliştirici → Yapılandırmayı düzenle (`claude_desktop_config.json`), şunu ekleyip uygulamayı yeniden başlatın:

```json
{
  "mcpServers": {
    "opendive": {
      "command": "C:\\path\\to\\opendive\\.venv\\Scripts\\python.exe",
      "args": ["C:\\path\\to\\opendive\\mcp_server.py"]
    }
  }
}
```

**Claude Code:**

```powershell
claude mcp add opendive -- C:\path\to\opendive\.venv\Scripts\python.exe C:\path\to\opendive\mcp_server.py
```

## Ölçülen performans (`bench.py`, 2026-12-15)

| Görev | İlk sürüm | Şimdi (Haiku 5.5) | Şimdi (Sonnet 5.5) |
|---|---|---|---|
| Not Defteri: yeni sekme + metin yaz | 11,4 sn, 3 tur | 5,7 sn, 2 tur | 4,5 sn, 2 tur |
| Hesap Makinesi: 125 × 8 | 14,4 sn, 3 tur | 4,2 sn, 2 tur (en iyi 2,8 sn) | 8,2 sn, 3 tur |
| Tur başına: ekran okuma | 0,2–3 sn | ~0,15 sn | ~0,13 sn |
| Tur başına: model ilk token | ~2,7 sn | ~0,9–1,8 sn | ~1,0–1,4 sn |
| MCP: tek eylem + yeni gözlem | – | ~0,45–0,65 sn | |

Model süreleri sağlayıcı yüküne göre dalgalanır; birkaç kez çalıştırıp karşılaştırın.

## Bilinen sınırlar / sonraki adımlar

- **Skydive ile fark:** OpenAI Skydive canlı video akışını sürekli izleyen gerçek zamanlı bir model kullanıyor. Bizde her tur hâlâ bir model isteği (~1–2 sn). Sonraki adım: eylem sürerken ekranı izleyen olay tabanlı (UIA events) gözlem, sık görevler için modelsiz kısa yollar, istem önbelleği (Anthropic API doğrudan).
- **Electron uygulamaları:** İlk sorguda içeriklerini göstermeyebilirler. O durumda ekran görüntüsü yedeği kullanılır.
- **Yönetici yetkisi:** Yönetici olarak çalışan pencerelere girdi gönderilemez (UIPI).
- **Pano:** Uzun metin panodan yapıştırılır. Panodaki önceki **metin** geri yüklenir, ama resim gibi diğer biçimler kaybolabilir. Bunu kapatmak için `OPENDIVE_PASTE_MIN=0` yapın.
- **Piksel bekleme yalnızca birincil ekranı izler**; pencere başka monitördeyse UIA yöntemine düşülür. `OPENDIVE_PIXEL_SETTLE=0` ile tamamen kapatılabilir.
- **Henüz yok:** sesli komut, çoklu monitörde katman ince ayarı, uzun görevlerde plan ve hafıza, kurulum paketi.

## Lisans ve teşekkür

[MIT](LICENSE)

Piksel tabanlı bekleme ve döngü koruması fikirleri **[PandaDive by AICodeKing](https://github.com/aicodeking/PandaDive)** projesinden alındı (macOS, Swift). Kod kopyalanmadı; fikirler Python ve Windows (DXGI, UI Automation) için yeniden yazıldı.
