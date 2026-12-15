"""Build repository Markdown reports and visually verifiable PDFs from real artifacts.

Optional authoring dependency: reportlab. Runtime application stays standard-library only.
"""
from html import escape
import json
from pathlib import Path
import re

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,PageBreak

ROOT=Path(__file__).resolve().parents[1]


def load(path):
    return json.loads((ROOT/path).read_text(encoding="utf-8"))


def build(number,title,pages):
    report_dir=ROOT/"reports"
    pdf_dir=ROOT/"output/pdf"
    report_dir.mkdir(exist_ok=True)
    pdf_dir.mkdir(parents=True,exist_ok=True)
    font_candidates=[(Path("C:/Windows/Fonts/arial.ttf"),Path("C:/Windows/Fonts/arialbd.ttf")),
                     (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"))]
    regular,bold=next((a,b) for a,b in font_candidates if a.exists() and b.exists())
    pdfmetrics.registerFont(TTFont("Body",str(regular)))
    pdfmetrics.registerFont(TTFont("BodyBold",str(bold)))
    body=ParagraphStyle("body",fontName="Body",fontSize=10.2,leading=14.5,spaceAfter=8)
    small=ParagraphStyle("small",parent=body,fontSize=8.5,leading=11,spaceAfter=2)
    heading=ParagraphStyle("heading",parent=body,fontName="BodyBold",fontSize=13,leading=17,spaceBefore=10,spaceAfter=10)
    large=ParagraphStyle("large",parent=heading,fontSize=19,leading=24,spaceAfter=15)
    story=[]
    markdown=[f"# Лабораторная работа {number}. {title}","","Траектория: Python Core. Дата подготовки: 15.12.2026.",""]
    for page_index,sections in enumerate(pages):
        if page_index:
            story.append(PageBreak())
        story.append(Paragraph(f"Лабораторная работа {number}" if page_index==0 else f"ЛР{number} / продолжение",heading))
        if page_index==0:
            story.append(Paragraph(escape(title),large))
            story.append(Paragraph("Python Core • Учебный проект • 15.12.2026",body))
        for kind,content in sections:
            if kind=="h":
                story.append(Paragraph(escape(content),heading))
                markdown.extend(["## "+content,""])
            elif kind=="p":
                story.append(Paragraph(escape(content),body))
                markdown.extend([content,""])
            elif kind=="table":
                rows=content
                cells=[[Paragraph(escape(str(cell)),small) for cell in row] for row in rows]
                width=(A4[0]-40*mm)/len(rows[0])
                table=Table(cells,colWidths=[width]*len(rows[0]),repeatRows=1,hAlign="LEFT")
                table.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#e8eef4")),
                    ("VALIGN",(0,0),(-1,-1),"TOP"),("GRID",(0,0),(-1,-1),.3,colors.HexColor("#bac6d2")),
                    ("LEFTPADDING",(0,0),(-1,-1),6),("RIGHTPADDING",(0,0),(-1,-1),6),
                    ("TOPPADDING",(0,0),(-1,-1),6),("BOTTOMPADDING",(0,0),(-1,-1),6)]))
                story.extend([table,Spacer(1,10)])
                markdown.append("| "+" | ".join(map(str,rows[0]))+" |")
                markdown.append("| "+" | ".join("---" for _ in rows[0])+" |")
                markdown.extend("| "+" | ".join(map(str,row))+" |" for row in rows[1:])
                markdown.append("")
    def footer(canvas,document):
        canvas.setFont("Body",8)
        canvas.setFillColor(colors.HexColor("#536576"))
        canvas.drawString(20*mm,13*mm,f"ЛР{number} · Python Core · 1.0.0")
        canvas.drawRightString(A4[0]-20*mm,13*mm,str(document.page))
    doc=SimpleDocTemplate(str(pdf_dir/f"lab{number}_report.pdf"),pagesize=A4,leftMargin=20*mm,rightMargin=20*mm,topMargin=15*mm,bottomMargin=22*mm,
                          title=f"ЛР{number}. {title}",author="Учебный проект Python Core")
    doc.build(story,onFirstPage=footer,onLaterPages=footer)
    (report_dir/f"lab{number}_report.md").write_text("\n".join(markdown),encoding="utf-8")


def main():
    quality=load("output/lab2/quality.json")
    performance=load("output/lab2/performance.json")
    concurrency=load("output/lab3/performance.json")
    verification=load("output/verification.json")
    release=load("output/lab4/release_check.json")
    pairs=load("output/lab2/pairs.json")
    def score(method,left,right):
        return next(r["result"]["score"] for r in pairs if r["result"]["method"]==method and r["left"]==left and r["right"]==right)
    tests=re.search(r"\d+ passed[^\n]*",verification["stdout"]).group(0)
    build(1,"Приём работ и расширяемые анализаторы",[
        [("h","Цель, траектория и выполненные требования"),
         ("p","Основной вариант Python Core; дополнительно реализован типизированный декоратор измерения времени и загрузка внешнего анализатора через entry points. Пакет использует src-layout, dataclass-модели, Protocol, композицию и явный реестр фабрик."),
         ("p","Схема Submission включает идентификаторы сдачи, студента и задания, timestamp с часовым поясом, text, code и AI-декларацию. Parser явно проверяет JSON, неизвестные и отсутствующие поля, типы, непустые ID и details при used=true. Ошибка содержит code, field и message; исходный объект не изменяется."),
         ("h","Приём и идемпотентность"),
         ("p","Сервис приёма зависит от SubmissionRepository Protocol. In-memory репозиторий хранит неизменный объект и SHA-256 канонического JSON без submission_id. Повтор с равным хешем возвращает duplicate, с другим содержимым - conflict. Исходная запись не перезаписывается; новая версия получает новый ID."),
         ("p","CLI import читает JSONL построчно. Одна неверная строка не останавливает импорт; JSON-отчёт содержит accepted, duplicate, errors с физическими номерами строк и total_stored. Доменный слой не читает stdin и не обращается к HTTP."),
         ("h","Источники и ресурс"),
         ("p","InMemorySubmissionSource и JsonlSubmissionSource реализуют load(). Дополнительно JsonlSubmissionSource.open() предоставляет ленивый итератор в контекстном менеджере. Закрытие файла проверено при досрочном выходе и исключении parser. В ЛР2 отдельный feature_stream обеспечивает ленивые read → validate → features.")],
        [("h","Контракты анализаторов"),
         ("table",[["Анализатор","Результат"],["LengthAnalyzer","Непустые строки text/code, rubric_feedback, score=null"],["TemplateAnalyzer","Точные строки разрешённого шаблона, исходные номера строк, отдельное пояснение разрешённого совпадения"],["AIDeclarationAnalyzer","Проверка непустой декларации при used=true; подключается без изменения сервиса"]]),
         ("p","AnalysisReport содержит analyzer_id, analyzer_version, rubric_feedback, score, similarity и evidence. Центральный сервис вызывает фабрику по ID через реестр, не проверяет конкретный класс. Protocol описывает требуемую форму объекта без обязательного наследования; композиция позволяет передать другой источник или репозиторий."),
         ("h","Углубление и эффект"),
         ("p","Декоратор timed использует ParamSpec/TypeVar и functools.wraps. Он сохраняет имя, docstring и аннотации функции, записывает длительность в переданный sink даже при исключении. Эффект - наблюдаемость без изменения сигнатуры и бизнес-результата; время не включается в score. Внешние анализаторы обнаруживаются по группе submission_system.analyzers."),
         ("h","Команды и проверка"),
         ("p","python -m submission_system.cli data/submissions.jsonl; python -m submission_system.cli data/invalid_submissions.jsonl; python -m submission_system.analyze_cli data/submissions.jsonl data/assignments.json; python -m pytest -q."),
         ("p",f"Фактический результат общего набора проверок: {tests}. Проверены оба источника и три анализатора, типы, timestamp, неизвестное поле, duplicate/conflict, продолжение импорта, неизменность, evidence, отказ plugin и освобождение файла."),
         ("h","Ограничения"),
         ("p","В первой работе хранение in-memory теряет данные при выходе; SQLite добавлена в ЛР3. Типовые аннотации не заменяют runtime-валидацию. Совпадение с шаблоном не является обвинением. Принятый Python никогда не исполняется. Источник требований - методические указания ЛР1; фиксированные примеры - data/*.jsonl.")]
    ])
    qrows=[["Метод / порог","TP / FP / TN / FN","Precision / Recall / F1","Undefined"]]
    for method,info in quality["methods"].items():
        m=info["evaluation"]
        qrows.append([f"{method} / {info['threshold']:.6f}",f"{m['tp']} / {m['fp']} / {m['tn']} / {m['fn']}",f"{m['precision']:.3f} / {m['recall']:.3f} / {m['f1']:.3f}",f"{m['undefined']}/{m['n']} ({m['undefined_rate']:.0%})"])
    prows=[["N","До: сек / MiB","После: сек / MiB","Сравнений"]]
    for n in (100,1000,5000):
        before,after=[next(r for r in performance["medians"] if r["n"]==n and r["optimized"]==flag) for flag in (False,True)]
        prows.append([n,f"{before['wall_seconds']:.4f} / {before['peak_bytes']/2**20:.2f}",f"{after['wall_seconds']:.4f} / {after['peak_bytes']/2**20:.2f}",2*(n-1)])
    build(2,"Анализ сходства и оценка качества",[
        [("h","Постановка и корпус"),
         ("p","Python Core, основной уровень. Реализованы ленивый конвейер и независимый модуль сравнения, token baseline и AST-метод. Сходство описывает признаки исходников; review_required означает необходимость ручного разбора. Метки происхождения не являются вердиктом о плагиате."),
         ("p","Корпус полностью синтетический: 64 сдачи, 64 пары, 8 семейств и 8 пар template_only. В каждом семействе: исходник, точная копия, форматирование, переименование, отдельно сгенерированная формула через sum, общий шаблон, пустой ввод и SyntaxError. Для оценочных переименованных вариантов добавлен guard пустого входа; это зафиксированная производная, проверяющая устойчивость к структурному изменению."),
         ("p","Все сдачи относятся к lab-2 и имеют разные student_id. provenance.json хранит origin, parent, family_id, assignment_id, split и transformation. Независимая формула не получена преобразованием исходной строки; это отдельный синтетический генератор того же вычисления. Семейства объединяют общий генератор/структуру и консервативно остаются внутри одного split."),
         ("p","family-0…3 используются только для настройки, family-4…7 - для оценки: по 32 пары. Проверяются пересечение семейств, ссылки пар, отсутствие дубликатов, совпадение split и assignment. Данные оценки не участвуют в выборе порога. Seed=42. Масштабные записи используются только для нагрузки, а не для качества."),
         ("h","Ленивое чтение и память"),
         ("p","read_validated и feature_stream - генераторы: файл читается по строкам, schema validation предшествует признакам. JSON-ошибка останавливает этот экспериментальный поток с номером строки; CLI приёма ЛР1 продолжает импорт. Полный индекс признаков допустимо сохраняется в памяти и растёт с количеством исходников; константная память не заявляется.")],
        [("h","Два метода и evidence"),
         ("p","Token: tokenize исключает комментарии, NL/NEWLINE, INDENT/DEDENT, ENDMARKER/ENCODING. Полные разрешённые строки учитываются отдельно. Из оставшейся последовательности формируются множества 3-грамм (тип токена, его строка). Jaccard = |A∩B| / |A∪B|. При пустом объединении score=null и insufficient_evidence; один пустой набор и один непустой дают 0."),
         ("p","AST: parse без исполнения, имена нормализуются по первому лексическому появлению идентификатора в исходнике. Сохраняются константы, операторы и структура. Признаки - множества ast.dump расположенных в исходнике поддеревьев, метрика - тот же Jaccard. Координаты не участвуют в ключе признака, но исходные диапазоны сохраняются в evidence."),
         ("p","Разрешённые полные строки заменяются на pass с сохранением номера и отступа: это сохраняет валидность пустого блока. Их токены и непосредственно расположенные на этих строках AST-узлы исключаются; контейнеры могут сохранять структурное место pass. Многострочные шаблоны и шаблоны, меняющие синтаксическую структуру заголовка блока, требуют отдельного правила; текущий фильтр предназначен для самостоятельных строк."),
         ("p","При ошибке токенизации либо AST сохраняется понятная ошибка соответствующего метода и score=null, без скрытого fallback. Токенизируемый, но синтаксически неверный Python может иметь token score. Сравнение допускается только между разными студентами одного задания; self-match и повторные версии одного студента исключены. top-k не включает другие задания."),
         ("p","Evidence содержит до 10 детерминированно выбранных общих признаков и диапазоны исходных строк обеих работ; template positions идут отдельно. Это проверяемые основания, а не полное выравнивание исходников. Ограничения нормализации: не разрешает области видимости, может смешивать встроенные/пользовательские имена и атрибуты, не устанавливает семантическую эквивалентность; сложные импорты и перестановка независимых блоков чувствительны к порядку."),
         ("p","Версия анализатора 2.0; config_hash = SHA-256 версии и упорядоченных шаблонов. Разные конфигурации нельзя сравнить в одном индексе. При добавлении шаблона нужно перестроить признаки; изменение хеша проверяется тестом.")],
        [("h","Настройка и окончательная оценка"),
         ("p","Перебор порогов выполняется по наблюдаемым tune score, включая крайние варианты; максимизируется F1, при равенстве выбирается больший порог. Precision=TP/(TP+FP), recall=TP/(TP+FN), F1 - гармоническое среднее. Метрики ниже рассчитаны на тех же фиксированных 32 оценочных парах обоими методами."),
         ("table",qrows),
         ("p","Неопределённый ответ не создаёт review signal: в приведённой матрице считается отрицательным и одновременно отдельно учитывается как undefined. В каждом методе 8 таких оценочных пар: 4 template-only и 4 SyntaxError. В этих данных их метки отрицательные, поэтому 8 из TN являются отказами от вывода; это важно при интерпретации метрик. Пары с одним пустым набором дают определённый 0."),
         ("h","Разбор ошибок и отказов"),
         ("p",f"1. Ложный сигнал token, f4-0 / f4-4: score={score('token','f4-0','f4-4'):.6f} выше tune-порога. Отдельная формула через sum вычисляет ту же задачу и разделяет имя функции, аргумент и константы; небольшие общие 3-граммы не подтверждают происхождение."),
         ("p",f"2. Пропущенная производная f4-0 / f4-3: token={score('token','f4-0','f4-3'):.6f}, AST={score('ast','f4-0','f4-3'):.6f}. Переименование снижает token score, добавленный guard меняет AST-поддеревья. Подобранный AST-порог 1.0 переобучился на точные структурные копии tune; оценочный recall падает до 2/3."),
         ("p","3. Общий шаблон f4-5 / f5-5: без исключения шаблона оба метода дали бы 1.0 на одинаковом print('ready'). После фильтра score=null, template_only=true и исходные строки показаны отдельно. Это предотвращённая ошибка наивного сравнения; окончательный метод здесь воздерживается, а не доказывает независимость."),
         ("p","4. Некорректный Python f4-7: ошибка AST/токенизации приводит к insufficient_evidence. Такой отказ нельзя трактовать как низкое сходство или автоматически как нарушение. Окончательный корпус мал и преднамеренно учебный; результаты не оценивают реальных студентов.")],
        [("h","Профилирование и оптимизация"),
         ("p","cProfile отдельно профилирует 1000 извлечений признаков без кеша. Главный расход - извлечение и сериализация AST-поддеревьев, дополнительно tokenize и нормализация. Добавлен LRU-кеш до 128 вариантов кода с ключом (точный код, шаблоны, версия). Он сохраняет неизменяемые признаки и позиции, не сохраняет student identity; для каждого результата подставляется исходная Submission."),
         ("p","Также Jaccard вычисляет размер объединения как |A|+|B|-|A∩B| и считает пересечение по меньшему набору без выделения двух множеств. Контрактные проверки подтверждают равенство score, evidence и JSON-отчётов до/после; 300 псевдослучайных пар проверяют симметрию, диапазон и эквивалентность reference-формуле."),
         ("table",prows),
         ("p","Каждая строка таблицы - медиана 3 последовательных запусков с wall clock и tracemalloc peak; исходные 18 повторов находятся в performance.json. Измеряется read/validate + token/AST-индекс + один запрос к N-1 кандидатам каждым методом. Это не время всех N(N-1)/2 пар. cProfile запускается отдельно и не входит в эти замеры."),
         ("p","Нагрузочный корпус повторяет 4 короткие валидные функции, студенты уникальны, cache очищается перед каждым повтором. До: кеш отключён и reference Jaccard; после: кеш и оптимизированный Jaccard. Выигрыш обусловлен повторением кода, не переносится на уникальные программы. Память учитывает Python-аллокации, не полный RSS ОС. Кеш ограничен количеством записей, но не суммарными байтами."),
         ("p",f"Среда: {performance['python'].splitlines()[0]}; {performance['platform']}; {performance['processor']}. Seed={performance['seed']}. Один запрос имеет O(NF), полный перебор O(N²F); индекс O(NF) плюс исходники, глубокие AST-dump могут иметь квадратичный расход по длине кода."),
         ("p","Воспроизведение: python scripts/lab2_experiment.py; python -m pytest -q. Файлы: output/lab2/quality.json, pairs.json, performance.json, profile.txt. Для защиты: изменить allowed_templates в data/lab2/config.json и повторить similarity CLI, затем показать новый config_hash и evidence.")]
    ])
    crows=[["Нагрузка / режим","Медиана, сек","Заданий/сек","Ошибок"]]
    for row in concurrency["medians"]:
        crows.append([row["workload"]+" / "+row["mode"],f"{row['wall_seconds']:.4f}",f"{row['throughput_per_second']:.2f}",row["errors"]])
    build(3,"Конкурентная обработка и состояние системы",[
        [("h","Выбранный вариант и исполнитель"),
         ("p","Python Core, основной уровень. Постановка задания отделена от исполнения. AnalysisJob представлен сохранённой записью со всеми полями: job_id, submission_id, submission_hash, analyzer_id, config_hash, status, attempt_no, correlation_id и timestamps. Синхронный контракт Analyzer сохранён."),
         ("p","JobRunner использует asyncio.Queue с queue_limit и concurrency_limit рабочих корутин. По умолчанию 20 и 3. Sync-анализатор вызывается в отдельном управляемом процессе Python; работа с CPU не блокирует event loop. Выполнение не запускает код сдачи. Все процессы закрываются kill/wait при отмене или тайм-ауте."),
         ("p","Thread pool нельзя безопасно остановить посередине произвольного зависшего sync-вызова. Поэтому итоговый адаптер создаёт отдельный процесс на попытку: накладные расходы выше пула, зато конкретную попытку можно завершить. Сравнение с потоками/процессным пулом вынесено в отдельный воспроизводимый эксперимент."),
         ("p","Переполнение оперативной очереди вызывает QueueFullError и не удаляет исходную сдачу. Durable enqueue хранит backlog в SQLite без запуска; resume наполняет оперативную очередь с backpressure. Отменяется queued-задание и выполняющаяся попытка. CancelledError после сохранения cancelled пробрасывается, остальные результаты сохраняются по политике collect-errors."),
         ("h","Состояния"),
         ("p","queued → running → succeeded / failed / timed_out / cancelled. При временной ошибке running → queued и новая попытка. До старта queued → cancelled. При рестарте running-попытка получает interrupted в истории, job возвращается в queued. Точки восстановления и ограниченные повторы расширены в ЛР4.")],
        [("h","SQLite и транзакционные границы"),
         ("p","Сохраняются submissions, jobs, attempts и reports, а в ЛР4 - decisions. Исходная версия Submission неизменна. Foreign keys включены. Запись канонического отчёта и succeeded выполняются в одной транзакции. Инъекция ошибки после INSERT отчёта демонстрирует rollback: статус остаётся running, отчёта нет."),
         ("p","UNIQUE idempotency_key связывает запрос с submission_hash, analyzer_id и config_hash. Повтор равной нагрузки возвращает тот же job; другая нагрузка - conflict. Failed не перезаписывается: повтор запуска использует новый ключ. UNIQUE reports.job_id исключает второй канонический результат; попытки сохраняются отдельно."),
         ("p","CLI submit, analyze, status и report работают в отдельных процессах. Чтение после закрытия и повторного открытия БД проверено интеграционно. Для данных сдач общий контракт проверяет in-memory и SQLite реализации SubmissionRepository. Контекстный менеджер закрывает соединение."),
         ("h","Проверки"),
         ("p","20 заданий с лимитом 3 проверены двумя способами: управляемый barrier без случайных sleep и реальные дочерние процессы. Проверены переполнение, duplicate/conflict ключа, cancel до старта и во время обработки, timeout, broken plugin, rollback, backup и чтение после рестарта. На выходе не остаются управляемые процессы."),
         ("p",f"Общий набор: {tests}. Код, который при исполнении создал бы marker-файл, анализируется как строка; marker не появляется. Это проверяет отсутствие запуска сдачи, но не превращает доверенный plugin в sandbox."),
         ("h","Команды"),
         ("p","school submit data/submissions.jsonl; school analyze sub-001 --key run-1; school status JOB_ID; school report JOB_ID; school batch --key-prefix batch-1 --concurrency 3 --queue-limit 20; school demo-cancel sub-001 --key cancel-1; python scripts/lab3_benchmark.py.")],
        [("h","Измерения модели конкурентности"),
         ("table",crows),
         ("p","В каждом режиме один фиксированный набор из 20 заданий, 3 запуска, медиана wall time. Throughput=20/time. I/O-модель: задержка 30 мс на запись. CPU-модель: 4 извлечения token+AST для 15 коротких функций на задание, кеш отключён. Время создания и закрытия executor включено. Исходные повторы и checksum: output/lab3/performance.json."),
         ("p","Потоки перекрывают задержки источника, но не дают существенного выигрыша на Python CPU-нагрузке с GIL. Процессы позволяют распределить CPU; цена запуска заметна на коротких заданиях. Итоговый управляемый адаптер использует процессы ради CPU-изоляции event loop и возможности принудительного завершения; таблица описывает executor-эксперимент, не обещает такую же скорость отдельного процесса на каждую попытку."),
         ("p",f"Среда: {concurrency['python'].splitlines()[0]}; {concurrency['platform']}; {concurrency['processor']}. Seed=42; конкурентность появляется только в ЛР3, измерения ЛР2 последовательные."),
         ("h","Границы применимости"),
         ("p","Локальный CLI, один изменяющий владелец SQLite под owner lock. Read-only status/report можно выполнять отдельно. HTTP, сетевой auth и PostgreSQL не входят в выбранную траекторию. Короткие SQLite-операции синхронны; это не реализация высоконагруженной неблокирующей службы. Running-отмена вызывается через владеющий runner; CLI demo-cancel воспроизводит её в одном процессе.")]
    ])
    build(4,"Надёжность сервиса и воспроизводимый релиз",[
        [("h","Траектория и обработка отказов"),
         ("p","Python Core, основной уровень. Постоянные ошибки (невалидный результат, неизвестный анализатор, отказ plugin, отсутствующий reference) не повторяются. Временная недоступность адаптера/подпроцесса повторяется до max_attempts. Timeout - отдельный конечный исход timed_out; отмена - cancelled."),
         ("p","Backoff = min(base × 2^(attempt_no−1) + uniform(0,jitter), 60 секунд), Random(seed=42). В тесте sleeper заменяется управляемой функцией, проверяются интервалы jitter и исчерпание попыток. Fail-until адаптер возвращает transient первые N попыток, broken plugin всегда permanent. Один отказ не портит остальные работы."),
         ("h","Два окна сбоя"),
         ("table",[["Точка","Состояние на диске","Действие рестарта"],["После вычисления, до commit","running; канонического отчёта нет","Историческая попытка interrupted; новая попытка в пределах лимита"],["После commit, до подтверждения","succeeded + единственный отчёт","Повтор вычисления не нужен; возвращается прежний отчёт"]]),
         ("p","CrashInjected моделирует остановку родительского CLI на точных границах, команда завершается кодом 3. Отдельные CLI-процессы выполняют recovery. История не перезаписывается; UNIQUE job_id в reports и проверка равного payload делают повторную запись идемпотентной. Жёсткая потеря питания и аппаратные повреждения БД не имитировались."),
         ("p","Проверки охватывают rollback сохранения, недоступную БД, transient exhaustion, permanent, повторную запись, отсутствие дублирующих отчётов и отсутствие автоматически созданных TeacherDecision. Подробный протокол - output/lab4/demo.json; диагностика - diagnostics.json.")],
        [("h","Наблюдаемость и ручной разбор"),
         ("p","Структурированные JSONL-логи: correlation_id, job_id, attempt_no, status, duration_ms, error_code, analyzer_version. Полный код, входные данные и текст исключения plugin не логируются. До получения ответа версия может быть unknown. Сводка показывает число jobs по статусам, время попыток и количество повторов."),
         ("p","TeacherDecision хранится отдельно от AnalysisReport: decision_id, report_id, teacher_id, outcome, rationale, created_at. Допустимы no_issue, needs_clarification и policy_violation. Для policy_violation обязательна непустая причина, введённая человеком; score её не заполняет. Два решения сохраняются двумя строками истории."),
         ("p","Демо: синтетический студент отправляет сдачу и AI-декларацию; TemplateAnalyzer сохраняет основания; преподаватель запрашивает пояснение и затем сохраняет no_issue; отчёт доступен после перезапуска CLI. В автоматическом демо решения учебные, это не реальная оценка студента. Доступ соответствует доверенному локальному пользователю ОС, а не многопользовательской онлайн-школе."),
         ("h","Plugin и релиз"),
         ("p","Wheel 1.0.0 не имеет внешних runtime-зависимостей; Python >=3.11. Пример nonempty поставляется отдельным пакетом через entry points, контракт и установленный запуск проверены. API plugin описан в docs/plugins.md; SQLite-схема и статусы - docs/architecture.md. Backup/restore используют sqlite3.Connection.backup, restore требует новый путь."),
         ("p",f"Фактическая чистая установка: status={release['status']}; {release['duration_seconds']:.2f} с. Установлены wheel приложения и внешний plugin без сети; PYTHONPATH удалён; запуск из временной папки подтвердил импорт из site-packages, успешный анализ и сохранение решения. Протокол с командами: output/lab4/release_check.json."),
         ("p",f"Общий набор тестов: {tests}. GitHub Actions настроен для Windows/Linux и Python 3.11/3.12; удалённые результаты CI до загрузки не заявляются.")],
        [("h","Воспроизведение и комплект"),
         ("p","python -m pytest -q; python scripts/demo.py; python -m pip wheel . --no-deps --wheel-dir dist; python -m pip wheel examples/extra_analyzer --no-deps --wheel-dir dist; python scripts/release_check.py. Для отчётов опционально нужен reportlab: python scripts/build_reports.py."),
         ("p","В комплект входят src, tests, data, config, examples, scripts, docs, reports, PDF-отчёты, артефакты экспериментов, AI_USAGE.md и конфигурация CI. Виртуальные окружения, локальные БД и логи исключены. Коммиты подготовки датированы фактическим временем; учебная история по неделям не имитируется."),
         ("h","Независимая проверка и ограничения"),
         ("p","Реальный запуск другим студентом или преподавателем ещё не выполнен: требуется внешний участник. docs/independent_review.md содержит проверяемые команды и место для фактического результата. Автоматический smoke test не выдаётся за независимую проверку человека."),
         ("p","Масштаб: учебный корпус 64 сдачи и нагрузка до 5000 записей; качество только на 32 held-out парах. Нет сетевой аутентификации, распределённых workers, multi-tenant изоляции и безопасной песочницы исполнения кода. Анализаторы разбирают код как данные; установленные plugin считаются доверенными. SQLite-владелец единственный. Реальный model provider, MLflow и HTTP не требуются траекторией Core и не включены."),
         ("p","Сходство не доказывает происхождение, ИИ-авторство или нарушение. Небольшой синтетический корпус не поддерживает выводов о точности на реальных студентах. Необходимы ручной разбор, контекст задания и объяснение студента; учебный прототип не называется production-системой."),
         ("h","Демонстрация на защите"),
         ("p","За 10–15 минут показать импорт → анализ → отчёт → решение; затем cancel, crash/recovery и перечитывание отчёта. Объяснить границу транзакции и причину выбора процессов. Добавить строку разрешённого шаблона, показать новый config_hash и существующие номера evidence. План и команды сохранены в docs/defense.md.")]
    ])
    print("Built four Markdown reports and four PDFs.")


if __name__=="__main__":
    main()
