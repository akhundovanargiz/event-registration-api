# Tədbirlərə Qeydiyyat API

Tədbirlərin yaradılması və tədbirlərə qeydiyyat üçün sadə REST API.

**Texnologiyalar:** Python 3.10+, FastAPI, SQLite (Python-un daxili `sqlite3` modulu, ORM istifadə olunmayıb).

## Layihənin strukturu

```
main.py           # Bütün API: verilənlər bazası, modellər, endpoint-lər
test_main.py      # Avtomatik testlər (o cümlədən eyni anda qeydiyyat testi)
requirements.txt  # Asılılıqlar
```

## İşə salınması

```bash
git clone https://github.com/<istifadeci-adi>/event-registration-api.git
cd event-registration-api

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install -r requirements.txt
uvicorn main:app --reload
```

Server `http://localhost:8000` ünvanında işləyir. Cədvəllər ilk işə salınmada avtomatik yaradılır (`events.db` faylı).
İnteraktiv sənədləşmə (Swagger): `http://localhost:8000/docs`

Testləri işə salmaq üçün:

```bash
pytest -v
```

## Verilənlər bazası

- `events` — `id`, `name`, `date`, `capacity` (`capacity > 0` yoxlaması ilə)
- `registrations` — `id`, `event_id`, `name`, `email`, `created_at`, **`UNIQUE(event_id, email)`**

E-poçt ünvanı kiçik hərflərə çevrilərək saxlanılır, yəni `Ali@Mail.com` və `ali@mail.com` eyni ünvan sayılır.

## Endpoint-lər və nümunə sorğular

### 1. `POST /events` — yeni tədbir yaratmaq

```bash
curl -X POST http://localhost:8000/events \
  -H "Content-Type: application/json" \
  -d '{"name": "Tech Talk", "date": "2026-12-20", "capacity": 2}'
```

Cavab `201 Created`:
```json
{"id": 1, "name": "Tech Talk", "date": "2026-12-20", "capacity": 2}
```

### 2. `POST /events/{id}/registrations` — tədbirə qeydiyyat

```bash
curl -X POST http://localhost:8000/events/1/registrations \
  -H "Content-Type: application/json" \
  -d '{"name": "Ali", "email": "ali@mail.com"}'
```

Cavab `201 Created`:
```json
{"id": 1, "event_id": 1, "name": "Ali", "email": "ali@mail.com"}
```

### 3. `GET /events/{id}` — tədbir haqqında məlumat

```bash
curl http://localhost:8000/events/1
```

Cavab `200 OK`:
```json
{"id": 1, "name": "Tech Talk", "date": "2026-12-20", "capacity": 2, "registered_count": 1, "available_spots": 1}
```

### Xəta cavabları

Bütün xətalar `{"detail": "..."}` formatında qaytarılır.

| Vəziyyət | Status | Nümunə cavab |
|---|---|---|
| Tədbir tapılmadı | `404` | `{"detail": "Event not found"}` |
| Tədbirdə boş yer yoxdur | `409` | `{"detail": "Event is full"}` |
| Bu e-poçt artıq qeydiyyatdadır | `409` | `{"detail": "This email is already registered for this event"}` |
| Yanlış məlumat (boş ad, yanlış tarix/e-poçt, `capacity <= 0`) | `422` | `{"detail": "Invalid value for 'capacity': Input should be greater than 0"}` |

## Əlavə suallara cavablar

### 1. İki nəfər son boş yerə eyni anda qeydiyyatdan keçməyə çalışarsa nə baş verər?

Ehtiyat tədbiri görülməsə, "race condition" yaranar: hər iki sorğu eyni anda "1 boş yer var" görər, hər ikisi qeydiyyat yazar və tədbirin tutumu aşılar. Mənim kodumda qeydiyyat `BEGIN IMMEDIATE` tranzaksiyası daxilində icra olunur. Bu, SQLite-da yazma kilidini dərhal götürür, ona görə də yoxlama ("yer varmı?") və yazma ("qeydiyyatı əlavə et") bir bütöv addım kimi işləyir. İkinci sorğu birincinin bitməsini gözləyir (10 saniyəyə qədər), sonra yenilənmiş sayı oxuyur və `409 Event is full` cavabını alır. Eyni e-poçtla eyni anda iki sorğu gəlsə, verilənlər bazasındakı `UNIQUE(event_id, email)` məhdudiyyəti ikincisini rədd edir. Bu davranış `test_last_seat_race` testi ilə yoxlanılır: 20 nəfər eyni anda 1 yerə yazılmağa çalışır və yalnız biri uğurlu olur.

### 2. 100 000 nəfər bir dəqiqə ərzində qeydiyyatdan keçməyə çalışarsa, ilk hansı problem yaranar və necə həll edərdim?

İlk problem verilənlər bazasında yazma kilidi uğrunda növbə olardı: SQLite eyni anda yalnız bir yazmaya icazə verir, bütün sorğular eyni kilidi gözləyir, gözləmə vaxtı aşılır və istifadəçilər `database is locked` xətası alır. Bundan əlavə, hər qeydiyyatda `COUNT(*)` ilə sayı hesablamaq cədvəl böyüdükcə yavaşlayır. Həll üçün əvvəlcə PostgreSQL-ə keçər, `events` cədvəlində `registered_count` sütunu saxlayardım və yeri bir atomik sorğu ilə götürərdim: `UPDATE events SET registered_count = registered_count + 1 WHERE id = ? AND registered_count < capacity`. Yük daha da artarsa, boş yerlərin sayını Redis-də saxlayıb atomik `DECR` əmri ilə ayırar, qeydiyyatları isə növbə (RabbitMQ/Kafka) vasitəsilə bazaya fon rejimində yazardım. Bunun yanında rate limiting və ya "virtual gözləmə otağı" ilə gələn axını tənzimləyər, API serverlərini isə horizontal olaraq miqyaslandırardım.
