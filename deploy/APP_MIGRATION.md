# Переезд живого приложения с Mac на сервер

Переезжает живое приложение: сборщик, скоринг и веб-страница вместе с **его собственной** живой базой (`data/live/live.sqlite`) и её ключом (`data/live/hmac.key`). Оценочная база сбора с 22 октября по 19 ноября не трогается. Служба приложения её даже не видит (`InaccessiblePaths=-/srv/wikimon/data`).

На сервере приложение продолжает ту же живую базу с сохранённой позиции в потоке (Last-Event-ID) и догоняет правки, пришедшие за время переезда. Поток хранит около 7 дней. Простой запишется в `collection_gaps` как `collector_downtime`, а правило «нарушенных окон» не даст ему исказить оценки. Чем короче переезд, тем лучше: **цель — меньше часа** от остановки на Mac до запуска на сервере.

Страница слушает только `127.0.0.1` на сервере. Открывать её через SSH-туннель (шаг 5): так страница без логина и форма оценки не видны из интернета.

Ниже `USER@SERVER` — твой логин и адрес сервера. Сервер тот же, где работал сборщик (`/srv/wikimon`, пользователь `wikimon`). Приложение живёт рядом, в `/srv/wikimon/app`.

## 0. Заранее (приложение на Mac пока работает)

1. **Ресурсы сервера.**
   - Нужно около 500 МБ свободной памяти: приложение с моделями занимает 200–300 МБ.
   - Живая база растёт примерно на 160 МБ в сутки. До конца проекта нужно несколько ГБ свободного диска.
   - Проверить:
     ```
     ssh USER@SERVER "free -m; df -h /srv"
     ```
2. **Выключить старые службы оценочного сбора.** Сбор закончился 19 ноября, метки дособраны 21 ноября, так что обе службы больше не нужны. Скрипт установки откажется работать, пока они включены.
   ```
   ssh -t USER@SERVER "sudo systemctl disable --now wikimon-collector wikimon-drain"
   ssh USER@SERVER "systemctl is-enabled wikimon-collector wikimon-drain; systemctl is-active wikimon-collector wikimon-drain"
   ```
   Вторая команда должна вывести `disabled` дважды и `inactive` дважды.
3. **Поставить на сервер `uv` и `rsync`.** `uv` ставит отдельный Python 3.15.2: модели сохранены именно с ним и с закреплёнными версиями библиотек. Системный Python сервера не меняется.
   ```
   ssh -t USER@SERVER "curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh"
   ssh -t USER@SERVER "command -v rsync || sudo apt-get install -y rsync || sudo dnf install -y rsync"
   ```
4. **Скопировать код с ветки `main`.** Копируется только то, что приложению нужно на сервере: список в `deploy/server_files.txt` (код приложения, нужные ему модули `analysis/` и `wikimon/`, модели, файл истории, файлы установки). Тесты, анализ, данные и отчёт на сервер не попадают. Старая копия на сервере сначала удаляется, чтобы в ней не осталось лишних файлов.
   ```
   git switch main && git pull && git status --short     # status: только файлы, которых нет в git
   ssh USER@SERVER "rm -rf ~/wikimon-app"
   rsync -a -r --files-from=deploy/server_files.txt --exclude __pycache__ --exclude .DS_Store . USER@SERVER:~/wikimon-app/
   ```
5. **Установить приложение.** Скрипт:
   - ставит Python и библиотеки;
   - копирует код в `/srv/wikimon/app`;
   - проверяет набор моделей;
   - включает службу `wikimon-app`.

   Служба не запустится, пока на месте нет живой базы и ключа. Поэтому перезагрузка сервера до переезда не начнёт новую, отдельную базу. Первый раз установка занимает несколько минут.
   ```
   ssh -t USER@SERVER "sudo bash ~/wikimon-app/deploy/setup_app.sh"
   ```
   В конце должно быть `models frozen ...` и `Ready. Next: copy the live database ...`.

## 1. Остановить приложение на Mac

1. В окне, где запущено `python -m app run`, нажать **Ctrl+C**. Дождаться, пока процесс завершится: сборщик закрывает свою сессию, это может занять до 2 минут.
2. Проверить, что процесса больше нет. Команда ничего не должна вывести:
   ```
   pgrep -fl "app run"
   ```
3. Сделать целую копию базы одним файлом, вместе с журналом записи (`-wal`), и посчитать хэши:
   ```
   sqlite3 data/live/live.sqlite ".backup 'data/live/live_transfer.sqlite'"
   chmod 600 data/live/live_transfer.sqlite data/live/hmac.key
   shasum -a 256 data/live/live_transfer.sqlite data/live/hmac.key
   ```

## 2. Перенести базу и ключ

На сервере сначала убедиться, что служба не работает и папка базы пуста:
```
ssh -t USER@SERVER
sudo systemctl stop wikimon-app; systemctl is-active wikimon-app       # inactive
sudo ls -A /srv/wikimon/app/data/live                                  # пусто
exit
```

С Mac:
```
scp data/live/live_transfer.sqlite data/live/hmac.key USER@SERVER:~/
ssh -t USER@SERVER
sha256sum ~/live_transfer.sqlite ~/hmac.key          # должны совпасть с хэшами на Mac
sudo install -o wikimon -g wikimon -m 600 ~/live_transfer.sqlite /srv/wikimon/app/data/live/live.sqlite
sudo install -o wikimon -g wikimon -m 600 ~/hmac.key /srv/wikimon/app/data/live/hmac.key
rm ~/live_transfer.sqlite ~/hmac.key
exit
```

Ключ — секрет проекта. Его не коммитить, не пересылать почтой и не оставлять в домашней папке.

Затем на Mac отложить живую папку целиком:
```
mv data/live data/live_moved_to_server_$(date +%F)
```
Это резервная копия на момент переезда. Если потом случайно запустить приложение на Mac, оно начнёт новую базу со своим ключом, явно отдельную, а не продолжит ту же базу, что и сервер.

## 3. Запустить на сервере

```
ssh -t USER@SERVER
sudo systemctl start wikimon-app
sudo journalctl -u wikimon-app -f
```

В журнале должно появиться:
- `already exists /srv/wikimon/app/data/live/live.sqlite`;
- затем `open http://127.0.0.1:8765`;
- затем сообщение сборщика о простое (`collector_downtime`) и продолжение потока с Last-Event-ID.

Выйти из журнала: Ctrl+C, служба при этом продолжает работать. Шаг 4 выполняется в том же окне, на сервере.

Если в журнале `created ... live.sqlite`, значит, база была не на месте и приложение начало новую. Служба этого не допускает (`ConditionPathExists`), но если такое всё же случилось:
1. Остановить службу: `sudo systemctl stop wikimon-app`.
2. Удалить всё, что она создала:
   ```
   sudo rm -f /srv/wikimon/app/data/live/{live.sqlite,live.sqlite-wal,live.sqlite-shm,live.sqlite.lock,live.sqlite.lock-journal,hmac.key}
   ```
3. Повторить шаг 2 с самого начала, с `scp` на Mac. Файлы на Mac лежат в отложенной папке `data/live_moved_to_server_...`.

## 4. Проверить

```
systemctl status wikimon-app
sudo -u wikimon /srv/wikimon/app/.venv/bin/python -c "import sqlite3; c = sqlite3.connect('file:/srv/wikimon/app/data/live/live.sqlite?mode=ro', uri=True); print(c.execute('SELECT COUNT(*), MAX(received_ts) FROM edits').fetchone())"
```

Число правок должно расти, а `MAX(received_ts)` должен быть в пределах последних секунд.

## 5. Открыть страницу через туннель

На Mac, в отдельном окне терминала (оно должно оставаться открытым):
```
ssh -N -L 8765:127.0.0.1:8765 USER@SERVER
```
Затем открыть в браузере `http://localhost:8765/`.
- Главная страница: живые правки.
- `/monitor`: сборщик `running`, простой переезда в таблице «Gaps».

Если порт 8765 на Mac занят, взять другой слева: `-L 8766:127.0.0.1:8765` и `http://localhost:8766/`.

Преподавателю нужен свой SSH-доступ к серверу (отдельный пользователь без sudo) или показ с твоего экрана.

## 6. Дальше, до конца проекта

- **Перезапуск.** Служба перезапускается сама через 30 секунд, если:
  - процесс упал;
  - сборщик остановился сам (тогда приложение завершается с ошибкой);
  - сервер перезагрузился.

  Если ошибка повторяется (больше 5 запусков за час), служба остаётся в состоянии `failed`. Тогда:
  1. Прочитать причину на сервере: `sudo journalctl -u wikimon-app -n 50`.
  2. Исправить её.
  3. Запустить снова: `sudo systemctl reset-failed wikimon-app && sudo systemctl start wikimon-app`.
- **Проверять раз в день-два:** `/monitor` через туннель или `systemctl status wikimon-app` на сервере. Через день после переезда посмотреть там строку `Memory: ... (peak ...)`: пик должен быть заметно ниже `MemoryHigh` (650 МБ).
- **Полезные команды** (на сервере, после `ssh -t USER@SERVER`):
  - `sudo systemctl status|restart|stop wikimon-app`
  - `sudo journalctl -u wikimon-app --since "1 hour ago"`
- **Обновить код.**
  1. Снова выполнить шаг 0.4.
  2. Затем: `ssh -t USER@SERVER "sudo bash ~/wikimon-app/deploy/setup_app.sh"`.

  Скрипт сам остановит службу, заменит код и библиотеки, проверит модели и запустит службу снова. Данные в `/srv/wikimon/app/data` не меняются.
- **Модели с учителем (issue #25).** Выкатывать только после того, как снята копия живой базы для их проверки (9 декабря 2026 после 06:00 UTC, `docs/supervised_protocol.md`). До этого службу не перезапускать: она проверяет метки тестовых дней.
  1. На Mac перейти на ветку с моделями и выполнить шаг 0.4: файл `app/model_files/supervised_models.joblib` уедет вместе с папкой.
  2. `ssh -t USER@SERVER "sudo bash ~/wikimon-app/deploy/setup_app.sh"`. В конце скрипт печатает `methods: baseline iforest lof logistic boosting`. Если в строке только три метода, файла моделей с учителем на сервере нет.
  3. В `/queue` появятся порядки «Logistic regression» и «Gradient boosting». Ими оцениваются только правки, полученные после выкатки; старые правки остаются с тремя оценками.
- **Конец проекта** (на сервере, после `ssh -t USER@SERVER`).
  1. Остановить службу навсегда: `sudo systemctl disable --now wikimon-app`.
  2. Если живая база нужна на Mac, сделать её целую копию на сервере. Утилиты `sqlite3` там может не быть, поэтому через Python приложения:
     ```
     sudo -u wikimon /srv/wikimon/app/.venv/bin/python -c "import sqlite3; s = sqlite3.connect('file:/srv/wikimon/app/data/live/live.sqlite?mode=ro', uri=True); d = sqlite3.connect('/srv/wikimon/app/data/live_final.sqlite'); s.backup(d); d.close()"
     ```
  3. Положить копию в свою домашнюю папку, читаемой для себя:
     ```
     sudo install -o "$USER" -m 600 /srv/wikimon/app/data/live_final.sqlite ~/
     exit
     ```
  4. На Mac: `scp USER@SERVER:~/live_final.sqlite data/`. Затем на сервере удалить `~/live_final.sqlite`.
- **В отчёт** записать дату и время переезда и длительность простоя из `collection_gaps`.

## 7. Открыть страницу в локальной сети (вход по паролю, HTTPS)

Делается после шагов 1–4, когда приложение уже работает на сервере. После этого шага страница открывается не только через туннель, но и по адресу сервера в локальной сети. Она защищена:
- **Вход.** Без входа видна только страница входа. Учётная запись одна. Пароль хранится только в виде хэша в `/srv/wikimon/app/data/live/login.json`, не в git.
- **HTTPS.** Соединение шифруется сертификатом, созданным на самом сервере. Обычный HTTP не отвечает.
- **Только локальная сеть.** Порт 8765 открыт в firewalld (или ufw) только для неё.
- **Защита от подбора.**
  - После 5 неверных паролей с одного адреса вход с него закрыт на 15 минут.
  - После 20 неверных паролей со всех адресов локальной сети вместе вход из сети закрыт на 15 минут. Через туннель войти при этом можно, сбор продолжается.
- **Срок входа.** Вход действует 14 дней с момента входа и переживает перезапуск службы. «Sign out» завершает входы на всех устройствах.
- **Сбор важнее страницы.** Если локального адреса ещё нет (например, сразу после загрузки сервера), служба работает на `127.0.0.1`, а локальный адрес пробует занять снова каждые 30 секунд.

Адрес сервера в репозиторий не попадает: он хранится только в `/etc/wikimon-app.env` на сервере.

1. **Обновить код на сервере** с ветки `main`: шаг 0.4 на Mac, затем на сервере `bash ~/wikimon-app/deploy/setup_app.sh`.
2. **Узнать локальный адрес сервера.** На сервере:
   ```
   ip -4 -o addr show
   ```
   Нужен адрес IPv4 вида `192.168.x.x` или `10.x.x.x` у сетевой карты локальной сети, не `127.0.0.1`. Адрес должен быть постоянным, а не меняющимся через DHCP: иначе после смены адреса страница по нему пропадёт, и скрипт нужно будет запустить снова с новым адресом.
3. **Задать пароль**, не короче 12 символов. На сервере:
   ```
   cd /srv/wikimon/app && sudo -u wikimon .venv/bin/python -m app set-password
   ```
   Команда спросит имя и пароль (пароль два раза). Позже её же можно использовать, чтобы сменить пароль: перезапуск не нужен, старые входы при этом заканчиваются. Запускать её именно через `sudo -u wikimon`, а не просто под `root`: иначе служба не сможет прочитать файл, и команда сама откажется работать.
4. **Открыть страницу в сеть.** На сервере, где `АДРЕС` — адрес из пункта 2:
   ```
   sudo bash ~/wikimon-app/deploy/setup_lan.sh АДРЕС
   ```
   Скрипт создаёт сертификат, записывает адрес для службы, открывает порт только для локальной сети и перезапускает службу. В конце он печатает отпечаток сертификата (`SHA256 Fingerprint=...`): запиши его.
5. **Открыть в браузере** `https://АДРЕС:8765/`.
   - При первом входе браузер предупредит, что сертификат не подтверждён: его создал сам сервер, а не центр сертификации. Сравни отпечаток в браузере (просмотр сертификата → SHA-256) с тем, что напечатал скрипт. Если совпадает, прими сертификат. Если нет, не вводи пароль.
   - Войти под именем и паролем из пункта 3. «Sign out» в правом верхнем углу — выход.
6. **Туннель тоже продолжает работать**, но теперь через HTTPS и тоже со входом: `https://localhost:8765/`.

Вернуть как было, только туннель:
```
sudo rm /etc/wikimon-app.env && sudo systemctl restart wikimon-app
sudo firewall-cmd --permanent --zone=ЗОНА --remove-rich-rule='rule family="ipv4" source address="СЕТЬ" port port="8765" protocol="tcp" accept' && sudo firewall-cmd --reload
```
`ЗОНА` и `СЕТЬ` скрипт напечатал в строке `firewalld (zone ЗОНА): port 8765 open for СЕТЬ only`. Пароль после этого всё равно спрашивается. Чтобы вход совсем не спрашивался, удалить `login.json`.
