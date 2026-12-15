# Лабораторные работы 1–4: система приёма и анализа сдач

**Траектория: Python Core.** Устанавливаемый пакет Python 3.11+, CLI, token/AST-сходство,
ограниченный исполнитель, SQLite-журнал, восстановление и ручные решения преподавателя.
Код сдач не исполняется. Runtime-зависимостей вне стандартной библиотеки нет.

| Работа | Реализация | Отчёт и результаты |
|---|---|---|
| ЛР1 | Валидация, идемпотентный приём, два источника, реестр, 3 анализатора, typed timing | [Отчёт](reports/lab1_report.md) |
| ЛР2 | Ленивый конвейер, token/AST, корпус 64/64, разбиение семейств, top-k, профилирование | [Отчёт](reports/lab2_report.md), [качество](output/lab2/quality.json), [нагрузка](output/lab2/performance.json) |
| ЛР3 | Ограничения 3/20, отмена/тайм-аут, процессы, SQLite, CLI, транзакции | [Отчёт](reports/lab3_report.md), [измерения](output/lab3/performance.json) |
| ЛР4 | Retry, журнал попыток, два crash-сценария, решения, backup/restore, wheel, внешний plugin | [Отчёт](reports/lab4_report.md), [демо](output/lab4/demo.json), [проверка релиза](output/lab4/release_check.json) |

PDF-версии отчётов находятся в `output/pdf/`. Исходные задания не включены в репозиторий.

## Установка и проверка

Команды выполняются из корня проекта. На Windows после создания окружения:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m pytest -q
```

В Linux/macOS активируйте окружение командой `source .venv/bin/activate`.
Для офлайн-установки готового wheel из комплекта релиза:

```powershell
python -m pip install --no-index --no-deps dist/lab_submission_analyzers-1.0.0-py3-none-any.whl
```

Для базового запуска без установки пакета можно задать `$env:PYTHONPATH='src'`
(Linux/macOS: `export PYTHONPATH=src`) и использовать команды `python -m ...` ниже.

## Быстрый сквозной сценарий

```powershell
school --db school.sqlite3 submit data/submissions.jsonl
school --db school.sqlite3 analyze sub-001 --key demo-1 --analyzer template --config config/default.json
school --db school.sqlite3 diagnostics
```

Из вывода `analyze` скопируйте `job_id`, а затем `report_id` из отчёта:

```powershell
school --db school.sqlite3 status JOB_ID
school --db school.sqlite3 report JOB_ID
school --db school.sqlite3 decide REPORT_ID --teacher teacher-demo --outcome needs_clarification --rationale "Поясните использование шаблона"
school --db school.sqlite3 decisions REPORT_ID
```

`JOB_ID` и `REPORT_ID` здесь заменяются фактическими идентификаторами.
Автоматический вариант всего сценария, включая два сбоя, plugin-ошибку и отмену:

```powershell
python scripts/demo.py
```

Демо создаёт временную БД и сохраняет протокол в `output/lab4/`.
`school` эквивалентен `python -m submission_system.school_cli`.
Команда преподавателя сохраняет решения только по явному вводу человека;
в автоматическом демо используются явно обозначенные учебные решения.

## ЛР1: импорт и расширения

```powershell
python -m submission_system.cli data/submissions.jsonl
python -m submission_system.cli data/invalid_submissions.jsonl
python -m submission_system.analyze_cli data/submissions.jsonl data/assignments.json
```

Поля сдачи: `submission_id`, `student_id`, `assignment_id`, `submitted_at` с часовым поясом,
`text`, `code`, `ai_declaration: {used, details}`. Неизвестные поля запрещены.
При `used=true` требуется непустое `details`. Одна запись JSONL — одна версия сдачи.
Тот же ID с тем же каноническим хешем возвращает duplicate, с другим — conflict.
Повреждённая строка не останавливает CLI-импорт и имеет номер строки в отчёте.
`JsonlSubmissionSource.open()` — контекстный менеджер для досрочного выхода и ошибок.

## ЛР2: сходство и воспроизводимый эксперимент

```powershell
python scripts/lab2_experiment.py
lab2-similarity data/lab2/submissions.jsonl --query f4-0 --method token --threshold 0.08571428571428572 --top-k 5
lab2-similarity data/lab2/submissions.jsonl --query f4-0 --method ast --threshold 1 --top-k 5
```

Без замеров нагрузки: `python scripts/lab2_experiment.py --skip-benchmark`.
Эквивалент CLI: `python -m submission_system.similarity_cli`.
Порог 0.5 по умолчанию демонстрационный; выбранные пороги лежат в `quality.json`.
64 синтетические сдачи и 64 пары, 8 семейств, 8 template-only пар, seed=42.
Метаданные происхождения: `data/lab2/provenance.json`; пары: `data/lab2/pairs.json`.
Оценочные семейства не используются при подборе порога. `derivation_relation` —
учебная метка происхождения, а `review_required` — сигнал ручного разбора.

Добавьте полную строку в `data/lab2/config.json: allowed_templates` и повторите CLI:
изменится `config_hash`, позиции исключённого шаблона сохранятся. Конфигурация исключает
полные строки после strip. Генератор полного эксперимента восстанавливает исходную конфигурацию.
Индекс растёт с корпусом; потоковое чтение не делает его память константной.

Интеграция сходства с постоянным журналом:

```powershell
school submit data/submissions.jsonl
school analyze sub-001 --key token-1 --analyzer token-similarity --config config/similarity.json
```

Встроенные анализаторы: length, template, ai-declaration, token-similarity,
ast-similarity; broken нужен для демонстрации отказа доверенного plugin.

## ЛР3–4: очередь, отмена и восстановление

```powershell
school enqueue sub-001 --key pending-1
school run --concurrency 3 --queue-limit 20
school batch --analyzer length --key-prefix batch-1 --concurrency 3 --queue-limit 20
school demo-cancel sub-001 --key cancel-1
school analyze sub-001 --key timeout-1 --config config/hang.json
school analyze sub-001 --key retry-1 --config config/transient.json
school analyze sub-001 --key failure-1 --analyzer broken
```

`enqueue` сохраняет durable backlog без запуска. `queue_limit` ограничивает оперативную
очередь исполнителя; чтение durable backlog использует backpressure. API `enqueue()`
исполнителя отказывает при переполнении, сдача остаётся в БД.
`cancel JOB_ID` отменяет queued-задание. Для running-отмены используется владеющий
исполнитель, демонстрация — `demo-cancel`. Подпроцесс завершается и ожидается его выход.
Один провал не отменяет остальные задания (collect-errors).

Повтор ключа с той же нагрузкой возвращает прежний job; изменение нагрузки даёт conflict.
После failed повторяйте с новым ключом. Тайм-аут является отдельным конечным исходом,
автоматически повторяются только явно временные ошибки. Есть max_attempts, backoff и jitter.

Для каждой точки сбоя сначала создайте новое queued-задание:

```powershell
school enqueue sub-001 --key crash-1
school run --crash-at after_compute
school run
school enqueue sub-001 --key crash-2
school run --crash-at after_commit
school run
```

Crash-команда ожидаемо завершается с кодом 3. До commit сохраняется running-попытка;
восстановление отмечает её interrupted и создаёт новую. После commit сохраняются
succeeded и единственный отчёт; повторное выполнение не требуется.
Здесь моделируется потеря родительского процесса на точных границах протокола;
жёсткое отключение питания и сбой оборудования отдельно не проверялись.
Повторы сохранения идентичного отчёта возвращают прежний report_id.

SQLite доступна одному изменяющему CLI-процессу одновременно (файловый owner lock).
Во время работы можно читать status/report, но нельзя запускать второй исполнитель.
Уровень доступа — локальный доверенный пользователь ОС. teacher_id — ввод CLI,
аутентификации и изоляции нескольких пользователей нет.

```powershell
school backup school.backup.sqlite3
school --db restored.sqlite3 restore school.backup.sqlite3
```

Restore принимает только новый путь БД; существующие данные не перезаписываются.
Схема и переходы: [architecture.md](docs/architecture.md).
JSON-журнал — `logs/jobs.jsonl`; сводка — `school diagnostics`.

## Измерения и релиз

```powershell
python scripts/lab3_benchmark.py
python -m pip wheel . --no-deps --wheel-dir dist
python -m pip wheel examples/extra_analyzer --no-deps --wheel-dir dist
python scripts/release_check.py
```

Проверка релиза создаёт новое окружение, устанавливает wheels без сети и запускает
CLI из временной папки вне проекта. Внешний plugin также проверяется через установленный wheel.
Описания API и создания plugin: [plugins.md](docs/plugins.md).
GitHub Actions проверяет Python 3.11/3.12 на Windows/Linux; локально проверена Windows/Python 3.11.
Не утверждается, что удалённый CI уже выполнен до загрузки на GitHub.

Независимый запуск другим студентом/преподавателем требует реального участника:
[бланк проверки](docs/independent_review.md). Автоматическая проверка не заменяет этот пункт.
Изучите [AI_USAGE.md](AI_USAGE.md) и [план защиты](docs/defense.md).

## Загрузка на GitHub

Создайте **пустой** репозиторий без README и выполните в папке проекта:

```powershell
git remote add origin https://github.com/ВАШ_ЛОГИН/ВАШ_РЕПОЗИТОРИЙ.git
git push -u origin main
git push origin --tags
```

Готовый комплект содержит локальную историю и теги lab-1, lab-2, lab-3, lab-4, release-1.0.
Если загружаете только файлы через веб-интерфейс, теги и история Git не переносятся:
используйте команды выше из подготовленной папки либо восстановите bundle из комплекта.
Коммиты подготовки созданы текущей датой; история по учебным неделям не имитируется.
В релиз не входят виртуальные окружения, локальные БД, IDE-файлы, токены и логи исполнения.

## Ограничения

Учебный прототип: синтетические данные, небольшой корпус и измеренная нагрузка до 5000 записей.
Сходство не доказывает нарушение и не устанавливает ИИ-авторство. Решение сохраняет человек.
Подпроцесс анализатора обеспечивает управляемое завершение доверенного plugin,
но не является песочницей для исполнения недоверенного кода. Код сдач только разбирается.
Долговременное хранение — локальная SQLite, один владелец, без HTTP и распределённой очереди.
