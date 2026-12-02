"""
ЛР10. Інструмент роботи з Amazon CloudWatch у LocalStack.

  python cw.py check            — перевірити доступ до CloudWatch API, список метрик
  python cw.py alarms           — створити CloudWatch Alarm-и (PutMetricAlarm)
  python cw.py chaos F D        — задати частку помилок F і затримку D мс на всіх екземплярах
  python cw.py stats [хв]       — GetMetricStatistics + GetMetricData: запити, частка помилок, середній час
  python cw.py state            — стан Alarm-ів та історія переходів
  python cw.py graphs [хв]      — графіки у /out (PNG)
"""
import json
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

import boto3

EP = "http://localstack:4566"
NS = "Pipay/Catalog"
SERVICE = [{"Name": "Service", "Value": "catalog"}]
INSTANCES = ["app1", "app2", "app3"]
PERIOD = 60

cw = boto3.client("cloudwatch", endpoint_url=EP, region_name="us-east-1",
                  aws_access_key_id="test", aws_secret_access_key="test")

ALARMS = [
    # Частку помилок (ErrorCount / RequestCount) рахуємо в stats і на графіках:
    # alarm з метричною математикою LocalStack створює, але не оцінює (лишається INSUFFICIENT_DATA)
    # кількість помилок > 20 за хвилину (проста метрика)
    dict(AlarmName="catalog-errors-count", Threshold=20, ComparisonOperator="GreaterThanThreshold",
         AlarmDescription="Більше 20 помилок 5xx за хвилину",
         Namespace=NS, MetricName="ErrorCount", Dimensions=SERVICE, Statistic="Sum", Period=PERIOD, Unit="Count"),
    # середній час відповіді > 200 мс
    dict(AlarmName="catalog-high-latency", Threshold=200, ComparisonOperator="GreaterThanThreshold",
         AlarmDescription="Середній час відповіді перевищує 200 мс",
         Namespace=NS, MetricName="Latency", Dimensions=SERVICE, Statistic="Average", Period=PERIOD,
         Unit="Milliseconds"),
]


def now():
    return datetime.now(timezone.utc)


def cmd_check():
    print("CloudWatch endpoint:", EP)
    metrics = cw.list_metrics(Namespace=NS)["Metrics"]
    print(f"Метрик у namespace {NS}: {len(metrics)}")
    for m in sorted(metrics, key=lambda m: (m["MetricName"], str(m["Dimensions"]))):
        dims = ", ".join(f"{d['Name']}={d['Value']}" for d in m["Dimensions"])
        print(f"  {m['MetricName']:<13} {dims}")


def cmd_alarms():
    try:
        cw.delete_alarms(AlarmNames=["catalog-high-error-rate"])
    except Exception:  # noqa: BLE001
        pass
    for a in ALARMS:
        try:
            cw.put_metric_alarm(EvaluationPeriods=1, DatapointsToAlarm=1, TreatMissingData="notBreaching",
                                ActionsEnabled=False, **a)
            print("створено:", a["AlarmName"], "поріг", a["Threshold"])
        except Exception as e:  # noqa: BLE001
            print("НЕ створено:", a["AlarmName"], "-", str(e)[:150])
    cmd_state(history=False)


def cmd_chaos(fail, delay):
    for inst in INSTANCES:
        url = f"http://{inst}:8000/chaos?fail={fail}&delay={delay}"
        req = urllib.request.Request(url, method="POST")
        print(inst, urllib.request.urlopen(req, timeout=5).read().decode())


def series(minutes):
    """GetMetricStatistics: значення за кожну хвилину."""
    start, end = now() - timedelta(minutes=minutes), now()
    def get(name, stats, dims=SERVICE):
        r = cw.get_metric_statistics(Namespace=NS, MetricName=name, Dimensions=dims, StartTime=start,
                                     EndTime=end, Period=PERIOD, Statistics=stats)
        return {p["Timestamp"]: p for p in r["Datapoints"]}
    req, err, lat = get("RequestCount", ["Sum"]), get("ErrorCount", ["Sum"]), get("Latency", ["Average", "Maximum"])
    rows = []
    for ts in sorted(req):
        n = req[ts]["Sum"]
        e = err.get(ts, {}).get("Sum", 0)
        rows.append(dict(ts=ts, req=n, rps=n / PERIOD, err=e, rate=(e / n) if n else 0,
                         avg=lat.get(ts, {}).get("Average"), max=lat.get(ts, {}).get("Maximum")))
    return rows


def cmd_stats(minutes=15):
    rows = series(minutes)
    print(f"GetMetricStatistics, період {PERIOD} с, останні {minutes} хв:")
    print(f"{'час (UTC)':<9} {'запитів':>8} {'зап/с':>6} {'помилок':>8} {'частка 5xx':>10} {'сер. мс':>8} {'макс. мс':>9}")
    for r in rows:
        avg = f"{r['avg']:.1f}" if r["avg"] is not None else "-"
        mx = f"{r['max']:.1f}" if r["max"] is not None else "-"
        print(f"{r['ts']:%H:%M:%S} {r['req']:>8.0f} {r['rps']:>6.1f} {r['err']:>8.0f} {r['rate']:>10.1%} {avg:>8} {mx:>9}")
    tot = sum(r["req"] for r in rows); terr = sum(r["err"] for r in rows)
    lat = [r["avg"] * r["req"] for r in rows if r["avg"] is not None]
    if tot:
        print(f"\nРазом за інтервал: запитів {tot:.0f}, помилок {terr:.0f} ({terr / tot:.1%}), "
              f"середній час {sum(lat) / tot:.1f} мс")

    # GetMetricData: розподіл запитів між екземплярами за той самий інтервал
    queries = [{"Id": f"q{i}", "Label": inst, "MetricStat": {"Metric": {
        "Namespace": NS, "MetricName": "RequestCount",
        "Dimensions": SERVICE + [{"Name": "Instance", "Value": inst}]}, "Period": minutes * 60, "Stat": "Sum"}}
        for i, inst in enumerate(INSTANCES)]
    res = cw.get_metric_data(MetricDataQueries=queries, StartTime=now() - timedelta(minutes=minutes), EndTime=now())
    print("\nGetMetricData — запитів за екземплярами:")
    for r in res["MetricDataResults"]:
        print(f"  {r['Label']}: {sum(r['Values']):.0f}")


def cmd_state(history=True):
    print("\nСтан CloudWatch Alarm-ів:")
    for a in cw.describe_alarms()["MetricAlarms"]:
        print(f"  {a['AlarmName']:<26} {a['StateValue']:<18} поріг {a['Threshold']}  ({a['StateReason'][:90]})")
    if history:
        print("\nІсторія переходів:")
        h = cw.describe_alarm_history(HistoryItemType="StateUpdate", MaxRecords=20)["AlarmHistoryItems"]
        for i in sorted(h, key=lambda x: x["Timestamp"]):
            print(f"  {i['Timestamp']:%H:%M:%S}  {i['AlarmName']:<26} {i['HistorySummary']}")


def cmd_graphs(minutes=30):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rows = series(minutes)
    if not rows:
        print("немає даних"); return
    t = [r["ts"].astimezone() for r in rows]
    fig, ax = plt.subplots(3, 1, figsize=(11, 10), sharex=True)
    ax[0].plot(t, [r["rps"] for r in rows], marker="o"); ax[0].set_title("Запитів за секунду (RequestCount / 60)")
    ax[1].plot(t, [r["rate"] * 100 for r in rows], marker="o", color="tab:red")
    
    ax[1].set_title("Частка помилок 5xx, %")
    ax[2].plot(t, [r["avg"] or 0 for r in rows], marker="o", color="tab:orange", label="середній")
    ax[2].plot(t, [r["max"] or 0 for r in rows], marker=".", color="tab:brown", alpha=.5, label="максимальний")
    ax[2].axhline(200, ls="--", color="gray", label="поріг Alarm 200 мс"); ax[2].legend()
    ax[2].set_title("Час відповіді, мс")
    for a in ax:
        a.grid(alpha=.3)
    fig.suptitle("Amazon CloudWatch (LocalStack): метрики застосунку catalog")
    fig.tight_layout()
    fig.savefig("/out/metrics.png", dpi=110)
    print("збережено out/metrics.png")


if __name__ == "__main__":
    c, *a = sys.argv[1:] or ["check"]
    {"check": cmd_check, "alarms": cmd_alarms, "stats": lambda: cmd_stats(int(a[0]) if a else 15),
     "chaos": lambda: cmd_chaos(*(a or ["0", "0"])), "state": cmd_state,
     "graphs": lambda: cmd_graphs(int(a[0]) if a else 30)}[c]()
