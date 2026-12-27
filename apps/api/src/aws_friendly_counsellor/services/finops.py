"""Portable FinOps v1. Money travels as decimal strings, never binary floats."""
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCALE = 10**12
Money = Annotated[str, Field(pattern=r"^-?[0-9]{1,18}(\.[0-9]{1,12})?$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Cost(Strict):
    date: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    service: str = Field(min_length=1, max_length=256)
    currency: str = Field(pattern="^[A-Z]{3}$")
    amount: Money
    estimated: bool = False

    @field_validator("date")
    @classmethod
    def calendar_day(cls, value):
        date.fromisoformat(value)
        return value

    @field_validator("service")
    @classmethod
    def service_name(cls, value):
        if not value.strip() or value != value.strip() or any(ord(c) < 32 for c in value):
            raise ValueError("invalid service label")
        return value


class Batch(Strict):
    version: Literal["awsfc.cost.v1"]
    rows: list[Cost] = Field(min_length=1, max_length=10000)


class Finding(Strict):
    date: str
    service: str
    amount: str
    prior_seven_total: str


class Summary(Strict):
    currency: str
    estimated: bool
    net: str
    credits: str
    charges: str
    services: dict[str, str]
    forecast_month: str
    projection: str | None
    anomalies: list[Finding]


class Report(Strict):
    version: Literal["awsfc.report.v1"] = "awsfc.report.v1"
    groups: list[Summary]


def units(amount):
    whole, _, frac = amount.lstrip("-").partition(".")
    return (int(whole) * SCALE + int(frac.ljust(12, "0"))) * (-1 if amount.startswith("-") else 1)


def money(n):
    whole, fraction = divmod(abs(n), SCALE)
    return ("-" if n < 0 else "") + f"{whole}.{fraction:012d}".rstrip("0").rstrip(".")


def summarize(rows):
    groups = {}
    for row in rows:
        key = (row.currency, row.estimated)
        services, days, series, gross = groups.setdefault(
            key, (defaultdict(int), defaultdict(int), defaultdict(int), [0, 0]))
        amount = units(row.amount)
        services[row.service] += amount
        days[row.date] += amount
        series[row.service, row.date] += amount
        gross[int(amount < 0)] += amount
    output = []
    for (currency, estimated), (services, days, series, gross) in sorted(groups.items()):
        total = sum(gross)
        if sum(services.values()) != total or sum(days.values()) != total:
            raise RuntimeError("cost reconciliation failed")
        last = date.fromisoformat(max(days))
        month = last.isoformat()[:7]
        values = [v for k, v in days.items() if k.startswith(month)]
        projection = None
        if not estimated and len(values) == last.day:
            numerator = sum(values) * monthrange(last.year, last.month)[1]
            projection = money((abs(numerator) * 2 + last.day) // (2 * last.day)
                               * (-1 if numerator < 0 else 1))
        findings = []
        for (service, stamp), value in sorted(series.items(), key=lambda item: item[0][::-1]):
            day = date.fromisoformat(stamp)
            if day.toordinal() <= 7:
                continue
            prior = [series.get((service, (day - timedelta(days=i)).isoformat())) for i in range(1, 8)]
            if None not in prior and sum(prior) > 0 and value * 7 > 2 * sum(prior):
                findings.append(Finding(service=service, date=stamp, amount=money(value),
                                        prior_seven_total=money(sum(prior))))
        output.append(Summary(currency=currency, estimated=estimated, net=money(total),
                              charges=money(gross[0]), credits=money(gross[1]),
                              services={k: money(v) for k, v in sorted(services.items())},
                              forecast_month=month, projection=projection, anomalies=findings))
    return Report(groups=output)
