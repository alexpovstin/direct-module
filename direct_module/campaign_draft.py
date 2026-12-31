"""Offline-only validation and deterministic preview of an #14 campaign package.

This module deliberately has no API client, database, token handling, or send command.
"""

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from pydantic.types import StringConstraints

Channel = Literal["search", "network"]
Key = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,47}$")]
Id = Annotated[int, Field(gt=0, lt=2**63)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Keyword = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4096)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=56)]
AdText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=81)]
Url = Annotated[str, StringConstraints(min_length=1, max_length=800)]

# Gross RUB kopecks. Scope of the owner's approved synthetic pilot, not a generic budget policy.
PILOT_LIMITS = {"search": 800_000, "network": 1_200_000}
API_BASE = "https://api.direct.yandex.com/json/v501/"
MAX_PACKAGE_BYTES = 500_000


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class AdDraft(StrictInput):
    ad_id: Key
    creative_id: Key
    landing_id: Key
    landing_url: Url
    title: Title
    text: AdText
    image_asset_id: Key | None = None

    @field_validator("title", "text")
    @classmethod
    def single_line(cls, value: str, info) -> str:
        limit = 22 if info.field_name == "title" else 23
        if any(not c.isprintable() for c in value) or "#" in value:
            raise ValueError("unsupported formatting in ad copy")
        if any(len(word) > limit for word in value.split()):
            raise ValueError(f"word exceeds the conservative limit of {limit} characters")
        return value

    @field_validator("landing_url")
    @classmethod
    def static_https(cls, value: str) -> str:
        try:
            parsed = urlsplit(value)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.netloc != parsed.hostname
                or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", parsed.hostname)
                or not parsed.path.startswith("/")
                or "//" in parsed.path
                or not re.fullmatch(r"/[a-z0-9/_-]*", parsed.path)
                or parsed.query
                or parsed.fragment
                or "?" in value
                or "#" in value
                or any(not c.isprintable() or c.isspace() for c in value)
            ):
                raise ValueError("a static HTTPS landing URL without query/fragment is required")
        except (ValueError, UnicodeError) as exc:
            raise ValueError(
                "a static HTTPS landing URL without query/fragment is required"
            ) from exc
        return value


class GroupDraft(StrictInput):
    group_id: Key
    name: Name
    region_ids: list[Id] = Field(min_length=1, max_length=20)
    keywords: list[Keyword] = Field(min_length=1, max_length=30)
    ads: list[AdDraft] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def validate_group(self):
        if len(set(self.region_ids)) != len(self.region_ids):
            raise ValueError("duplicate region IDs")
        normalized = [" ".join(keyword.casefold().split()) for keyword in self.keywords]
        if len(set(normalized)) != len(normalized):
            raise ValueError("duplicate keywords in the group")
        # Conservative subset of Direct keyword syntax: no operators, only normal phrases.
        # Seven total words is stricter than Yandex's seven non-stop/non-negative words.
        for keyword in self.keywords:
            words = keyword.split()
            if (
                len(words) > 7
                or any(len(word) > 35 or not re.fullmatch(r"[\w-]+", word) for word in words)
                or keyword.startswith("-")
                or any(word.startswith("-") for word in words)
                or any(not c.isprintable() for c in keyword)
            ):
                raise ValueError(
                    "only ordinary phrases up to 7 words / 35 chars per word are supported"
                )
        if any(not c.isprintable() for c in self.name):
            raise ValueError("unsupported formatting in group name")
        return self


class CampaignDraft(StrictInput):
    campaign_id: Key
    name: Name
    channel: Channel
    weekly_budget_gross_kopecks: Id
    groups: list[GroupDraft] = Field(min_length=1, max_length=8)

    @field_validator("name")
    @classmethod
    def single_line_name(cls, value: str) -> str:
        if any(not c.isprintable() for c in value):
            raise ValueError("unsupported formatting in campaign name")
        return value


class CampaignPackage(StrictInput):
    schema_version: Annotated[int, Field(ge=1, le=1)]
    package_id: Key
    mode: Literal["preview_only"]
    organization_id: Id
    account_id: Id
    currency: Literal["RUB"]
    vat_basis: Literal["included"]
    start_date: date
    campaigns: list[CampaignDraft] = Field(min_length=2, max_length=2)

    @model_validator(mode="after")
    def validate_package(self):
        limits = {c.channel: c.weekly_budget_gross_kopecks for c in self.campaigns}
        if limits != PILOT_LIMITS:
            raise ValueError("pilot requires Search 8000 RUB and Network 12000 RUB incl. VAT")
        seen: dict[str, set[str]] = {k: set() for k in ("campaign", "group", "ad", "creative")}

        def register(kind: str, value: str) -> None:
            if value in seen[kind]:
                raise ValueError(f"duplicate {kind} ID")
            seen[kind].add(value)

        landings: dict[str, str] = {}
        landing_urls: dict[str, str] = {}
        for campaign in self.campaigns:
            register("campaign", campaign.campaign_id)
            for group in campaign.groups:
                register("group", group.group_id)
                for ad in group.ads:
                    register("ad", ad.ad_id)
                    register("creative", ad.creative_id)
                    if landings.setdefault(ad.landing_id, ad.landing_url) != ad.landing_url:
                        raise ValueError("landing ID maps to different URLs")
                    if landing_urls.setdefault(ad.landing_url, ad.landing_id) != ad.landing_id:
                        raise ValueError("landing URL maps to different IDs")
                    if campaign.channel == "network" and not ad.image_asset_id:
                        raise ValueError("network creative requires an image asset reference")
        return self


class ExistingCampaign(StrictInput):
    Id: Id
    Name: Name
    Type: Literal["UNIFIED_CAMPAIGN"]
    Status: Literal["DRAFT", "ACCEPTED", "MODERATION", "REJECTED"]
    State: Literal["OFF", "ON", "SUSPENDED", "ENDED"]


class SingleSearchPackage(CampaignPackage):
    """Separate, narrowly approved v2 contract; v1 remains exactly two campaigns."""

    schema_version: Literal[2]
    mode: Literal["single_search_draft_review"]
    campaigns: list[CampaignDraft] = Field(min_length=1, max_length=1)
    existing_campaigns: list[ExistingCampaign] = Field(min_length=3, max_length=3)
    accept_dynamic_places: Literal[True]
    capture_review_sha256: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]

    @model_validator(mode="after")
    def validate_package(self):
        campaign = self.campaigns[0]
        if (campaign.channel != "search" or campaign.weekly_budget_gross_kopecks != 120_000
                or len(campaign.groups) != 1):
            raise ValueError("single Search requires one campaign/group and 1200 RUB incl. VAT")
        group = campaign.groups[0]
        if (group.region_ids != [172] or len(group.keywords) != 8 or len(group.ads) != 1
                or group.ads[0].image_asset_id is not None):
            raise ValueError("single Search requires Ufa, eight keywords, one text-only ResponsiveAd")
        existing = self.existing_campaigns
        if len({c.Id for c in existing}) != 3 or len({c.Name.casefold() for c in existing}) != 3:
            raise ValueError("three distinct reviewed existing campaign IDs and names required")
        if campaign.name.casefold() in {c.Name.casefold() for c in existing}:
            raise ValueError("duplicate campaign name")
        return self


def load_single_package(raw: bytes) -> SingleSearchPackage:
    if len(raw) > MAX_PACKAGE_BYTES:
        raise DraftRejected("package exceeds size limit")
    try:
        json.loads(raw, object_pairs_hook=_reject_duplicate_json_keys)
        return SingleSearchPackage.model_validate_json(raw)
    except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
        raise DraftRejected("malformed JSON package") from exc


@dataclass(frozen=True)
class PreviewPolicy:
    """Independent local operator inputs; not supplied by an imported package."""

    organization_id: int
    account_id: int
    region_ids: frozenset[int]
    landing_host: str
    vat_bps: int
    as_of: date


class DraftRejected(ValueError):
    pass


def _reject_duplicate_json_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DraftRejected("duplicate JSON field")
        result[key] = value
    return result


def load_package(raw: bytes) -> CampaignPackage:
    if len(raw) > MAX_PACKAGE_BYTES:
        raise DraftRejected("package exceeds size limit")
    try:
        # Pydantic accepts duplicate JSON keys; reject ambiguity before typed parsing.
        json.loads(raw, object_pairs_hook=_reject_duplicate_json_keys)
        return CampaignPackage.model_validate_json(raw)
    except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
        raise DraftRejected("malformed JSON package") from exc


def validate_policy(package: CampaignPackage, policy: PreviewPolicy) -> None:
    if (package.organization_id, package.account_id) != (policy.organization_id, policy.account_id):
        raise DraftRejected("organization or account is not the selected local target")
    if type(policy.vat_bps) is not int or not 0 <= policy.vat_bps <= 10_000:
        raise DraftRejected("confirm a VAT rate in basis points (0..10000)")
    if not policy.region_ids or any(type(r) is not int or r <= 0 for r in policy.region_ids):
        raise DraftRejected("select a nonempty allowlist of positive region IDs")
    if package.start_date < policy.as_of:
        raise DraftRejected("campaign start date is earlier than the preview date")
    for campaign in package.campaigns:
        for group in campaign.groups:
            if not set(group.region_ids) <= policy.region_ids:
                raise DraftRejected("group contains a region outside the selected allowlist")
            for ad in group.ads:
                if urlsplit(ad.landing_url).hostname != policy.landing_host:
                    raise DraftRejected("landing host differs from the selected host")


def _canonical(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _net_micros(gross_kopecks: int, vat_bps: int) -> int:
    # Strategy settings are net VAT; round down to a kopeck so the gross total cannot exceed cap.
    return (gross_kopecks * 10_000 // (10_000 + vat_bps)) * 10_000


def _reference(kind: str, key: str) -> dict:
    # Not a real API ID/hash; the nested object intentionally cannot be sent as that field.
    return {"$unresolved": f"{kind}:{key}"}


def _strategy(channel: Channel, amount: int) -> dict:
    active = {
        "BiddingStrategyType": "WB_MAXIMUM_CLICKS",
        "WbMaximumClicks": {"WeeklySpendLimit": amount},
    }
    inactive = {"BiddingStrategyType": "SERVING_OFF"}
    search = {
        **(active if channel == "search" else inactive),
        "PlacementTypes": {
            "SearchResults": "YES" if channel == "search" else "NO",
            "ProductGallery": "NO",
            "Maps": "NO",
            "SearchOrganizationList": "NO",
        },
    }
    network = {
        **(active if channel == "network" else inactive),
        "PlacementTypes": {"Network": "YES" if channel == "network" else "NO", "Maps": "NO"},
    }
    return {"Search": search, "Network": network}


def _tracked_url(campaign: CampaignDraft, group: GroupDraft, ad: AdDraft) -> str:
    parts = urlsplit(ad.landing_url)
    utm = urlencode(
        {
            "utm_source": "yandex",
            "utm_medium": "cpc",
            "utm_campaign": campaign.campaign_id,
            "utm_content": f"{group.group_id}.{ad.creative_id}",
            "utm_term": "{keyword}",
        },
        safe="{}",
    )
    url = urlunsplit((parts.scheme, parts.netloc, parts.path, utm, ""))
    if len(url) > 1024:
        raise DraftRejected("tracked URL exceeds the Direct limit")
    return url


def preview(package: CampaignPackage, policy: PreviewPolicy) -> dict:
    validate_policy(package, policy)
    package_hash = hashlib.sha256(_canonical(package.model_dump(mode="json"))).hexdigest()
    operations = []
    budgets = []

    def add(service: str, key: str, field: str, item: dict, dependencies: list[str] | None = None):
        operations.append(
            {
                "key": key,
                "service": service,
                "endpoint": API_BASE + service,
                "method": "add",
                "dependencies": dependencies or [],
                "body_template": {"method": "add", "params": {field: [item]}},
                "sendable": False,
            }
        )

    for campaign in package.campaigns:
        ck = f"campaign:{campaign.campaign_id}"
        micros = _net_micros(campaign.weekly_budget_gross_kopecks, policy.vat_bps)
        budgets.append(
            {
                "channel": campaign.channel,
                "gross_kopecks": campaign.weekly_budget_gross_kopecks,
                "net_microunits": micros,
            }
        )
        add(
            "campaigns",
            ck,
            "Campaigns",
            {
                "Name": campaign.name,
                "StartDate": package.start_date.isoformat(),
                "TimeZone": "Asia/Yekaterinburg",
                "UnifiedCampaign": {"BiddingStrategy": _strategy(campaign.channel, micros)},
            },
        )
        for group in campaign.groups:
            gk = f"group:{group.group_id}"
            add(
                "adgroups",
                gk,
                "AdGroups",
                {
                    "Name": group.name,
                    "CampaignId": _reference("campaign", campaign.campaign_id),
                    "RegionIds": group.region_ids,
                    "UnifiedAdGroup": {"OfferRetargeting": "NO"},
                },
                [ck],
            )
            for i, keyword in enumerate(group.keywords, 1):
                add(
                    "keywords",
                    f"keyword:{group.group_id}:{i}",
                    "Keywords",
                    {"Keyword": keyword, "AdGroupId": _reference("group", group.group_id)},
                    [gk],
                )
            for ad in group.ads:
                item = {
                    "Title": ad.title,
                    "Text": ad.text,
                    "Href": _tracked_url(campaign, group, ad),
                    "Mobile": "NO",
                }
                dependencies = [gk]
                if ad.image_asset_id:
                    item["AdImageHash"] = _reference("image_asset", ad.image_asset_id)
                    dependencies.append(f"image_asset:{ad.image_asset_id}")
                add(
                    "ads",
                    f"ad:{ad.ad_id}",
                    "Ads",
                    {"AdGroupId": _reference("group", group.group_id), "TextAd": item},
                    dependencies,
                )
                operations[-1]["landing_id"] = ad.landing_id
                operations[-1]["creative_id"] = ad.creative_id
    result = {
        "plan_schema_version": 1,
        "mode": "preview_only",
        "remote_calls": 0,
        "executable": False,
        "package_id": package.package_id,
        "package_sha256": package_hash,
        "target": {
            "organization_id": policy.organization_id,
            "account_id": policy.account_id,
            "allowed_region_ids": sorted(policy.region_ids),
            "landing_host": policy.landing_host,
        },
        "currency": "RUB",
        "vat_bps": policy.vat_bps,
        "budgets": budgets,
        "operations": operations,
        "not_verified": [
            "account write access and account binding",
            "currency/VAT and minimum budget",
            "region IDs, time zone and precise geography",
            "Metrica goals and landing availability",
            "image upload and resulting hashes",
            "API acceptance, required autotargeting and moderation",
            "start time, exact placements and dynamic UTM substitution",
        ],
        "no_launch": "No request was sent. No remote IDs exist. No import journal/remote deduplication.",
    }
    # Bind the actual operation templates and independent policy, not only the imported input.
    result["plan_sha256"] = hashlib.sha256(_canonical(result)).hexdigest()
    return result


def review_text(package: CampaignPackage, result: dict) -> str:
    lines = ["ПРЕДПРОСМОТР: только план, не отправка", f"Пакет: {package.package_id}"]
    for campaign, budget in zip(package.campaigns, result["budgets"], strict=True):
        channel = "Поиск" if campaign.channel == "search" else "РСЯ"
        gross_rubles = budget["gross_kopecks"] // 100
        net_kopecks = budget["net_microunits"] // 10_000
        lines.append(
            f"{channel}: {gross_rubles} руб. с НДС; без НДС {net_kopecks // 100}.{net_kopecks % 100:02d} руб."
        )
        for group in campaign.groups:
            lines.append(f"  {group.name}: {len(group.keywords)} фраз, {len(group.ads)} объявлений")
            for ad in group.ads:
                lines.append(f"    {ad.title} -> {ad.landing_url}")
    lines.extend(
        [
            f"Операций в плане: {len(result['operations'])}",
            f"Контрольный SHA-256: {result['plan_sha256']}",
            "API: вызовов 0. Не создано кампаний, не пройдена модерация, расходы 0.",
            "Права, точные регионы, время запуска, НДС, Метрика и изображения ещё не проверены.",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Проверить черновой пакет кампаний без связи с Яндексом"
    )
    parser.add_argument("package", type=Path)
    parser.add_argument("--organization-id", required=True, type=int)
    parser.add_argument("--account-id", required=True, type=int)
    parser.add_argument("--region-id", action="append", required=True, type=int)
    parser.add_argument("--landing-host", required=True)
    parser.add_argument(
        "--vat-bps", required=True, type=int, help="Ставка НДС в базисных пунктах: 2200 = 22%"
    )
    parser.add_argument(
        "--summary", action="store_true", help="Краткий человекочитаемый отчёт вместо JSON"
    )
    args = parser.parse_args(argv)
    try:
        with args.package.open("rb") as handle:
            raw = handle.read(MAX_PACKAGE_BYTES + 1)
        package = load_package(raw)
        policy = PreviewPolicy(
            args.organization_id,
            args.account_id,
            frozenset(args.region_id),
            args.landing_host,
            args.vat_bps,
            datetime.now(ZoneInfo("Europe/Moscow")).date(),
        )
        result = preview(package, policy)
    except ValidationError as exc:
        # Never output the input values (e.g. accidentally supplied credentials).
        print(
            json.dumps(
                {
                    "status": "rejected",
                    "errors": [
                        {"type": e["type"], "message": e["msg"]}
                        for e in exc.errors(include_input=False, include_context=False)
                    ],
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2
    except (DraftRejected, OSError) as exc:
        message = str(exc) if isinstance(exc, DraftRejected) else "cannot read package"
        print(
            json.dumps({"status": "rejected", "error": message}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2
    if args.summary:
        # Portable Cyrillic output, with escapes only for characters the terminal cannot display.
        text = review_text(package, result)
        encoding = sys.stdout.encoding or "utf-8"
        print(text.encode(encoding, errors="backslashreplace").decode(encoding))
    else:
        # JSON-compatible strings; ASCII escaping is portable on legacy Windows terminals.
        print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
