# Plugin API v1

Установленный доверенный plugin предоставляет фабрику без аргументов:

```python
class MyAnalyzer:
    analyzer_id = "my-analyzer"
    analyzer_version = "1.0"

    def analyze(self, submission, context):
        # Возвращает submission_system.models.AnalysisReport.
        # Читает submission.code как данные, не исполняет его.
        ...
```

Context содержит assignment_id и allowed_templates, а для similarity-адаптера —
необязательный reference_submission. Контракт синхронный. Реестр выбирает фабрику
по строковому ID; центральный AnalysisService не ветвится по классам.

В pyproject.toml внешнего пакета:

```toml
[project.entry-points."submission_system.analyzers"]
my-analyzer = "my_package:MyAnalyzer"
```

Имя entry point должно совпадать с analyzer_id. Повтор встроенного ID — ошибка конфигурации.
Результат валидируется: схема, тип feedback, диапазон чисел, существующие исходные строки
и подтверждение matched_text. Ошибки PermanentError не повторяются, TransientError
повторяются в пределах max_attempts. Не помещайте секреты и исходный код в исключения.

Готовый пример — `examples/extra_analyzer`:

```powershell
python -m pip install ./examples/extra_analyzer
school analyze sub-001 --key plugin-demo --analyzer nonempty
```

`tests/test_external_plugin.py` проверяет контракт и обнаружение entry point;
`scripts/release_check.py` устанавливает отдельный wheel plugin в чистом окружении
и действительно запускает его через дочерний процесс CLI.
Совместимость между разными версиями API не заявляется; текущая версия API — 1.
