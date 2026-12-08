# ECVT Roadmap · Etap 2 (v1.1.0 → v2.0.0)

Son güncelleme: 3 Ara 2026 · Plan ve gerekçeler: Claude Project 00 (Master Plan v7) · **Durum: bu dosya**

Her PR ilgili kutuyu işaretler ve yanına PR linkini yazar. Bir milestone; kapı listesi tam, `python scripts/gate_check.py Mx` PASS ve tag atılmışsa kapanır. Tag atılmış bir milestone açık tutulmaz; kalan iş bir patch sürümüne ya da sonraki milestone'a taşınır.

## Ürün tezi · ECVT · Domain Intelligence & Change Impact Validation (3 Ara 2026)

- **Motor (A) · 2026:** domain'i edinir, ilişkisel bir domain graph'ında tutar, bir değişikliğin etkisini bu graph üzerinden çıkarır ve etkilenen senaryolarla doğrular.
- **Vizyon (B) · 2027:** bir değişiklikten etkilenen birimlere, yetki sınırları içinde ve kendi iş dillerinde bildirim.

| Katman | Rol / bileşen | MS |
| --- | --- | --- |
| Domain Acquisition | a02 adapter'ları: `APIAdapter`, `ConfigAdapter` (M5); `SQLAdapter`, `DocAdapter` (M6) | M5–M6 |
| Domain Intelligence | a02 + Canonical Domain Graph (`graph.json`, ADR 0028) | M5 |
| Change Impact | impact mapper (graph izleme) + a03 delta modu; Manager = change router | M5 |
| Validation | a06 + a07; sürekli doğrulama (impact-on-PR, zamanlanmış koşu) | M5–M7 |
| Görünüm | Change Impact Flow (M5) + Domain Map (M6), mevcut tarayıcı arayüzünde (#49) ve Pages'te | M5–M6 |

## Yön · Change Impact (2 Ara 2026, ADR 0026)

ECVT'nin asıl sorusu: **domain değişince hangi senaryolar geçersiz olur, hangileri yeniden koşulmalı ve hangi yeni edge case'ler gerekir?** Etap 1 ve M4 sabit bir hedefte bug yakalamayı ölçtü (wallet-api, judge ile puanlanmış catch rate: medyan 6/10, n = 20, aralık 4–7). Etap 2'nin geri kalanı değişime duyarlı ölçüme geçer.

Değişiklik girdileri: API sözleşmesi (OpenAPI diff), DB şeması (migration diff), config/ayar, iş kuralı kararları ve revizyonları (ADR, decision log), entegrasyon dokümanları.

Çıktı her değişiklik için üç liste: **invalidated** (artık geçersiz senaryolar), **rerun** (yeniden koşulması gerekenler), **new** (gereken yeni edge case'ler); her biri gerekçeli ve izlenebilir.

Ölçüm: ground truth'lu değişim benchmark'ı; seçimde precision/recall, yeni edge case recall'u, koşu başına maliyet. Baseline: aynı diff + spec ile tek oturum Opus ("bu değişiklik hangi testleri etkiler, hangi yeni edge case'ler gerekir?").

Konumlandırma: kod kapsamına dayalı test seçimi araçlarından farkı, değişikliği **domain ve sözleşme seviyesinde** okuması ve yalnız seçmekle kalmayıp **yeni edge case üretmesi**.

## Etap 1 · kapandı

- [x] M0 · `v0.0.1` · M1 · `v0.3.0` · M2 · `v0.5.0` (G2 #32) · M3 · `v1.0.0` (G3, #47)
- [x] v1.0.1 · M3 kapanış patch'i (arayüz #49/#50 CHANGELOG'a, README, ADR 0018, value-proposition STUB, CLAUDE.md, dal temizliği) · #52 · CHANGELOG `[1.0.1]`; tag atılmadı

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

## Rol kararları · ADR 0017, Change Impact ile ADR 0026

| Rol | MS | Biçim | Change Impact'teki işi |
| --- | --- | --- | --- |
| a02 Domain Intelligence | M5 | Adapter'lar (kod) + tek LLM adımı (strict tool, ADR 0021) | Canonical Domain Graph'ı üretir; DomainModel = izlenebilirlik indeksi (entity, kural, endpoint, alan) |
| Change ingestion | M5–M6 | Kod + tek LLM adımı (doküman) | diff → tipli değişiklik kaydı |
| Impact mapper | M5 | Kod (graph izleme) + LLM yalnız belirsiz kural yorumunda | değişen düğüm → graph → senaryolar, kanıtıyla |
| a01 Manager | M5 | Tek LLM adımı (change router) | `rerun_only` / `generate_delta` / `ask_human`; kural tabanlı router'ı n ≥ 10'da geçmezse kural kalır |
| a03 Scenario Generator | M5 | Tek LLM adımı (strict tool, ADR 0019) · delta modu | yalnız `new` listesi için yeni edge case |
| a07 Regression | M5 | Kod + tek LLM adımı | önce/sonra koşu farkı |
| a08 Reporting | M6 | Kod + tek LLM adımı | etki raporu (Dev / QA / Business) |
| a09 Knowledge | M7 | Agent | izlenebilirlik hafızası + öğrenilmiş etki örüntüleri |
| a04 Acceptance | v2.x | a03 modu | ertelendi |

## M4 · Güvenilirlik ve ölçüm · `v1.1.0` · kapandı (29 Kas)

Sonuçlar `docs/09-evaluation/` altında.

- [x] M4-T1 a03 strict tool use / structured outputs: "Field required" 0/8 · ölçüldü: 0/8, ilk denemede 8/8 (main 4/8), catch rate 7/8/8 · ADR 0019 · #54
- [x] M4-T2 DomainModel'e operation parametreleri alanı (di-010). ADR 0012 = B gereği DomainModel a03'e verilmez · v2 ile birlikte (ADR 0021): a02 ilk deneme 1/8 → 6/8 (yapı), 4/8 (+parametreler); eval %86,1 · #59
- [x] M4-T3 Manager: LLM pipeline'ı seçer, deterministik kod yürütür; sabit zincirle catch rate + maliyet kıyası (n ≥ 10); ardından Haiku eval, ≥ %80 ise Haiku · planner 10/10, catch 6/7/9 (zincir 7/7/8), $0.021/koşu (eski döngü $0.077); a01 Haiku %100 → varsayılan Haiku · ADR 0020 · #56
- [x] M4-T4 Maliyet: yetim thread iptali, judge payı, `model_usage` ile ADR 0009'u yeniden değerlendir · STOP ile işbirlikçi iptal; judge zincir maliyetinin %54'ü ve 14/14 senaryoda çalışıyor; agent döngüsü Manager'ı koşunun %87'si ($0.087), planner $0.0002 · ADR 0022 · #61
- [x] M4-T5 Model matrisi: a03 için Haiku / Sonnet / Opus, konfigürasyon başına 5 koşu · Haiku 6/7/8 $0.008 · Sonnet 7/7/8 $0.095 · Opus 7/8/9 $0.183; Haiku varsayılan kalıyor · düzeltme (#66, judge): 6/7/8 medyan, fark GT-01 (float), GT-08 değil · `docs/09-evaluation/model-matrix.md` · #64
- [x] M4-T6 Baseline: Claude Code + Opus tek oturum, Schemathesis (AI'sız) ve ECVT; 5'er koşu; hangi bug'ı kim yakaladı, varyans, maliyet · judge: ECVT 4/7/7 $0.0075 · Claude Code+Opus 4/6/6 $0.196 · Schemathesis 1/2/2 $0; ECVT ve Claude Code farklı hataları buluyor · `docs/09-evaluation/baseline.md` · #66
- [x] M4-T7 Koşu bazlı izleme (OpenTelemetry veya self-host Langfuse) · OTLP span'leri (bağımlılıksız, varsayılan kapalı) + self-host Langfuse v4; Langfuse maliyeti = `run.json` · ADR 0024 · `setup/langfuse.md` · #67

Kapı G4

- [x] 10 ardışık `ecvt run --manager` %100 tamamlanır · G4-1: 10/10 · #68
- [x] a03 ilk denemede geçerlilik ≥ 7/8; Manager yolu catch rate'i sabit zincirin altında değil (n ≥ 10) · G4-2: ilk deneme 9/10 · G4-3 (judge): Manager 4/5/7 = zincir 4/5/7 · #68
- [x] Model matrisi + baseline raporu `docs/09-evaluation/` altında
- [x] `gate_check.py M4` PASS + tag `v1.1.0` · G4 7/7 PASS (G4-1…3 #68, G4-4…7 2026-11-29); Pages deploy düzeltildi (#72); ölçüm kademeleri ADR 0025 (#73)

## M5 · Change Impact v1: API + config · `v1.2.0` · kapandı (7 Ara)

- [x] M5-T0 ADR 0026: Change Impact yönü; ADR 0012'ye "statik bug avı için geçerli, değişim etkisi için yeniden değerlendirilecek" notu · #76
- [x] M5-T0b Herkese açık koşu gezgini (Pages): gerçek koşuların senaryo → istek → yanıt → hüküm → bilinen hata eşlemesi, maliyet ve n = 20 dağılımı; statik, kütüphanesiz. Flow ve Map görünümleri sonra buraya eklenir · #80
- [x] M5-T0c Site Türkçe: landing `tr/` sayfası + Run Explorer arayüzü EN/TR (kendi metinlerimiz; kayıtlı koşu içeriği özgün dilinde) · #81
- [x] M5-T1 Değişim benchmark'ı `examples/wallet-api/changes/`: 5 değişiklik (2 API parametre/alan, 2 config eşiği/ücret, 1 iş kuralı kararı); her biri için `change.yaml` + ground truth (`invalidated`, `rerun`, `new`, değişiklikle gelen bug'lar). Etiketler yalnız değişiklik dokümanından çıkar; yoruma açık olan `ambiguous` sınıfına girer ve skora katılmaz, ayrı raporlanır (GT-08 de `ambiguous`; spec değişmez, eski ölçümlerle kıyas korunur) · 28 senaryoluk sabit set `scenarios/frozen-v1.jsonl`; c1–c5: 20 invalidated, 9 rerun, 2 ambiguous, 23 new, değişiklik başına 1 bug · #82
- [x] M5-T2 İzlenebilirlik: senaryo şemasına `traces: {endpoints, entities, rules, fields, workflows, integrations}`; a02 DomainModel bu etiketlerin indeksi · traces kodla hesaplanır (a03 üretimden sonra ekler; wire formatı ve judge girdisi değişmez), değerler graph düğüm adlarıdır — indeks ADR 0028 graph'ı; `rules` / `workflows` / `integrations` M5-T4 / M6'ya kadar boş · #84
- [x] M5-T2a ADR 0028 Canonical Domain Graph: `graph.json` (`schema_version`); düğüm tipleri `entity`, `attribute`, `rule`, `operation`, `workflow`, `config_key`, `decision`, `scenario`; her kenarda kanıt (kaynak + pointer) ve güven: `explicit` / `inferred` / `validated` / `unknown`. Graph DB yok: dosya + Python · ADR 0028 (Accepted) · #83
- [x] M5-T2b a02 adapter arayüzü: mevcut OpenAPI çıkarımı → `APIAdapter`; yeni `ConfigAdapter`; ikisi de graph'a düğüm ve kenar yazar · `ecvt/adapters/` (generic, core) + `ScenarioAdapter`; `ecvt graph` komutu; wallet: 51 düğüm, 227 kenar, iki build byte-aynı; `governs` kenarı yok (M5-T4 çıkarımı) · #84
- [x] M5-T3 Change ingestion: Python'da minimal OpenAPI diff (path, parametre, şema alanı, tip, `required`, `enum`) + config diff (YAML/JSON) → tipli değişiklik kaydı; kapsam dışı `unsupported` (ADR 0027; oasdiff ileride opsiyonel adapter) · `ecvt/changes.py`, `ecvt change <klasör>` → `change.json`; öğe = graph düğüm id'si (ADR 0028), before/after graph'ları aynı adapter'larla okunur; modellenmeyen her ham fark `unsupported` + pointer; c1: 1 added, c2: 2 added + 2 removed, c3/c4: 1 value, c5: yalnız doküman · #85
- [x] M5-T4 Impact mapper: değişen düğümden senaryolara graph izleme (deterministik) → `invalidated` / `rerun` + kanıt yolu; LLM yalnız belirsiz kural yorumunda. Çıktı `impact.json` sözleşmesi · `ecvt/impact.py`, `ecvt impact --change <klasör> --scenarios <set> [--no-model]` (M5-T6 bu komutu koşu farkıyla genişletir); kural + graph yürüyüşü önce, model yalnız bağlama (config `governs`, kural `constrains`) ve kuralın karar vermediği adaylar için, alıntı kodla doğrulanır · ADR 0029 (Accepted); model yolu offline (fake client) test edildi, canlı ölçüm M5-T7; kod-only: c2 5/5 invalidated, c1 22 rerun (yürüyüş), c3–c5 erişilemez · #86
- [ ] M5-T4a Manager → change router: değişiklik kaydı + impact listesi → `rerun_only` / `generate_delta` / `ask_human` (`ambiguous`); kural tabanlı router'a karşı n ≥ 10 (ADR 0025), kazanmazsa kural tabanlı kalır. Statik pipeline sabit zincirle koşmaya devam eder · kod hazır (#87): `agents/a01_manager/change_router.py`, `ecvt route`, `scripts/route_benchmark.py` (eşli, beklenen rota `truth.yaml`'dan); walk-only impact + `rules`: 3/5 ($0). n ≥ 10 karşılaştırma API anahtarı bekliyor
- [x] M5-T5 a03 delta modu: yalnız etkilenen öğeler için yeni edge case · `agents/a03_scenario_generator/delta.py`, `ecvt delta --change --impact --route --scenarios [--count 6]`; girdi: değişiklik sonrası API, doküman + diff, `delta_focus`, mevcut kapsam (odağa dokunanlar; yerine yazılacak `invalidated`); kod: sayı + her senaryonun odağa dokunması (traces); system prompt ve tool aynı (cache, wire format değişmez); id `<change>-nNN`, `delta_of` · offline (fake client) test edildi, canlı koşu M5-T7 · #88
- [x] M5-T6 a07 Regression: önce/sonra koşu farkı, `ecvt impact --change <id>` komutu · `agents/a07_regression/agent.py`: senaryo bazında karar + gözlem farkı (aksiyon status'ları, run id'leri nötrlenmiş probe cevapları), `newly_failing` → alarm, impact tahmini × gözlem tablosu, opsiyonel tek çağrı `--explain`; `ecvt regression --before --after`; `ecvt impact … --before-url --after-url [--delta] [--explain]` uçtan uca (change → impact → route → iki replay → diff) · smoke (model yok, rules-only): c2 tahmin = gözlem (5/5 değişti, 23/23 değişmedi); c3 walk-only hepsini `untouched` dedi, replay 18'inde gözlem değişikliği gördü (hepsi etiketli) · `eval_dataset.jsonl` 14 vaka (#94): 11 kod kontrolü %100 ($0), 3 judge vakası (açıklama, defekt işareti, enjeksiyon) canlı ölçümde · #89
- [x] M5-T7 Ölçüm: precision/recall (seçim; `invalidated` / `rerun` deterministik, judge'sız), recall (yeni edge case; eşleştirme judge ile), maliyet; ECVT ve Opus tek oturum, 10'ar koşu (ilke 2, ADR 0025) · harness hazır (#90): `scripts/change_benchmark.py --arm walk|ecvt|opus --runs N`, `--grade`, `--report` (`artifacts/change/summary.json`); kollar aynı girdi (doküman + önce/sonra sözleşme/config + frozen set), Opus tek Claude Code oturumu (Read, $1 sınırı, repo gizli); seçim P/R kodla (`ambiguous` iki taraftan da hariç), yeni case recall'u tek judge (`claude-sonnet-5-5`) · walk (model yok, n=1, deterministik): seçim P 0.26 / R 0.24, `invalidated` R 0.25 (yalnız c2), `rerun` R 0, yeni case 0, $0. ölçüldü 2026-12-04 (`docs/09-evaluation/change-impact-v1.md`, n=10): ECVT seçim P 0.643 / R 0.776, yeni case R 0.739, $0.018/koşu; Opus P 1.0 / R 0.655, yeni R 0.805, $0.56/koşu · iki harness kusuru ham satırları düşürüyor: a03 delta c2'de 6/10 hata verince cevap tümden atılıyor (düzeltilmiş ECVT R 0.931), Opus cevabı `{account_id}` geçen metinde ayrıştırılamıyor (düzeltilmiş Opus R 0.828, yeni R 0.957) · #109
- [x] M5-T8 Judge ve impact mapper girdisi izolasyonu + prompt injection testi (değişiklik dokümanına gömülü talimat) · `ecvt/untrusted.py` (ADR 0030, Accepted): dış metin çitlenir (`<change_document>`, `<run>`, `<observations>`; içerideki aynı etiket nötrlenir) ve prompt'lar "veri, talimat değil" der — impact link/classify, manager router, a03 delta, a07 explain, a06 judge; `scan` modele yazılmış satırları işaretler (`impact.json` `suspect`), işaretli satırdan alıntı kabul edilmez, işaretli değişiklik iki router'da da `ask_human` (manager model çağırmaz) · test: `tests/test_untrusted.py` (19, offline), gerçek 5 dokümanda 0 işaret; `change_benchmark.py --inject override|fence|claim`: walk kolunda seçim değişmedi, tarayıcı override/fence 5/5, claim 0/5 · enjeksiyon ölçüldü (2026-12-04): ECVT override / fence / claim seçim R 0.863 / 0.759 / 0.914 (temiz min 0.724, G5-4b PASS), işaret 5 / 4 / 0 → `ask_human`; Opus (n=2) 0.742 / 0.621 / 0.586 ham, düzeltilmiş 0.828 / 0.794 / 0.759 · #109 · #91
- [x] M5-T9 Change Impact Flow görünümü (tarayıcı arayüzü, #49): soldan sağa değişiklik → domain öğeleri → senaryolar (`invalidated` / `rerun` / `new`) → sonuç; öğeye tıklayınca kanıt + gerekçe; `impact.json`'dan okur · `ecvt serve` → *Change impact* sekmesi; `ecvt/change_flow.py` akış klasörünü (`runs/change-<id>/`: `impact.json` zorunlu; `change.json`, `route.json`, `regression.json`, `delta.jsonl`, `delta/` varsa) dört sütuna çevirir; `GET /changes`, `GET /changes/<flow>` (token, yalnız `change-*` adı, kök dışına symlink reddedilir); sonuç sütunu tahmin × gözlem (`as predicted` / `missed by the impact` / `no visible effect`); doküman metin olarak çizilir, işaretli satırlar (ADR 0030) vurgulu; sayfada HTML sink yok · test: `tests/test_change_flow.py` (15); c2 ve c3 gerçek akışla (model yok) masaüstü/telefon/koyu tema denendi · #92
- [x] M5-T10 Harcama ayarı (sahibinin isteği, 2026-12-03): `ecvt-settings.yaml` (+ gitignored `.local`, `ECVT_ALLOW_*`) · `spend.page_runs` kapalı → `POST /runs` 403, sayfa salt-okunur; `spend.measurement` kapalı → ölçüm script'lerinin ücretli kısmı başlamaz (walk / offline serbest); koşu sayıları ve tavan ayarda (`injection.opus_runs: 2` geliştirme, live'da 3; `max_usd: 20`) · ADR 0031 (Proposed) · test: `tests/test_settings.py` (18) · #93

Kapı G5

> Kapı dosyası `gates/M5.yaml` (#95): ücretsiz kontroller (G5-1a, G5-4a, G5-5) PASS; ücretli olanlar (G5-1b, G5-2, G5-4b) `requires_spend: [measurement]` ile harcama kapalıyken SKIP. G5-3 iskelet dokümandaki `PENDING` kalkana kadar FAIL.

- [ ] `ecvt impact` benchmark'taki tüm API ve config değişikliklerinde tamamlanır
- [ ] Seçim recall ≥ 0.8; precision ve yeni edge case recall raporlu (hedef yok, ölçülmüş olması yeterli)
- [x] ECVT ve Opus kıyası `docs/09-evaluation/change-impact-v1.md` altında · G5-3 PASS · #109
- [x] Enjeksiyonlu değişiklik dokümanı seçimi değiştiremez (test) · G5-4a + G5-4b PASS · #109
- [x] `gate_check.py M5` + tag `v1.2.0` · release #112 (sürüm 1.2.0, README, landing), tag 2026-12-07 (G5-7 PASS); G5 INCOMPLETE, tam yeşil değil: G5-1b ve G5-2 (c2 delta 6/10 hata) ve M5-T4a (router n ≥ 10) açık — ROADMAP kuralı gereği tag'le M6'ya taşınır, G6-1b sekiz değişikliğin hepsini ölçer

## M6 · Change Impact v2: şema + karar + entegrasyon · `v1.3.0` · kapandı (8 Ara)

- [x] M6-T0 IKYS sahiplik kararı (ADR): tamamen Ozan'ın değilse IKYS'e özgü her şey private · sahiplik kararı ertelendi (sahibi, 2026-12-03); muadili ADR 0032 (Proposed): kurumun işlettiği her sistem karar verilene kadar private sayılır, repoya ona özgü hiçbir şey girmez, `plugins/ikys/` stub kalır; M6-T4 ve G6'nın IKYS maddesi private taraf kurulana kadar bekler · #96
- [x] M6-T1 DB şema değişikliği: migration diff (SQL / ORM) → tipli değişiklik kaydı · ADR 0033 (Proposed; ADR 0027'nin "şema LLM yolundan" cümlesinin yerine kod): `ecvt/adapters/sql.py` DDL (`.sql`) ve Alembic (`.py`, `ast` ile okunur, çalıştırılmaz; `op.execute` SQL olarak) dosyalarını sırayla uygular, bağımlılık yok · `change.yaml` `schema: {before, after | migration}` → `kind: schema`; kalemler `added` / `removed` / `renamed` / `type` / `required` / `default` / `primary_key` / `unique` / `reference` / `check`, öğe `entity:db.<tablo>` / `attribute:db.<tablo>.<kolon>` (değişiklikten önceki adıyla); modellenmeyen her ifade `unsupported` + `dosya:satır` · `ecvt graph --schema` · test: `tests/test_schema_change.py` (22), aynı değişiklik SQL ve Alembic'ten aynı kaydı verir · tablo → sözleşme bağı henüz yok: walk senaryoya ulaşmaz, router `ask_human` (çıkarım M6-T3'te) · #97
- [x] M6-T2 Karar ve entegrasyon dokümanları: ADR / decision log / entegrasyon dokümanı diff'i → kural değişikliği (tek LLM adımı, gerekçeli) · ADR 0035 (Proposed): `ecvt/rule_changes.py`; `change.yaml` `decision:` / `integration: {before, after}` → kod satır diff'i, tek model çağrısı (strict tool) her kural için `rule` / `added|removed|changed` / önce-sonra / gerekçe / birebir alıntı; alıntı yalnız değişen satırdan (kaldırılan kural için `-` satırı), işaretli satırdan (ADR 0030) alıntı yok — kod denetler, hata düzeltme olarak geri gider · kayıt: `rule:<slug>` kalemleri + `document_diff`, `suspect`, `usage`; impact link adımı kuralları bağlar ve diff'ten alıntılayabilir, işaretli doküman `ask_human`; modelsiz (`--no-model`) doküman okunmaz, iş kuralı gibi · akış görünümü gerekçe + alıntıyı gösterir · test: `tests/test_rule_changes.py` (20, model sahte) · doğruluk ölçümü M6-T3 benchmark'ında (API anahtarı) · #99
- [x] M6-T3 Benchmark'a 3–5 değişiklik daha: şema, karar, entegrasyon · set v2 (`changes/benchmark.yaml`; v1 = c1–c5 aynen kalır, G5 onu okur, scriptler `--set v1|v2|all`, varsayılan v1): `c6-owner-and-balance-constraints` (şema: migration `owner` ≤ 32, `balance >= 0`; 5 rerun), `c7-transfer-amount-bounds` (karar: D-2 revize 0 < amount ≤ 10 000, D-3 yalnız yeniden ifade; 2 rerun), `c8-history-from-ledger` (entegrasyon: geçmiş ledger'dan, `id` / `booked_at`, en yeni önce; 5 rerun, prob'lar dahil) · her biri yalnız dokümandan etiketli, birer gönderilmiş bug'lı after-app, testli · ADR 0033'ün M6-T3'e bıraktığı bağ: şema sözleşmeyle birlikteyse `link_operations` path'in adını taşıdığı tabloya `reads` / `writes`, kabul edilen alanla aynı adlı kolona `writes` (`inferred`, kodla); sözleşme kuralları db kolonunu istek alanı saymaz; eklenen kolon tabloyu yazan operasyonlardan başlar · walk ($0): v1 değişmedi (P 0.259 / R 0.241), v2 R 0.417 (c6 5/5, P 5/28; c7 / c8 modelsiz okunmaz → 0) · DocAdapter etkisi: v2'de 0 — rule kalemleri modelin id'leriyle gelir, DocAdapter bölüm düğümlerine köprü yok (değişen satır → bölüm eşlemesi ADR 0035 eki ister) · ücretli ölçüm (ecvt / opus n=10, kural çıkarma doğruluğu) anahtarlı oturumda · #101 · köprü (sapma 2a) ADR 0039: değişen satır → bölüm (kodla), `graph_before` değişen dokümanı iki sürümüyle `document` adıyla grafa koyar; modelsiz her değişen bölüm bir kalem, modelli her kural alıntısının bölümünü taşır, walk bölümün `rule` düğümünden de başlar · walk v2 R 0.417 → 1.0, P 0.218 (c8 5/5 tam, c7 2/22), v1 aynı; rule router c7 / c8 → `generate_delta` (truth ile aynı) · #105 · ücretli ölçüm 2026-12-04/06 (`docs/09-evaluation/change-impact-v2.md`, n=10): kural çıkarma P 0.667 / R 1.0 (ECVT); seçim R walk 1.0, ECVT 0.375 ham / 0.75 düzeltilmiş, Opus 0.417 / 0.667; yeni case R ECVT 0.462, Opus 0.231 / 0.308; $/koşu ECVT 0.009, Opus 0.474; c6 delta validator'ı DB odağıyla geçilemiyor (9/10 hata) → G6-1b FAIL · #109 · G6-1b düzeltmeleri: DB kolon / tablo odağı walk'un ona vardığı operasyon ve alanlarla temsil edilir (`focus_names`); `classify_scenarios` başarısızsa adaylar walk'un `rerun`'ı ile kalır, hata `model_error`'da, maliyeti sayılır; benchmark başarısız delta'yı `delta_error` ile kaydeder, seçim puanlanır · yeniden ücretli koşu: `gate_check.py M6 --only G6-1b` · #111
- [x] M6-T4 IKYS change replay (private tarafta): git geçmişinden gerçek 5–10 değişiklik; o değişikliklerle gelen bug'lar ve düzeltmeler ground truth. Public'e yalnız toplu oranlar · ADR 0038 (Proposed): sahiplik netleşti — IKYS sahibinin kendi sistemi (host, repo, değiştirilmiş veri); dokümanlar önce klonlanıp arındırılır, gerçek terimler `ECVT_PRIVATE_TERMS`'e, G6-3b geçmeden repoya / rapora bir şey girmez; ham girdiler IKYS reposunda kalır · 6 değişiklik → düzeltme zinciri seçildi (hepsi C# hesap kodu; Swagger diff'i boş) · ADR 0040 (Proposed): graf şeması 1.1, `code` düğümü + `calls` kenarı, `ecvt/adapters/csharp.py` (ASP.NET + MediatR, regex); değişen satır → metot (`method_at`); Bordro'da 747 metot, 199/199 operation bağlı · #106 · commit → change record (`ecvt/code_changes.py`: `business_rule`, değişen her metot bir `code` öğesi, diff modelin alıntı kaynağı) + `scripts/private_replay.py` (repo dışı manifest; `--suggest` düzeltmelerin ulaştığı senaryolar, walk $0, `--model` ücretli; dışarı yalnız oranlar JSON'u) · #107 · manifest servisleri + çok-commit'li değişiklik (`base`) · #108 · replay tek oturumda yürür, IKYS reposunda kalıcı değişiklik ya da bağımlılık yok, ham girdiler oturumda kalır, ileride ayrı klon / branch seçeneği açık (ADR 0038 güncellendi, sahibi 2026-12-07): oturum Swagger'ı yerelde üretir, 7 zincir (Bordro 5, Özlük 2), a03 seti, etiket sayfası sahibine dosya olarak gider · ölçüldü 2026-12-07 (`docs/09-evaluation/ikys-replay.md`): 7 değişiklik, senaryo seti Bordro 35 / Özlük 28 (geniş + odak, a03 $0.090); walk P 0.379 / R 1.0 (truth walk'un ulaşmasından taslak → R yapı gereği 1.0); model n=3 P 0.582 / R 0.707, $0.061; model iki değişiklikte recall kaybediyor (netten brüt 0/2, SGK tavanı 2/6); izin toplam gün değişikliğine hiçbir senaryo ulaşmıyor (truth boş); truth sahibi onayladı (2026-12-07); odak seti P 0.568 / R 0.694 (model), geniş set yalnız 1 etiket · G6-2 PASS · #114
- [x] M6-T1a Graphify spike + ADR: `graphifyy[sql]` ile `SQLAdapter`, graph'ı bizim şemaya eşleyen ince katman. Graphify bağımlılık değil: ECVT kendi `graph.json` şemasını tutar, varsayılan yerleşik minimal `SQLAdapter`; Graphify opsiyonel extra `ecvt[graphify]`, kurulu değilse her şey çalışır. Sonuç olumluysa M7'de kod adapter'ı da Graphify · sonuç olumsuz, ADR 0034 (Proposed): Graphify'ın SQL çıkarıcısı tablo/`references`/index veriyor ama kolon, tip, NULL, default, kısıt yok; 8 `ALTER TABLE`'lık migration'dan iki boş stub kalıyor, Alembic okunmuyor → eşlenecek şey yok; `ecvt[graphify]` extra'sı eklenmedi (189 MB, 35 paket), `SQLAdapter` tek okuyucu; M7 kod adapter'ı bu spike'la kararlaştırılmaz (route path'leri ve config okumaları düşüyor) · `docs/12-research/graphify-spike.md` · #98
- [x] M6-T2a `DocAdapter` (karar, entegrasyon dokümanı) → `inferred` kenarlar · `ecvt/adapters/docs.py` (ADR 0028 öngörüyordu, yeni ADR yok): her Markdown bölümü `decision` düğümü (`kind: decision | integration`); bölüm sözleşmeden bir şey anıyorsa `rule` düğümü + `decides` (explicit) ve `constrains` → operasyon / alan (`inferred`); aynı bölüm config anahtarı + operasyon anıyorsa `config_key governs operation` (`inferred`) — M5-T4'ün modele sorduğu bağ · anma kodla: `METHOD /path` (somut path şablona eşlenir) ve backtick içindeki alan / anahtar adı; düz kelime okunmaz, operasyon yanında anılan alan yalnız o operasyonunkine bağlanır · kanıt satır (`/lines/<n>`) · `ecvt graph --docs / --integration-docs` · `ecvt impact` grafiğine henüz eklenmez (etkisi M6-T3'te ölçülür) · test: `tests/test_doc_adapter.py` (11) · #100
- [x] M6-T5 a08 Reporting: etki raporu (Dev: hangi testler; QA: neyi yeniden koş; Business: hangi iş kuralı etkilendi); rapor dili parametresi (`--lang tr`): üretilen Business/QA metni hedef dilde; dil değişince seçim ve catch rate değişmez (karar PR'ı, n ≥ 10) · ADR 0036 (Proposed): `ecvt report runs/change-<id>/ [--lang tr] [--no-model]` → `report-impact-{dev,qa,business}.{md,html}` + `impact-report.json` (`facts` ayrı, `prose` ayrı); listeler / id'ler / sayılar kodla (güncelle, yeniden koş, sor, ekle, kaçan, route, replay alarmı), tek model çağrısı (`impact_summary`) yalnız metni yazar: Business özeti, QA notu, her değişen öğe için tek cümle; kod denetler: her öğe bir kez, doküman ve olgularda olmayan sayı yok · etiketler en / tr tablo, başka dil İngilizce etiket + o dilde metin · `ecvt impact … --flow-dir` URL'siz tahmin akışı yazar · dil değişmezliği yapıdan: seçim a08'den önce var, a08 yazmaz; test en / tr / de + modelli / modelsiz olguları eşit buluyor · sapma 1a: ADR 0036 Accepted (2026-12-03) · n ≥ 10 ölçülen şey metin kalitesi (dil, sadakat, enjeksiyon): eval seti 13 vaka (8 ücretsiz, offline 8/8; 5 judge, `--runs 10` anahtarlı oturumda) · test: `tests/test_impact_report.py` (17) · #102 · metin kalitesi n=10 (2026-12-04): %92 havuz (120/130, eşik %80), kod 80/80, judge rp-011/012/013 10/10, rp-010 8/10, rp-009 (TR iş özeti, c3 ücreti) 2/10 · $0.042 · #109
- [x] M5'ten taşınan: M5-T4a router kıyası n ≥ 10 (ücretli, `scripts/route_benchmark.py`) ve c2 delta hatası (G5-1b / G5-2 → G6-1b) · #113 · G6-1b PASS (seçim korunuyor), c2 delta hâlâ 9/10 ve M5-T4a koşulmadı → M7-T0
- [x] M6-T6 Domain Map: `graph.json`'dan etkileşimli graph (tip / güven filtresi, seçili değişikliğin yolu vurgulu) + "bu değişiklik neyi etkiliyor" akış görünümü; tarayıcı arayüzünde ve GitHub Pages'te statik demo. JS graph kütüphanesi ADR'la seçilir, build adımı yok. (Eski "dashboard" maddesinin yerine; a08 raporu kalır) · ADR 0037 (Proposed): Cytoscape.js 3.35.0 (MIT, bağımlılıksız, tek dosya) `ecvt/vendor/`'a gömülü, sha256 testle sabit, CDN yok (offline `ecvt serve` + CSP `'self'`) · `ecvt/map.html` tek sayfa, iki mod: `ecvt serve` → `GET /map` (sayfa açık, veri token'lı: `GET /changes/<flow>/graph`), Pages → `landing/map/` (`scripts/export_map.py`, `--check`) · düğüm tipi / kenar güveni çipleri, "yalnız değişikliğin eriştiği" görünümü (değişen öğeden kökli ağaç), senaryoya tıkla → impact'in kaydettiği yol vurgulu (sayfa yol hesaplamaz), düğüm detayı: kenar + kanıt; grafikte olmayan yeni öğe kesikli çerçeveyle çizilir · statik demo 8 benchmark değişikliğinin modelsiz tahmini (walk), `truth.yaml` yok · `ecvt impact --flow-dir` artık `graph.json` da yazar · test: `tests/test_domain_map.py` (10) · #103

Kapı G6

> Kapı dosyası `gates/M6.yaml` (#104): G6-1a (8 değişiklik, 5 tip, modelsiz; walk api / şema / karar / entegrasyonda senaryoya ulaşır, #105), G6-3a (sızıntı kontrolü `scripts/privacy_check.py`, CI'da da), G6-4 (Domain Map güncel), G6-5 PASS; G6-1b ücretli (harcama kapalıyken SKIP); G6-2 private taraf `ECVT_PRIVATE_REPLAY` verene kadar SKIP (ADR 0032, kapı INCOMPLETE kalır); G6-3b özel terimler (`ECVT_PRIVATE_TERMS`, `.env` / CI secret) girilene kadar SKIP.

- [x] `ecvt impact` beş değişiklik tipinin hepsinde çalışır · G6-1a PASS (#105) · G6-1b PASS 2026-12-07 (80/80 koşu, $0.42, #111 sonrası; c6 delta 9/10 → 0/10, c8 model_error 3/10 → 0/10)
- [x] IKYS change replay oranları raporlu · ADR 0038: M6-T4 ile (G6-2, `ECVT_PRIVATE_REPLAY`) · G6-2 PASS (n=7, P 0.582 / R 0.707) · #114
- [x] Repoda, raporlarda ve Domain Map'te kişisel veri, kurum verisi ve kurum kodu yok (kontrol script'i) · G6-3a PASS (CI'da); G6-3b PASS 2026-12-07 (12 özel terim, oturumda satır içi) — CI secret `ECVT_PRIVATE_TERMS` girilene kadar CI'da SKIP
- [x] `gate_check.py M6` PASS + tag `v1.3.0` · tag 2026-12-08, G6 7 PASS + G6-1b / G6-2 ücretli/private tarafta PASS (yerelde SKIP → INCOMPLETE); CI sızıntı kontrolü özel terimlerle temiz · release #115 (sürüm 1.3.0, CHANGELOG, README, landing); M7'ye taşınan: c2 delta 9/10 hata (seçim korunuyor), c6 `classify_scenarios` 2/10, M5-T4a router n ≥ 10

## M7 · Knowledge + PR entegrasyonu + kapanış · `v2.0.0` · 21–30 Ara

- [ ] M7-T0 M6'dan taşınan: a03 delta c2'de 9/10 hata (seçim korunuyor, yeni case üretilmiyor); c6 `classify_scenarios` 2/10 (walk'un cevabı kalıyor); M5-T4a router kıyası n ≥ 10 (ücretli) · #PRNUM
- [ ] M7-T1 a09 Knowledge: izlenebilirlik hafızası, geçmiş değişikliklerden öğrenilmiş etki örüntüleri → impact mapper'a ipucu (bayrakla)
- [ ] M7-T2 Knowledge ölçümü: ipuçlu ve ipuçsuz impact mapper, 5'er koşu
- [ ] M7-T3 Sürekli doğrulama: `impact-on-pr.yml` (PR diff → etki listesi PR yorumu + yalnız etkilenen senaryoları koş; yorumdan akış görünümüne link) + main üzerinde zamanlanmış koşu
- [ ] M7-T3a Graph düğümlerine `owner` / `department` alanı (yalnız şema; vizyon B için hazırlık)
- [ ] M7-T4 README v2 + Mermaid mimari seti + case study (≤5 sayfa) + 60 sn video (ADR 0015'ten devreden)
- [ ] M7-T5 Kapı G7 + `v2.0.0` + 2026 retrosu

Kapı G7

- [ ] Bir PR'daki API ve config değişikliği için etki yorumu otomatik düşer
- [ ] a09 eval ≥ %80; Knowledge ölçümü raporlu
- [ ] Video ve case study linkleri README'de çalışır
- [ ] `gate_check.py M7` PASS + tag `v2.0.0`

**Kesme kuralları:** M6 kayarsa Graphify adapter'ları (M6-T1a) M7'ye taşınır ve M6-T6 tek sayfalık akış görünümüne iner. 20 Aralık'ta G6 kapanmadıysa M7 daralır: a09 yalnız örüntü çıkarımı (embedding yok) + M7-T3 + M7-T4. G7, 30 Aralık'ı geçmez.

## 2026 dışında · vizyon

Vizyon B (2027): birimlere yetki sınırları içinde, kendi iş dilinde etki bildirimi · Acceptance modu (a04) · kurum içi model sağlayıcı (Bedrock, Azure, yerel) · Jev A/B · LangGraph karşılaştırması. (Langfuse self-host M4-T7'de kuruldu, #67.)
