"""Sequential, thread and process measurements on identical fixed workloads."""
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import statistics
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from submission_system.features import extract
from submission_system.models import Submission,AIDeclaration


def io_task(number: int) -> int:
    time.sleep(0.03)
    return number


def cpu_task(number: int) -> int:
    code="\n".join(f"def f{i}(xs):\n    result = {i}\n    for value in xs:\n        result += value * {i+1}\n    return result\n" for i in range(15))
    submission=Submission(str(number),str(number),"bench",datetime(2000,1,1,tzinfo=timezone.utc),"",code,AIDeclaration(False,""))
    checksum=0
    for _ in range(4):
        features=extract(submission,use_cache=False)
        checksum+=len(features.tokens)+len(features.ast_nodes)
    return checksum


def main() -> None:
    rows=[]
    for workload,task,modes in (("delayed_source",io_task,("sequential","threads")),
                              ("cpu_token_ast",cpu_task,("sequential","threads","processes"))):
        for mode in modes:
            for repeat in range(3):
                start=time.perf_counter()
                if mode=="sequential":
                    result=[task(i) for i in range(20)]
                else:
                    executor=ThreadPoolExecutor if mode=="threads" else ProcessPoolExecutor
                    with executor(max_workers=3) as pool:
                        result=list(pool.map(task,range(20)))
                duration=time.perf_counter()-start
                rows.append({"workload":workload,"mode":mode,"repeat":repeat,"wall_seconds":duration,
                             "throughput_per_second":20/duration,"errors":0,"n":20,"workers":1 if mode=="sequential" else 3,"checksum":sum(result)})
    medians=[]
    for workload,mode in sorted({(r["workload"],r["mode"]) for r in rows}):
        runs=[r for r in rows if r["workload"]==workload and r["mode"]==mode]
        duration=statistics.median(r["wall_seconds"] for r in runs)
        medians.append({"workload":workload,"mode":mode,"wall_seconds":duration,"throughput_per_second":20/duration,"errors":0})
    output={"python":sys.version,"platform":platform.platform(),"processor":platform.processor(),"seed":42,
            "description":"20 fixed tasks; 3 repetitions; includes executor startup/shutdown; CPU cache disabled; synthetic I/O 30 ms per record",
            "runs":rows,"medians":medians}
    destination=ROOT/"output/lab3"
    destination.mkdir(parents=True,exist_ok=True)
    (destination/"performance.json").write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(medians,indent=2))


if __name__=="__main__":
    main()
