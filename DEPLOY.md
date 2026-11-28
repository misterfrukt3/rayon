# Запуск сайта «Район» на Linux

Для сайта и модели на Linux x86-64 нужны Git, curl, sha256sum, Docker Engine с Docker Compose v2 и не менее 6 ГБ свободного места. Для работы модели на CPU ориентир — 8 ГБ оперативной памяти.

## Запустите сайт

Клонируйте приватный репозиторий на сервер под аккаунтом GitHub с доступом.

```sh
git clone https://github.com/misterfrukt3/rayon.git
cd rayon
sh bootstrap_server.sh
```

Скрипт создаст `.env` из шаблона, скачает около 2,5 ГБ весов Qwen, проверит контрольную сумму и дождётся готовности контейнеров. Сайт будет доступен по адресу `http://127.0.0.1:8765/` на сервере. Для доступа извне настройте Nginx, как описано ниже.

Дальше идут отдельные команды для ручной настройки.

Скачайте модель один раз. Файл весит около 2,5 ГБ. Команда возобновляет прерванную загрузку и сохраняет итоговый файл после проверки контрольной суммы. [Веса модели](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/blob/a06e946bb6b655725eafa393f4a9745d460374c9/Qwen3-4B-Instruct-2507-Q4_K_M.gguf)

```sh
rayon_weights='Qwen3-4B-Instruct-2507-Q4_K_M.gguf'
curl --fail --location --retry 3 --continue-at - \
  'https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/a06e946bb6b655725eafa393f4a9745d460374c9/Qwen3-4B-Instruct-2507-Q4_K_M.gguf?download=true' \
  --output "models/${rayon_weights}.part" &&
printf '%s  %s\n' '3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597' "models/${rayon_weights}.part" | sha256sum --check &&
mv "models/${rayon_weights}.part" "models/${rayon_weights}" &&
chmod 644 "models/${rayon_weights}"
```

Запустите контейнеры. Сайт слушает `127.0.0.1:8765`. Сервер llama.cpp доступен внутри сети Compose. Оба контейнера автоматически перезапускаются после перезагрузки хоста, если их не остановили вручную. [Документация образа llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/docs/docker.md)

```sh
docker compose config --quiet
docker compose up -d --build --wait --wait-timeout 180
docker compose ps
```

## Проверьте запуск

Первые две команды проверяют HTTP сайта и готовность модели. Следующие две вызывают ИИ для карточки с сообщением о лифте и для диалогового фильтра учебного каталога.

```sh
curl --fail --silent --show-error http://127.0.0.1:8765/ -o /dev/null
docker compose exec -T model curl --fail --silent --show-error http://127.0.0.1:8080/health
curl --fail --silent --show-error http://127.0.0.1:8765/api/analysis \
  -H 'Content-Type: application/json' --data '{"listingId":"apt-01"}'
curl --fail --silent --show-error http://127.0.0.1:8765/api/catalog/filter \
  -H 'Content-Type: application/json' --data '{"demo":true,"message":"Однушка в Сокольниках до 80 тысяч"}'
```

Если IP сервера доступен только по SSH, откройте с компьютера туннель и зайдите на [http://127.0.0.1:8875](http://127.0.0.1:8875).

```sh
ssh -L 8875:127.0.0.1:8765 USER@SERVER
```

### Быстрый показ, пока скачиваются веса на сервере

Если Qwen уже запущен на компьютере для показа на порту 18081, сайт на сервере может временно вызывать его через SSH. На компьютере оставьте открытой сессию:

```sh
ssh -N -o ExitOnForwardFailure=yes \
  -R 127.0.0.1:18082:127.0.0.1:18081 \
  -L 8875:127.0.0.1:8765 USER@SERVER
```

Во второй SSH-сессии из папки с `server.py` запустите сайт. На сервере нужен Python 3.9 или новее.

```sh
curl -fsS http://127.0.0.1:18082/health
HOST=127.0.0.1 PORT=8765 MODEL_BASE_URL=http://127.0.0.1:18082/v1 python3 -B server.py
```

На компьютере для показа откройте [учебный каталог](http://127.0.0.1:8875/?demo=1). Держите включёнными Qwen и обе SSH-сессии на время демонстрации.

### Ubuntu x86-64 без Docker

Скачайте веса по команде выше. Для нативного запуска подойдёт Ubuntu 24.04 с Python 3.9 или новее. Если `ldd` показывает отсутствующие библиотеки, установите актуальные `libstdc++6` и `libgomp1` или используйте Compose. [Выпуск llama.cpp b12375](https://github.com/ggml-org/llama.cpp/releases/tag/b12375)

```sh
install -d -m 755 .runtime
curl -fL --retry 3 \
  'https://github.com/ggml-org/llama.cpp/releases/download/b12375/llama-b12375-bin-ubuntu-x64.tar.gz' \
  -o .runtime/llama-ubuntu-x64.tar.gz &&
printf '%s  %s\n' '89fdf5a4066170fa408a5ebe1510b50bd8a5bab750e49ae531bb1d4cdbae65e3' '.runtime/llama-ubuntu-x64.tar.gz' \
  | sha256sum --check &&
tar -xf .runtime/llama-ubuntu-x64.tar.gz -C .runtime
```

```sh
rayon_llama="$PWD/.runtime/llama-b12375"
LD_LIBRARY_PATH="$rayon_llama" ldd "$rayon_llama/llama-server"
nohup env LD_LIBRARY_PATH="$rayon_llama" "$rayon_llama/llama-server" \
  --model "$PWD/models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf" \
  --alias qwen3-4b-instruct-2507 --host 127.0.0.1 --port 18081 \
  -c 4096 --parallel 1 --jinja --reasoning off --no-ui \
  >.runtime/model.log 2>&1 </dev/null &
nohup env HOST=127.0.0.1 PORT=8765 MODEL_TIMEOUT=60 python3 -B server.py \
  >.runtime/site.log 2>&1 </dev/null &
```

Когда модель загрузится, проверьте `curl -fsS http://127.0.0.1:18081/health` и `curl -fsS http://127.0.0.1:8765/api/catalog`. При сбое посмотрите `.runtime/model.log` и `.runtime/site.log`. Для постоянного запуска после перезагрузки используйте Compose или службы systemd.

## Подключите домен и HTTPS

Укажите IP сервера в DNS домена. Для уже настроенного HTTPS-прокси используйте upstream `http://127.0.0.1:8765` и таймаут ответа 75 секунд. Пример ниже подходит для Nginx в Ubuntu. Порты 80 и 443 должны быть доступны для посетителей и выпуска сертификата. [Nginx reverse proxy](https://docs.nginx.com/nginx/admin-guide/web-server/reverse-proxy/) · [Certbot для Nginx](https://certbot.eff.org/instructions?ws=nginx&os=pip)

```sh
sudo apt-get update
sudo apt-get install -y nginx certbot python3-certbot-nginx
rayon_domain='rayon.example.com'
sed "s/RAYON_DOMAIN/${rayon_domain}/g" deploy.nginx.conf \
  | sudo tee /etc/nginx/sites-available/mash-rayon >/dev/null
sudo ln -sfn /etc/nginx/sites-available/mash-rayon /etc/nginx/sites-enabled/mash-rayon
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx --redirect -d "$rayon_domain"
curl --fail --silent --show-error "https://${rayon_domain}/" -o /dev/null
```

Если порт 8765 уже занят, задайте `SITE_PORT` в `.env` и используйте тот же порт в прокси и командах проверки.

### Размещение в папке существующего домена

Для адреса `https://example.com/rayon/` задайте `SITE_BASE_PATH=/rayon` в `.env`. Поместите [фрагмент Nginx](deploy.rayon.location.conf) в `/etc/nginx/snippets/mash-rayon.location.conf` и добавьте в существующий HTTPS-блок `server` для этого домена:

```nginx
include /etc/nginx/snippets/mash-rayon.location.conf;
```

Проверьте конфигурацию и перезагрузите Nginx, когда сайт и модель уже запущены.

```sh
sudo nginx -t && sudo systemctl reload nginx
curl -fsS https://example.com/rayon/api/catalog
```

## Дополнительные источники и обновления

Поиск по открытым изданиям включён по умолчанию. При наличии доступов добавьте серверные переменные Яндекса или ВКонтакте в `.env`. Сайт и модель запускаются с пустыми полями этих источников. Git игнорирует `.env` и веса модели. [Настройка поиска публикаций](site-integration/README.md#поиск-публичных-публикаций)

После обновления кода пересоберите сайт. Команда логов покажет запуск обоих контейнеров. Для выхода из просмотра нажмите Ctrl+C.

```sh
git pull --ff-only
docker compose up -d --build
docker compose logs --tail=80 -f site model
```

После правки `.env` примените настройки командой `docker compose up -d`. Чтобы остановить сайт и модель, выполните `docker compose down`.

## Подключите объявления

Утилиты ниже предназначены для подготовки данных внешнего каталога. Текущий интерфейс сайта показывает вымышленные объявления.

### Импорт из собственного XML-фида Циана

Возьмите XML, который агентство передаёт в Циан, и ключ API того же аккаунта. Импорт сверяет опубликованные объявления и ссылки по API. Адрес, цену, площадь и комнаты берёт из XML по `ExternalId`. Адрес должен содержать Москву и однозначно определять дом в одном из десяти открытых районов. Для импорта на сервере нужен Python 3.9 или новее. [API Циана](https://public-api.cian.ru/docs/latest) · [Формат XML](https://www.cian.ru/xml_import/doc/)

Сохраните XML в корне проекта как `cian-feed.local.xml`. Терминал предложит ввести ключ скрыто. Для запуска из скрипта можно передать его переменной `CIAN_API_KEY`. Параметр `--dry-run` показывает число подходящих и пропущенных записей.

```sh
python3 -m import_cian --feed cian-feed.local.xml --dry-run
python3 -m import_cian --feed cian-feed.local.xml
```

Команда создаёт `catalog.local.json`. В файле остаются опубликованные квартиры для долгосрочной аренды. Если API недоступен, предыдущая выгрузка сохраняется. Чтобы убрать опубликованные ранее карточки, если агентство сняло все подходящие объявления, повторите импорт с `--allow-empty`. XML-фид и итоговый каталог исключены из Git и сборки Docker.

### Собственная выгрузка JSON

Выгрузка для первого запуска — UTF-8 JSON-массив. Поля каждой записи:

| Поле | Значение |
| --- | --- |
| `id` | Уникальный идентификатор из латиницы в нижнем регистре, цифр и дефисов |
| `address` | Полный адрес дома в Москве с корпусом и строением |
| `district` | Точное название района из поля `districts` в `GET /api/catalog` |
| `pricePerMonth` | Месячная цена в рублях, целое число |
| `rooms` | Число комнат, `0` для студии |
| `area` | Площадь в м², положительное число |
| `sourceUrl` | Прямая HTTPS-ссылка на объявление аренды Циана или Яндекс Недвижимости |
| `checkedAt` | Дата проверки объявления в формате `YYYY-MM-DD` |

### Опубликуйте подключённую выгрузку

Сохраните выгрузку как `catalog.local.json` и задайте в `.env` значение `CATALOG_FILE=./catalog.local.json`. Этот файл можно вести отдельно от GitHub. Он должен читаться пользователем контейнера.

```sh
chmod 644 catalog.local.json
docker compose run --rm --no-deps site python -m site_catalog
docker compose up -d --force-recreate site
curl --fail --silent --show-error http://127.0.0.1:8765/api/catalog
```

Для обновления замените выгрузку, повторите проверку и пересоздайте контейнер `site`. Карта использует границы и тайлы OpenStreetMap. При подключении другого поставщика задайте `MAP_TILE_URL` с шаблоном `{z}/{x}/{y}` и обновите атрибуцию в `site/app.js`. [Условия тайлов OpenStreetMap](https://operations.osmfoundation.org/policies/tiles/)
