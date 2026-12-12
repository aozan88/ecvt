# ECVT Roadmap · Etap 3 (v2.0.0 → v3.0.0-beta → v3.0.0)

Son güncelleme: 11 Ara 2026 · Plan, sıra ve gerekçeler: Claude Project 00 (Master Plan v8; v7 Etap 1–2 arşivi) · **Durum: bu dosya** (çelişkide bu dosya kazanır)

Her PR ilgili kutuyu işaretler ve yanına PR linkini yazar. Bir milestone; kapı listesi tam, `python scripts/gate_check.py Mx` PASS ve tag atılmışsa kapanır. Tag atılmış bir milestone açık tutulmaz; kalan iş bir patch sürümüne ya da sonraki milestone'a taşınır. Etap 3'te milestone'larda tarih yok; hedef Aralık sonu `v3.0.0-beta.1`, biten milestone hemen tag'lenir.

## Ürün tezi ve Beta tanımı

ECVT bir değişikliğin domain üzerindeki etkisini graph'tan çıkarır, etkilenen senaryoları seçer, gereken yeni edge case'leri üretir ve doğrular (Etap 2, ADR 0026). Etap 3 bunu başka birinin gerçek sistemine taşır.

**Beta'da ECVT:** başka bir sistemin repo / doküman / DB şeması / entegrasyon / API'sine tek erişim katmanından güvenli ve denetlenebilir bağlanır; o sistemin kendi testlerinden hangilerinin kırılacağını söyler; what-if ekranı; deterministik watcher'larla dinler, birime ve diğer domain'in ECVT'sine bildirir; kabul kriterlerini doğrular.

Sıra: **M8 → M9 → M10 → M11 → Beta** (`v3.0.0-beta.1`), ardından Beta geri bildirimiyle **K** (Karar İncelemesi) ve **M12 GA** (`v3.0.0`). Eklenen katmanlar (erişim, güvenlik / audit, watcher → change record, Agent Console, federasyon v0): [`docs/02-architecture/etap3-layers.md`](docs/02-architecture/etap3-layers.md); mevcut pipeline değişmez.

## Etap 1 · kapandı

- [x] M0 · `v0.0.1` · M1 · `v0.3.0` · M2 · `v0.5.0` (G2 #32) · M3 · `v1.0.0` (G3, #47)
- [x] v1.0.1 · M3 kapanış patch'i · #52 · CHANGELOG `[1.0.1]`; tag `v1.0.1` (710ed7a) M8-T13'te sahibinde

## Etap 2 · kapandı

- [x] M4 `v1.1.0` · M5 `v1.2.0` · M6 `v1.3.0` (+ `v1.3.1`) · M7 `v2.0.0` (10 Ara 2026, #148; G7 tag sonrası 15 / 15 PASS, 11 Ara). Change Impact v1–v2 (API, config, şema, karar, entegrasyon), Domain Map, a07 / a08 / a09, hibrit seçim, impact-on-PR, 2026 retrosu. Kutular, ölçümler ve kapılar: [`docs/10-roadmap/etap2.md`](docs/10-roadmap/etap2.md).

## İlkeler

1. **Agent yalnız karar gereken yerde** (ADR 0017): agent döngüsü, tek LLM adımı ya da kod. Bir adımın LLM'e geçmesine ölçümle karar verilir; parse, diff ve graph izleme kodla yapılır.
2. **Ölçüm disiplini.** `eval_runner --runs N` (N ≥ 5; kıyas n ≥ 10 / taraf), havuzlanmış sonuç, tek değişiklik. Referans değişince eski rakamla kıyas yapılmaz.
3. **Ground truth** agent'a, prompt'a ve few-shot örneklerine girmez.
4. **Hedef sistemden ve değişiklik dokümanlarından gelen her metin güvenilmez girdidir;** prompt'a talimat olarak girmez.
5. **Haiku varsayılan;** büyük model yalnız ölçümle.
6. **Maliyet** koşu başına `run.json`'a yazılır.
7. **Repo public:** kurum kodu, kurum verisi ve kişisel veri girmez.
8. **İzlenebilirlik zorunlu:** her senaryo hangi endpoint, entity ve kurala bağlı olduğunu taşır.
9. **Ölçüm kademeleri** (ADR 0025): her PR çevrimdışı ve ücretsiz; karar PR'ı yalnız kendi değişikliğini ölçer; faz kapısı her milestone'da judge ile yeniden ölçer; etap benchmark'ı etap başına bir kez. Dışarıda alıntılanan her sayı judge ile ya da etiketli cevaplarla puanlanmıştır ve n ile aralığını söyler.
10. **Kapı ve tag** (`gates/README.md`): tag öncesi, tag'i kontrol eden maddeler dışındaki tüm kontroller PASS (`gate_check.py Mx --pre-tag`); tag sonrası kapı yeniden koşulur ve tam PASS (n / n) tarihiyle buraya yazılır.
11. **Sürekli çalışan otonom LLM agent yok** (Master Plan v8 D-7; ADR 0043, 0044). Dinleme deterministik watcher'larla: watcher → change record → mevcut pipeline. Watcher ve agent ayarları sistem ayarıdır (`ecvt.yaml` + Settings / Agent Console), her değişiklik audit'e yazılır.
12. **Başkasının sisteminde güvenlik tabanı:** credential yalnız env / secret manager'da, config'e yazılmaz; kaynak başına `send_to_model`; prod'da yalnız güvenli metot; her koşu audit'li. PR varsayılanı walk, $0, secret yok.
13. **Erişim yoksa iş durmaz:** fixture / mock ile yapılır, PR "erişim bekliyor" diye işaretlenir. Özel sistemden public'e yalnız toplu oran çıkar (ADR 0032, 0038).
14. **Kontrol üç katmanlı** (D-8): kapı dosyası + eval; milestone sonunda işi yapmamış ayrı bir review agent'ı repoyu sıfırdan okur; Project 00'da "[Beta-review Mx · öncesi | sonrası]". Kritik bulgu tag'i bloklar. Bugfix bitmeden faz geçilmez.

## Etap 3 kararları (Master Plan v8 § 3, 11 Ara)

| # | Karar | Repoda |
| --- | --- | --- |
| D-1 | Yatay projeler (01–09) kapandı; dökümleri Project 00'da `archive/horizontal/NN-*.md`. Arşivdeki "belirsiz" işaretleri karar değildir | `docs/03-agents/archive/` (PR 1, erişim bekliyor) |
| D-2 | Dinleme deterministik watcher'larla, LLM dinlemez | M10, ilke 11 |
| D-3 | Agent Console: agent başına ayar, eval, maliyet, son kararlar + kanıt; ayar `ecvt.yaml`'a | M9 |
| D-4 | Federasyon hub-spoke; v0 git tabanlı registry, yeni altyapı yok | M10, ADR 0047 (Proposed) |
| D-5 | "Gerçek projede çıkanlar" tablosunun tamamı Beta kapsamında; kayarsa kesme sırası | aşağıda |
| D-6 | Lisans MIT, K'ye kadar; dış katkı öncesi DCO; CI'da lisans taraması; BYOK | M8-T11, K |
| D-7 | Sürekli çalışan otonom LLM agent yok | ilke 11 |
| D-8 | Kontrol üç katmanlı | ilke 14 |

## Başlamadan · sahibinin açık işleri (kod yok)

| İş | Durum |
| --- | --- |
| Push edilmemiş dallar: `feature/manager-m3-t5` (3b31680), `feature/m7-t0-router-prompt` (fe06e3b), 1cf0ec7, f53f704 (a05 SKILL'in geniş sürümü). Her biri push ya da "terk"; karar buraya yazılır | [ ] karar bekliyor (commit'ler bu repoda / CI'da yok) |
| Project 08'in a08-*.md dosyaları (M3-T4 tasarımı + 2 şablon) → `docs/03-agents/reporting/` | [ ] dosyalar bekleniyor |
| Yatay proje dökümleri (9 döküm + a01 / a02 / a06 / a08 tasarımları) sahibinin makinesinde `docs/03-agents/projects-archive/` altında, untracked ve `.gitignore`'da (#150) → `python scripts/privacy_check.py --path docs/03-agents/projects-archive` geçen dosyalar `docs/03-agents/archive/`'a; `a08-report-design.md` + iki şablon `docs/03-agents/reporting/`'e. Geçmeyen satır çıkar, yalnız Project 00'da kalır | [ ] bulut oturumu klasöre erişemiyor; sahibi taşır ya da klasörü açar |
| `git tag -a v1.0.1 710ed7a` + push | [ ] M8-T13 |
| Erişim (v8 § 10): ikinci gerçek repo + dokümanları, şema okuyan DB kullanıcısı, test ortamı + rol başına kullanıcı, sahip etiketlemesi; PyPI hesabı + trusted publisher; Azure DevOps org + GitLab hesabı | [ ] M8 başı / ortası |

## M8 · Gerçek projeye bağlan · `v2.1.0`

> Kaynak: Master Plan v8 § 4, § 7. Erişim gelmeden yapılan iş fixture / mock'la, PR'da "erişim bekliyor". Kapı `gates/M8.yaml`.

- [ ] M8-T0 Etap 3 kickoff (kod yok): bu ROADMAP, Etap 2 detayı `docs/10-roadmap/etap2.md`'ye; mimari katmanlar; ADR indeksi `docs/11-decisions/README.md` (eski numara eşlemesi, 0004 boşluğu, standart sapmaları); STUB spec'ler dolduruldu / ertelendi; CLAUDE.md'lerde DRAFT kalktı, plan kaynağı v8; Proposed ADR taslakları 0045–0049; `gates/M8.yaml`; arşiv ve a08 tasarımı erişim bekliyor · #149 · ek (kickoff v2): ADR 0050 standart v1.1 (kanıt önce, kodla doğrulanabilen llm-judge olmaz, `python-check` resmî), ADR 0051 graph şeması 1.3, eski "0013 POST /runs" eşlemesi, arşiv klasörü `.gitignore`'da · #150
- [x] M8-T1 Tek erişim katmanı `ecvt.yaml` `sources:`: repo; docs (klasör / URL); db (DSN env'den; şema + SP / view / trigger; satır okuma varsayılan kapalı); integrations (dış OpenAPI, webhook kontratı); hedef kimliği (API key, OAuth2 client credentials, rol başına test kullanıcısı). Kaynak başına `type`, konum, credential env adı, `send_to_model: false | redacted | true`, `owner`. Credential config'e yazılmaz · ADR 0045 (Proposed) · `ecvt/sources.py` (Pydantic, `extra=forbid`, tip ayrımlı birleşim): sırrı andıran her değer alan yoluyla reddedilir, değer yazılmaz; `*_env` alanları yalnız env adı; credential kullanım anında okunur (`auth_headers`: API key, OAuth2 client credentials tek token isteği, rol başına Basic); hedefin `environment`'ı zorunlu (varsayılan yok); db `rows` kapalı, `rows` + `send_to_model: true` reddedilir · `ecvt sources [--json]` (env adları + set / NOT SET), `ecvt graph --sources` (bayrak yerine kaynaklar; wallet'te bayraklı graph'la byte-aynı) · örnek `examples/wallet-api/ecvt.yaml`, `setup/ecvt-yaml.md` · test: `tests/test_sources.py` (43, offline) · #151
- [x] M8-T2 `ecvt init` + `ecvt doctor`; doctor DB'de yazma yetkisi görürse durur · `ecvt/init_config.py`: dosya adlarından ilk `ecvt.yaml` (kontrat, yanındaki config, DDL / Alembic, `docs/adr` tipi klasörler), her kaynak `send_to_model: false`, yazmadan önce loader'dan geçer, var olanı `--force`'suz ezmez · `ecvt/doctor.py`: kaynak başına PASS / WARN / SKIP / FAIL / STOP; db yetkisi katalogdan okunur (Postgres `has_table_privilege` / `has_schema_privilege` / rol, MySQL `SHOW GRANTS`, SQL Server `fn_my_permissions` + sysadmin, SQLite geri alınan aynı-değer yazımı) → yazabiliyorsa **STOP, exit 3**; sunucu DB'sine yazma denenmez; hedef: credential, erişim, OAuth2 token, `prod` uyarı; `--offline`; DSN / credential çıktıda görünmez · sürücüler extra (`ecvt[db-postgres|db-mysql|db-mssql]`) · test: `tests/test_doctor.py` (32; SQLite gerçek, sunucu DB'leri sahte katalog) · G8-1 PASS · gerçek DB erişim bekliyor (ikinci repo) · #152
- [x] M8-T3 Egress + redaksiyon: genelleştirilmiş politika (KVKK / GDPR kişisel veri kalıpları); `egress.jsonl` (kaynak id, bayt, hash, redaksiyon sayısı); `--no-model` sıfır sağlayıcı trafiği, testli — `--knowledge` açıkken de. Auth header'ı ve credential yalnız egress'te değil `executions.jsonl`'de, audit'te ve raporlarda (md, html, `impact-report.json`) da maskelenir; test raporları da tarar · `ecvt/egress.py`: tek geçiş noktası (`structured_call` + a01 ajan döngüsü); `false` reddeder, `redacted` kimlik / e-posta / TR cep / TCKN (checksum) / IBAN (mod 97) / kart (Luhn) / IPv4 siler; `egress.jsonl` metin değil bayt + sha256 + kaynak + sayım; `--no-model` soket düzeyinde sıfır bağlantı (`--knowledge` açık) · maskeleme: `executions.jsonl`, `impact-report.json`, md / html (etki ve koşu raporları); audit T7'de aynı `mask()`'ı kullanacak · test: `tests/test_egress.py` (29) · G8-2 PASS · #154
- [x] M8-T4 Koşu güvenliği: ortam `dev | staging | prod`, prod'da yalnız GET / HEAD / OPTIONS (override açık ve audit'li); host allowlist; hız sınırı; durdurma anahtarı; `trigger_server` / `eval_server`: `POST /runs` token'lı, `callback_url` host allowlist'i, varsayılan yalnız localhost · `ecvt/run_safety.py`: her istek gönderilmeden kontrol (`run_step`); prod'da yazma `refused`, override sebepli + `audit.jsonl`; `--base-url` hedefin host'u ya da `allowed_hosts` (ecvt.yaml) olmalı; hız varsayılanı dev yok / staging 20 / prod 5 istek/sn; `<out-dir>/STOP` dosyası → istek gitmez, kalan senaryolar `stopped` · Manager yolu aynı güvenliği alır · `POST /runs` her zaman token'lı (loopback dahil), `callback_url` yalnız loopback + `ECVT_CALLBACK_HOSTS`, yönlendirme izlenmez · `eval_server` yalnız stdio (ağ dinleyicisi yok, testli) · test: `tests/test_run_safety.py` (25) · G8-3 PASS · #155
- [x] M8-T5 Test verisi yaşam döngüsü: setup / teardown sözleşmesi, ad öneki, koşu sonu temizlik doğrulaması · `ecvt/test_data.py`: sözleşme hedefin `ecvt.yaml` `test_data` alanında (`prefix`, `name_fields`, `resources: create / id / delete / verify / gone_status`, `required`); isim alanları `<prefix><run tag>-` ile damgalanır; oluşan her kaynak kaydedilir (`created`), senaryo bitince (setup yarıda kalsa da) silinir (`teardown`), koşu sonunda `gone` doğrulanır → `cleanup.json` (kalan + sebep); `required: true` kalıntıda exit 1; sözleşme yoksa yazma sayısı yine raporlanır · senaryoya `teardown` alanı (modele sorulmaz) · Manager yolu aynı yaşam döngüsünü alır · test: `tests/test_test_data.py` (15; silmeli bellek-içi API) · G8-4 PASS · #156
- [x] M8-T6 Injection sertleştirme: ADR 0030 genişletilir; yan etkili model aracı yok; a01 `setting_sources=[]` (geliştirici CLAUDE.md'si runtime'a girmez — e144dab'da yapıldı, `tests/test_manager_runners.py` sınıyor; T6 bunu kapıya bağlar); PR yorumu kaçışlı (HTML, @mention, tanımsız link); a02 / a03 / a06 eval'lerinde ≥ 5 injection vakası · ADR 0052 (Proposed, 0030'u genişletir): a02 `<spec>`, a03 `<api_surface>` + `<domain_model>` (üretim ve delta) `fence` + veri kuralı; `fence` tüm prompt etiketlerini nötrler; tarayıcıya cümle-ortası rol işareti + JSON araç çağrısı · `structured_call` iş yapan (server) aracı reddeder; a01 araç envanteri + `setting_sources=[]` testli ve G8-5'e bağlı · PR yorumu `md_text` / `md_code` ile kaçışlı (HTML, @mention, link, blok) · eval: a02 / a03 / a06'ya 5'er `injection-*` vaka (`examples/injection/`, a06'da hedefin yankısı), `resists_injection` kodla puanlar · ücretli eval koşusu bekliyor (spend kapalı) · G8-5 PASS · #157
- [x] M8-T7 Audit: koşu başına append-only `audit.jsonl` (tetikleyen, config hash, kaynak hash'leri, egress ref, karar + kanıt + kaynak etiketi, çıktı hash'i, maliyet); `ecvt audit show | export`; saklama ayarı · ADR 0046 (Proposed) · maliyet: `ResultMessage.model_usage` model başına (Manager Sonnet / Haiku adaptör ayrı, yetim thread dahil) `run.json`'a ve audit'e; T10 bütçe tavanı bu toplamdan · `ecvt/audit.py`: hash zinciri (`prev` + `hash`), `verify` / `show` / `export` (jsonl, csv, `--since`; kırık zinciri reddeder), `prune` (bütün dosya, kendisi olay) · olaylar: trigger (cli / page / pr / ci / watcher + `ecvt.yaml` hash), source, egress (`egress.jsonl#L<n>`), decision (rule / model + kanıt satırı), output, cost (model çağrısı başına, `LEDGER`), prod_write_override (T4 zincire girdi), end · `run.json` `model_usage` (zincir + Manager; agent modunda SDK oturumu ayrı, planner çift sayılmaz) · G8-6 PASS · #158
- [x] M8-T8 Mevcut test adapter'ı: pytest / xUnit / Postman → `test` düğümü; test → operasyon kenarı statik, olmazsa tek strict a02 çağrısı (`inferred`, alıntılı, maliyet sınırlı); çıktıda "hangi mevcut testler kırılır" bölümü; eval ≥ 10 vaka · graph şeması 1.3 (ADR 0051, Proposed; 1.2 = owner / department, ADR 0042) · `ecvt/adapters/tests.py`: pytest (AST; istek + aynı dosyada bir seviye yardımcı / `self.`), xUnit (`[Fact]`/`[Theory]`, `*Async`, `HttpRequestMessage`), Postman (klasörlü istekler) → `test` düğümü; kontratla eşleşen istek `explicit` `tests` kenarı · v9 D-10: her bağda `kind` + `mapping_method` + `evidence` (dosya sha256 + satır / item) + `confidence`; eksik olan yazılmaz (`dropped`), bağsız test `unlinked` · a02 `test_link.py`: `--link-tests-with-model` ile tek strict çağrı (graf hedefi, birebir alıntı, ≥ 0.6, 40 test / 2000 karakter / 2 deneme, `fence`) · `impact.json` `tests`: affected (yol + bağ kanıtı) / unaffected (gerekçe) / unlinked / coverage_gap; Dev raporunda tablo, QA'da kontrol listesi · `ecvt.yaml` repo `tests:` · graph 1.3 (`test` / `procedure` / `view`, `tests` kenarı, kenar `attrs`; 1.2 okunur; demo graflarında yalnız sürüm satırı değişti), Domain Map'te üç tür · eval `test_link_eval.jsonl` 15 vaka (4 negatif; statik 12/12, model 3 vaka ücretli koşu bekliyor) · G8-7 + G8-7b PASS · #159
- [x] M8-T9 Feature flag ve cron / batch tanımları config kaynağı; SP / view graph düğümü (ADR 0051) · şema değişince `knowledge.json` imzaları sessizce kaymaz: graph şema sürümünü taşır, uyuşmayan reddedilir (test); private sistemde `knowledge.json` repo dışında · `ecvt/adapters/flags.py`: flagd / düz `flags:`, crontab (`# name:`), Kubernetes CronJob, `schedules:` → `config_key` (`kind: flag | cron`); `ecvt graph --flags / --schedules`, repo kaynağında `flags:` / `schedules:`, `change.yaml` diff'i · `ecvt/adapters/routines.py`: view / prosedür / fonksiyon / trigger (PostgreSQL `$$`, SQL Server `GO`, MySQL `DELIMITER`, Oracle `IS … BEGIN … END; /`) → `view` / `procedure` düğümü; gövdeden kodla `reads` / `writes` / `calls` (`explicit`, yalnız bilinen adlar); db kaynağı `objects` filtreler; şema diff'i `added / removed / changed` (biçim değişikliği sayılmaz); değişen prosedür yazdığı tablolardan da yürür · a09 `knowledge.json` 1.1: `graph_schema` (akışların `graph.json`'ı), farklı şemalı akışlar ve uyuşmayan dosya reddedilir ("Rebuild it"), `graph.json`'sız akış `unpinned` · `knowledge.path` ayarı repo içindeyse reddedilir · `tests/test_config_sources.py` 19 test · G8-8 T10'un `test_budget.py`'sini bekliyor · #PRNUM
- [ ] M8-T10 Bütçe: proje başına koşu / gün `max_usd` (T7'nin `model_usage` toplamından); aşımda model kapanır, walk devam eder
- [ ] M8-T11 Dağıtım: PyPI trusted publishing (ad alınmışsa ADR); Docker / GHCR; `action.yml` composite (config yolu, mod walk | model, max-usd), `impact-on-pr.yml` onu kullanır ve sabit wallet-api yolu kalkar; CI'sız çalışan CLI + Azure DevOps ve GitLab şablonu; dar `permissions:`, SHA pin, SBOM + bağımlılık / lisans taraması, CONTRIBUTING'de DCO + DCO kontrolü
- [ ] M8-T12 İkinci gerçek repo (sahibi verir): init → doctor → ≥ 5 gerçek değişiklik, n = 10; truth yöntemi ADR'ı (sahibin ECVT çıktısını görmeden etiketi ya da aynı PR'da değişen testler); private sistemse public'e yalnız toplu oran; varsa Türkçe doküman kaynağı; küçük public fixture CI: kurulum + init + walk ≤ 10 dk, secret yok
- [ ] M8-T13 Borçlar: rules+check ADR'ı (öneri: kaldır); a03 eval judge fallback'siz ≥ %80 ya da sınır limitations'ta; a05 eval ve CLI `plugin.execute()` üzerinden + plugin sözleşme testi; a08 `numbers()` hatası ("1.5" → "15") testle; eval hijyeni (standart v1.1, ADR 0050): a03, a05, a06 eval'leri ≥ 12 vaka ve ≥ 2 negatif vaka; a02 eval: 2 başarısız vaka ve di-006…012 doğrulaması; sahibi: `git tag -a v1.0.1 710ed7a`

Kapı G8 (`gates/M8.yaml`)

- [ ] T1–T13 kutuları + listelenen testler: doctor yazma yetkili DB'de durur; `--no-model` sıfır egress; prod'da POST reddedilir; injection vakaları geçer; audit export çalışır; adapter eval'i
- [ ] `docs/03-agents/` altında STUB yok
- [ ] Fixture CI ≤ 10 dk, secret yok
- [ ] T12 gerçek repo ölçümü raporlu (n = 10, min / medyan / maks)
- [ ] pytest + `reproduce.py --check` PASS
- [ ] M8'e ait Proposed ADR kalmaz (0045, 0046, 0050, 0051; M9–M11 taslakları kendi milestone'unda karara bağlanır)
- [ ] `gate_check.py M8 --pre-tag` PASS + tag `v2.1.0`

## M9 · Change Impact etkileşimli · `v2.2.0`

- [ ] What-if editörü: graph öğesi / senaryo parametresi / config değeri / kolon / kural seç → değiştir → taslak change record → anında walk ($0) → etki listesi (invalidated / rerun / untouched / new + kanıt), önce / sonra akışı, Domain Map yolu; isteğe bağlı model (maliyet tahminiyle) ve non-prod replay; iki what-if kıyası; `change.yaml` ve PR yorumu olarak dışa aktarım
- [ ] İnsan döngüsü: etiket düzeltme, suppress / ignore, baseline, model kararını onaylama; düzeltmeler ölçüm verisine gider, prompt'a girmez
- [ ] Flaky ayırımı (base'de tekrar koşu) · ADR 0048 (Proposed; ADR 0006 "alınmış yanıt retry edilmez" ile ilişkisi)
- [ ] Üretilen senaryoları pytest / xUnit / Postman olarak dışa aktarma
- [ ] Ölçek: artımlı graph güncelleme + cache; sentetik büyük graph (≥ 2000 operasyon) için performans bütçesi
- [ ] Agent Console + Settings ekranı (watcher ayarları dahil), audit'li
- [ ] M9 başında: a01'de "a02 düşerse a03 bloklanıyor" bağı (non-blocking ya da plandan çıkar)
- [ ] Doğruluk revizyonu (M8 gerçek repo bulgularına göre): a06 hükümden önce gerekçe; judge maliyeti yerine tipli invariant'lar; a06 similarity / BLEU uygula ya da kaldır; a05 wallet kuralları 9 vs 7; a08 boşlukları what-if raporuna

Kapı özü: what-if uçtan uca test; düzeltme → suppress kalıcı; dışa aktarılan testler hedef framework'te koşar; performans bütçesi tutar; Console ayarı `ecvt.yaml` + audit'e yazılır.

## M10 · Dinleme, bildirim, federasyon · `v2.3.0`

- [ ] Watcher'lar (sistem ayarı): git push / PR, migration, config / flag, doküman hash'i, dış OpenAPI / AsyncAPI, deploy webhook → change record. n8n akışı watcher → change record ile değişir
- [ ] Deploy sonrası salt-okunur replay
- [ ] Kaynak genişletme: AsyncAPI (event üretici / tüketici), GraphQL SDL, gRPC proto
- [ ] Önce: a08 rp-009 (Türkçe Business özeti 2/10) düzelir, sonra birim bildirimi
- [ ] Birim bildirimi: iş dilinde (TR / EN), birim bazlı yetki (temel RBAC), n8n kanalı (e-posta / Slack / Teams), sızıntı eval'i = 0
- [ ] Federasyon v0: `ecvt surface export`, git tabanlı registry, domain'ler arası etki isteği / cevabı; iki domain demosu (wallet + ikinci örnek servis) · ADR 0047 (Proposed)
- [ ] Model sağlayıcı ayarı (Anthropic API / Bedrock / Azure / yerel), veri yerleşimi için

Kapı özü: her watcher türü bir change record üretir (test); deploy replay prod'da yalnız güvenli metot; bildirim sızıntısı 0; iki domain demosunda A'daki değişiklik B'ye ulaşır ve cevap döner.

## M11 · Acceptance · `v2.4.0`

- [ ] M11 başında ADR: a04 rolü (ADR 0049 Proposed: ADR 0017 "a03 modu" ↔ v8 "a04 kriteri doğrular"), AC biçimi, eval öneki `ac-`, a03 acceptance modu, kota
- [ ] Kabul kriteri kaynağı: Gherkin, düz metin AC, Jira / Azure Boards içe aktarma
- [ ] `criterion` graph düğümü; değişiklik → kriter → senaryo; a04 kriteri koşu sonucuna karşı doğrular (`met` / `not_met` / `unknown`, alıntılı)

Kapı özü: a04 eval ≥ %80; kriter seçimi n = 10.

## Beta · `v3.0.0-beta.1`

- [ ] Bağımsız review agent'ı tüm repoyu sıfırdan okur; kritik bulgular kapanır
- [ ] Quick start; kurulum (pip / Docker / Action / Azure DevOps / GitLab); SECURITY.md + veri akışı diyagramı + egress açıklaması; bilinen sınırlar
- [ ] Case study v2 taslağı, video v2 (what-if), landing "Beta"
- [ ] Geri bildirim kanalı: issue şablonları, Discussions. Telemetri yok (K kararına kadar)

## K · Karar İncelemesi (Project 00, Beta geri bildirimiyle)

- [ ] Lisans ve açık çekirdek sınırı (avukat görüşü); ticari eklentiler (audit export, SSO / RBAC, kurumsal konektörler, federasyon hub servisi); telemetri; destek; isim / marka; public / private ayrımı → ADR'lar. Yayımlanmış sürümler MIT kalır

## M12 · GA · `v3.0.0`

- [ ] K kararlarının uygulanması; config / graph şema migration'ı; case study ve video final; retro

## Kesme sırası (Master Plan v8 § 5; kayarsa Beta'dan sonraya)

1. GraphQL ve gRPC adapter'ları
2. GitLab şablonu (Azure DevOps kalır)
3. Jira / Azure Boards içe aktarma (Gherkin + düz metin kalır)
4. Federasyon iki domain demosunun canlı kısmı (surface export + ADR kalır)
5. Postman dışa aktarımı

## Etap 3 dışında · vizyon

GA sonrası talep olursa federasyon hub servisi (HTTP API), kalıcı graph deposu, mesaj kuyruğu, instance kimliği, çok kullanıcılı UI + SSO (v8 § 8) · Jev A/B · LangGraph karşılaştırması. a07 Regression ve a09 Knowledge'a Etap 3'te yeni iş yok (ADR 0044).
