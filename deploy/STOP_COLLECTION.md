# Конец сбора: остановить поток правок, доделать метки

После этого шага новые правки в базу не попадают. Проверки меток (48–54 ч) продолжаются, пока у каждой собранной правки не будет метки. Последние метки появятся не позже чем через 54 ч после последней правки, обычно через 48 ч с небольшим.

Момент остановки сборщика становится концом периода сбора. Его записывает сама команда `drain` (`collection_end_iso` в `collection_meta`). После этого `run` на этой базе больше не запускается, поэтому никакого «догона» из потока по Last-Event-ID не будет.

Все команды на сервере от root.

## 0. Скопировать новый код на сервер

Папка `wikimon_update_2026-11-19` (в ней `wikimon/collector.py`, `wikimon/__main__.py`, `deploy/wikimon-drain.service`). С Mac, из папки, где она лежит:

```
scp -r wikimon_update_2026-11-19 root@10.0.210.226:~/
```

## 1. Резервная копия кода

```
B=/root/wikimon_backup_2026-11-19
mkdir -p $B && cp -a /srv/wikimon/wikimon $B/
```

## 2. Остановить сборщик (это и есть конец сбора)

```
systemctl stop wikimon-collector
systemctl disable wikimon-collector
systemctl is-active wikimon-collector          # должно быть: inactive
date -u
tail -3 /srv/wikimon/data/assessed/logs/collector.log   # "session ended: interrupted"
```

## 3. Резервная копия базы (после остановки, до drain)

```
df -h /root                                    # нужно ~2 ГБ свободно
/usr/local/bin/wikimon-python -c "import sqlite3; s=sqlite3.connect('/srv/wikimon/data/assessed/wikimon.sqlite'); d=sqlite3.connect('$B/wikimon.sqlite'); s.backup(d); d.close(); print('backup ok')"
sha256sum $B/wikimon.sqlite
```

## 4. Поставить код и службу

```
cp ~/wikimon_update_2026-11-19/wikimon/*.py /srv/wikimon/wikimon/
cp ~/wikimon_update_2026-11-19/deploy/wikimon-drain.service /etc/systemd/system/
chown -R wikimon:wikimon /srv/wikimon/wikimon
systemctl daemon-reload
```

## 5. Запустить режим «только метки»

```
systemctl enable --now wikimon-drain
sleep 5
grep -E "collection closed|_iso:|edits_at_close|drain" /srv/wikimon/data/assessed/logs/collector.log | tail -8
cd /srv/wikimon && sudo -u wikimon /usr/local/bin/wikimon-python -m wikimon status --db data/assessed/wikimon.sqlite | head -3
```

В логе и в `status` будут строки:
- `collection_end_iso` — конец периода сбора (момент остановки сборщика), его вписать в метод;
- `last_edit_event_iso` — время последней сохранённой правки;
- `labels_complete_by_iso` — не позже этого момента метки будут готовы;
- `drain: N edits still waiting for a label` — раз в 10 минут, N уменьшается.

Когда меток не останется, служба сама завершится (`drain ended: labels_complete`, `systemctl status wikimon-drain` покажет `inactive (dead)` с кодом 0). После перезагрузки сервера она продолжит с того же места.

## Если что-то пошло не так

- `the stream collector seems to be running`: сборщик ещё работает. Повторить шаг 2.
- Вернуться к сбору после запуска `drain` нельзя на этой же базе: это защищает конец периода. Если остановили по ошибке, восстановить базу из `$B/wikimon.sqlite` и старый код из `$B/wikimon`, затем `systemctl enable --now wikimon-collector`. Простой запишется как `collector_downtime`.
