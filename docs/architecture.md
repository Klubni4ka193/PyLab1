# Архитектура и состояние

Траектория Python Core. Модели — dataclass; валидация выполняется явно при входе.
Аннотации помогают инструментам, но не проверяют внешние JSON во время выполнения.

## Слои

- `validation.py`, `models.py`: строгая схема и доменные объекты, без HTTP/stdin.
- `repository.py`, `service.py`: приём через структурный Protocol, duplicate/conflict.
- `sources.py`: два источника; `open()` управляет файловым ресурсом.
- `analyzers.py`, `plugins.py`, `analyzer_service.py`: синхронный контракт и реестр фабрик.
- `features.py`, `comparison.py`: ленивый конвейер и сравнение без привязки к хранению.
- `storage.py`: SQLite-журнал и транзакционные границы.
- `execution.py`: bounded scheduler; `worker.py`: отдельный завершаемый процесс анализатора.
- `school_cli.py`: ввод/вывод и сборка зависимостей.

Protocol задаёт необходимые методы без требования общего базового класса. Композиция
передаёт репозиторий/реестр в сервис. Это позволяет подменять реализации в тесте.

## Схема БД v1

| Таблица | Ключ | Содержание |
|---|---|---|
| submissions | submission_id | Неизменные исходники JSON и канонический SHA-256 |
| jobs | job_id, UNIQUE idempotency_key | Сдача/хеш, анализатор/config_hash, конфигурация, correlation_id, статус, attempt_no, timestamps |
| attempts | job_id + attempt_no | Каждая попытка, начало/конец и error_code |
| reports | report_id, UNIQUE job_id | Единственный канонический отчёт и timestamp |
| decisions | decision_id | report_id, teacher_id, outcome, rationale, created_at; история без UPDATE |

Foreign keys включены. Вставка отчёта и переход succeeded находятся в одной транзакции.
Ошибка commit откатывает обе операции. Отдельный метод finish не разрешает succeeded.
Повтор записи равного отчёта возвращает прежний ID, отличного — conflict.
Сериализация канонического хеша использует JSON с сортировкой полей, а не неоднозначное
соединение произвольных строк разделителем. ID сдачи исключён из хеша содержимого.

## Переходы job

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running: start / attempt_no + 1
    queued --> cancelled: cancel before start
    running --> succeeded: atomic report + status
    running --> failed: permanent / exhausted transient
    running --> timed_out: deadline / kill + wait
    running --> cancelled: cancel / kill + wait
    running --> queued: transient / backoff + jitter
    running --> queued: restart / retain interrupted attempt
```

Состояния попытки retry/interrupted дополнительно фиксируют причину повторного выполнения.
Повтор запуска failed — новый idempotency_key и новый job; история старого остаётся.
Максимум попыток применяется также к восстановлению прерванного job.

## Модель выполнения

Один asyncio scheduler, concurrency_limit рабочих корутин и asyncio.Queue(queue_limit).
Каждый вызов sync-анализатора выполняется в новом управляемом процессе Python.
Это дороже thread pool и pool процессов на коротких заданиях, зато зависший доверенный
plugin можно завершить отдельно, не оставляя неуправляемый поток после тайм-аута.
Код сдачи не запускается. Допускаются только установленные доверенные plugin.
При выходе kill/wait освобождают дочерний процесс; CancelledError пробрасывается.
Синхронные короткие SQLite-транзакции выполняются в родителе; это ограничение
однопроцессного CLI, не обещание неблокирующей высоконагруженной службы.

Входная очередь и durable backlog различны. CLI enqueue сохраняет backlog в SQLite;
resume постепенно наполняет ограниченную оперативную очередь. API runner.enqueue()
даёт явный QueueFullError. Политика collect-errors сохраняет независимые результаты.
Owner lock предотвращает одновременное восстановление чужих running-заданий.

## Отказы и диагностика

Permanent: невалидный результат, неизвестный анализатор, ошибка plugin, отсутствующий
reference. Transient: временная недоступность адаптера/подпроцесса.
Тайм-аут — конечный timed_out без автоматического retry; отмена — конечный cancelled.
Backoff: min(base * 2^(attempt_no-1) + uniform(0,jitter), 60). Random(seed=42) управляем.
Повторные внешние записи требуют собственного idempotency_key: тайм-аут не доказывает,
что внешняя операция не выполнилась. Встроенные анализаторы не выполняют внешних записей.

Лог содержит только correlation_id, job_id, attempt_no, status, duration_ms, error_code,
analyzer_version. Версия до получения ответа может быть unknown. Исключения plugin
не журналируются целиком, поскольку их текст может включать код/секрет.
Сводка diagnostics содержит статусы, суммарную длительность попыток и количество повторов.

После after_compute: running + нет отчёта → interrupted → новая попытка.
После after_commit: succeeded + отчёт → не запускается повторно.
Сбой хранилища оставляет объяснимое незавершённое состояние для recovery; не выдаётся
ложный succeeded. Миграция с исторических версий схемы в основной уровень не включена.
