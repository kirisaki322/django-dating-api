# API платформы знакомств

Учебный REST API на Django REST Framework и PostgreSQL. Пользователь создаёт профиль, загружает фотографии, ищет подходящие анкеты и ставит лайк или дизлайк. При взаимном лайке доступны приглашения на свидание и обмен контактами по согласию обеих сторон.

## Запуск

В корне проекта выполните:

```bash
docker compose up --build
```

Команда `docker-compose up --build` эквивалентна для установок с отдельной командой Compose. PostgreSQL хранит данные в именованном томе. Приложение дожидается готовности базы и применяет миграции при старте. Ключ подписи JWT генерируется при первом запуске и хранится в отдельном томе, если в окружении не задан `DJANGO_SECRET_KEY`.

- Swagger UI — [http://localhost:8000/api/docs/](http://localhost:8000/api/docs/)
- OpenAPI — [http://localhost:8000/api/schema/](http://localhost:8000/api/schema/)

Swagger UI загружает JavaScript и CSS с CDN. API и файл схемы доступны локально.

## Проверка через Swagger

1. Создайте два аккаунта через `POST /api/auth/register/`. Передайте `email`, `password`, `full_name`, `gender`, `age` (18–120) и `city`. Поля `interests` и `status` необязательны. Для `gender` доступны `female`, `male`, `other`. Для `status` доступны `looking`, `busy`, `unspecified`.
2. Войдите через `POST /api/auth/token/`, нажмите **Authorize** в Swagger и вставьте значение `access`. Через `POST /api/auth/token/refresh/` можно получить новый access-токен из refresh-токена.
3. Загрузите фото через `POST /api/me/photos/` с полем `image`. Первое фото становится заглавным. Запрос `PUT /api/me/photos/{id}/primary/` меняет заглавное фото.
4. Выполните `GET /api/profiles/discover/?city=Москва&min_age=20&max_age=35` или откройте анкету по её ID. Поставьте реакцию через `PUT /api/profiles/{id}/reaction/` с телом `{"kind":"like"}` либо `{"kind":"dislike"}`. Повторный запрос изменяет реакцию.
5. Смените токен и поставьте ответный лайк. Оба аккаунта увидят совпадение в `GET /api/me/matches/`.
6. Создайте приглашение через `POST /api/invitations/` с телом `{"recipient_id":2,"message":"Встретимся в субботу?"}`. Получатель отвечает запросом `PATCH /api/invitations/{id}/` с телом `{"status":"accepted"}` или `{"status":"declined"}`.
7. Чтобы проверить обмен контактами, в обоих аккаунтах выполните `PATCH /api/me/` с полями `contact` и `share_contact: true`. Теперь у партнёра доступен `GET /api/profiles/{id}/contact/`.

## Маршруты

| Метод | Путь | Назначение |
| --- | --- | --- |
| POST | `/api/auth/register/` | Регистрация по email |
| POST | `/api/auth/token/`, `/api/auth/token/refresh/` | Вход и обновление JWT |
| GET, PATCH | `/api/me/` | Собственная анкета, приватность и контакт |
| GET, POST | `/api/me/photos/` | Собственные фотографии и загрузка JPEG, PNG или WebP до 5 МБ |
| DELETE | `/api/me/photos/{id}/` | Удаление фото и выбор нового заглавного при необходимости |
| PUT | `/api/me/photos/{id}/primary/` | Выбор заглавного фото |
| GET | `/api/photos/{id}/content/` | Доступ к файлу фотографии с проверкой видимости профиля |
| GET | `/api/profiles/discover/` | Случайная анкета с фильтрами `gender`, `min_age`, `max_age`, `city`, `status` |
| GET | `/api/profiles/{id}/` | Просмотр анкеты с записью в историю |
| PUT | `/api/profiles/{id}/reaction/` | Создание или изменение реакции |
| GET | `/api/me/history/viewed/`, `liked/`, `disliked/`, `received/` | Истории просмотров и реакций |
| GET | `/api/me/matches/` | Взаимные лайки |
| GET, POST | `/api/invitations/` | Список и создание приглашений |
| GET, PATCH | `/api/invitations/{id}/` | Просмотр приглашения и ответ получателя |
| GET | `/api/profiles/{id}/contact/` | Контакт при взаимном лайке и обоюдном согласии |

В поиске исключаются собственный профиль, скрытые анкеты и анкеты с уже поставленной реакцией. История просмотров хранит время последнего просмотра каждой анкеты. Списки историй, совпадений и приглашений содержат по 10 записей на страницу. Количество лайков рассчитывается по текущим реакциям открытых активных профилей.

При `is_visible: false` профиль и фотографии доступны только владельцу. Email для входа виден только владельцу. Контакт задаётся отдельным полем и доступен партнёру, пока обе анкеты открыты, сохраняется взаимный лайк и включено согласие обеих сторон.

## Тесты

Проверка с PostgreSQL через Compose:

```bash
docker compose exec web python manage.py test
docker compose exec web python manage.py spectacular --validate
```

Быстрая локальная проверка использует временную SQLite:

```bash
python -m venv .venv
python -m pip install -r requirements.txt
python manage.py test --settings=config.test_settings
python manage.py makemigrations --check --dry-run --settings=config.test_settings
python manage.py spectacular --validate --settings=config.test_settings --file schema.yaml
```

Перед установкой активируйте созданное окружение. В PowerShell используйте `.\.venv\Scripts\Activate.ps1`, в Bash — `source .venv/bin/activate`.
