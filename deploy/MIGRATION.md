# Переезд сборщика с ПК на сервер

Переносится одна и та же база. Сборщик на сервере продолжает её с сохранённой позиции в потоке (Last-Event-ID) и догоняет всё, что пришло за время переезда. Поток хранит около 7 дней, так что правки не теряются. Простой запишется в `collection_gaps` как `collector_downtime`.

**Уложиться в 1–2 часа** от остановки на ПК до запуска на сервере. Метка отката проверяется в окне 48–54 ч после правки. Если простой длиннее ~6 ч, часть меток закроется как `unknown`.

Ниже `USER@SERVER` означает твой логин и адрес сервера.

## 0. Заранее (сборщик на ПК пока работает)

1. Сервер: Ubuntu 22.04/24.04 или AlmaLinux 9 (на Alma сначала `sudo dnf install -y python3.12`), 1 vCPU, 1 ГБ RAM, от 5 ГБ свободного диска, тариф без жёсткого лимита трафика (входящих примерно 10–15 ГБ в сутки).
2. Скопировать папку `deploy` на сервер и подготовить его:
   ```
   scp -r deploy USER@SERVER:~/
   ssh USER@SERVER "sudo bash ~/deploy/setup_server.sh"
   ```
   Скрипт создаёт пользователя `wikimon` и папку `/srv/wikimon`, проверяет Python 3.10+ и синхронизацию часов и устанавливает службу. Сам сборщик он не запускает.
3. Скопировать код (из папки проекта на ПК, в PowerShell):
   ```
   scp -r wikimon scripts USER@SERVER:~/
   ssh USER@SERVER "sudo cp -r ~/wikimon ~/scripts /srv/wikimon/ && sudo chown -R wikimon:wikimon /srv/wikimon"
   ```

## 1. Остановить сборщик на ПК

1. В окне «wikimon collector» нажать **Ctrl+C**. Дождаться, пока Python завершится (обычно несколько секунд), и на вопрос «Завершить выполнение пакетного файла [Y(да)/N(нет)]?» ответить **Y**. Иначе `.bat` через 30 с запустит сборщик снова.
2. Проверить, что процесса больше нет:
   ```
   tasklist /fi "imagename eq python.exe"
   ```
3. Посмотреть файлы: `dir data\assessed`. Если `wikimon.sqlite-wal` остался, его тоже нужно копировать.

## 2. Скопировать базу и ключ

В PowerShell, из папки проекта:
```
certutil -hashfile data\assessed\wikimon.sqlite SHA256
scp data\assessed\wikimon.sqlite USER@SERVER:~/
scp data\assessed\wikimon.sqlite-wal USER@SERVER:~/      # только если файл есть
scp $env:USERPROFILE\.wikimon\hmac.key USER@SERVER:~/
```
На сервере:
```
sha256sum ~/wikimon.sqlite                 # должно совпасть с certutil
sudo mv ~/wikimon.sqlite* /srv/wikimon/data/assessed/
sudo mv ~/hmac.key /home/wikimon/.wikimon/hmac.key
sudo chown -R wikimon:wikimon /srv/wikimon/data /home/wikimon/.wikimon
sudo chmod 600 /home/wikimon/.wikimon/hmac.key
```
Ключ не класть в репозиторий и не пересылать в мессенджерах. Без того же ключа сборщик откажется работать с базой.

## 3. Проверить и запустить

```
cd /srv/wikimon
sudo -u wikimon /usr/local/bin/wikimon-python -c "import sqlite3; print(sqlite3.connect('file:data/assessed/wikimon.sqlite?mode=ro', uri=True).execute('PRAGMA quick_check').fetchone())"
sudo systemctl start wikimon-collector
sudo systemctl status wikimon-collector
tail -f data/assessed/logs/collector.log
```
В логе должно быть `collector_downtime: ... (replay from stored Last-Event-ID)` и `session N started (... resume=Last-Event-ID)`, а дальше обычные `connection closed: server_closed`.

Через 5–10 минут:
```
sudo -u wikimon /usr/local/bin/wikimon-python -m wikimon status --db data/assessed/wikimon.sqlite
sudo -u wikimon /usr/local/bin/wikimon-python scripts/check_health.py
```

## 4. После переезда

- Старую базу на ПК не удалять до конца проекта: это резервная копия на момент переезда. Сборщик на ПК больше не запускать, иначе получатся две расходящиеся базы.
- Полезные команды: `sudo systemctl restart|stop|status wikimon-collector`, `journalctl -u wikimon-collector -f`.
- Служба сама перезапускает сборщик после сбоя или перезагрузки сервера (`Restart=always`).
- В отчёте записать дату и время переезда и длительность простоя из `collection_gaps`.
