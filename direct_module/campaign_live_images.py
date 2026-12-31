"""Separately approved, reviewed PNG upload for inactive draft workflow only."""

import argparse
import base64
import hashlib
import json
import re
import sqlite3
import struct
import sys
import zlib
from contextlib import closing
from pathlib import Path

from .campaign_draft import API_BASE, DraftRejected, _canonical, _reject_duplicate_json_keys
from .campaign_live_draft import DraftApi, local_api, require
from .errors import ModuleError
from .yandex_common import response_json
from .yandex_v5 import headers

APP_ID = 0x444D494D
JOURNAL = "campaign-live-image-journal.sqlite3"
CONFIRM = "UPLOAD REVIEWED DRAFT IMAGES ONLY"
MAX_BYTES = 10_000_000


def prepare(manifest, directory, org_id, account_id, client_id, vat_bps):
    require(all(type(i) is int and 0 < i < 2**63 for i in (org_id, account_id, client_id)) and
            type(vat_bps) is int and 0 <= vat_bps <= 10000, "target policy required")
    require(isinstance(manifest, dict) and set(manifest) == {"assets"} and isinstance(manifest["assets"], list)
            and 1 <= len(manifest["assets"]) <= 5, "one to five reviewed assets required")
    assets = []
    data = {}
    for item in manifest["assets"]:
        require(isinstance(item, dict) and set(item) == {"asset_id", "file", "sha256"}, "invalid manifest item")
        asset_id, name, digest = item["asset_id"], item["file"], item["sha256"]
        require(isinstance(asset_id, str) and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", asset_id) and asset_id not in data and
                isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_-]+\.png", name) and
                isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest), "invalid asset ID/path/hash")
        path = directory / name
        require(not path.is_symlink() and path.resolve().parent == directory.resolve(), "asset outside review directory")
        with path.open("rb") as f:
            raw = f.read(MAX_BYTES + 1)
        require(33 <= len(raw) <= MAX_BYTES and hashlib.sha256(raw).hexdigest() == digest, "asset bytes/hash mismatch")
        require(raw[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" and
                zlib.crc32(raw[12:29]) == struct.unpack(">I", raw[29:33])[0], "invalid PNG header")
        width, height = struct.unpack(">II", raw[16:24])
        require(450 <= min(width, height) <= max(width, height) <= 5000 and 3*max(width,height) <= 4*min(width,height)
                and raw[-12:] == b"\x00\x00\x00\x00IEND\xaeB`\x82", "only regular-size PNG accepted")
        assets.append({"asset_id": asset_id, "sha256": digest, "name": f"draft-{asset_id}-{digest[:12]}.png",
                       "width": width, "height": height, "bytes": len(raw)})
        data[asset_id] = raw
    plan = {"organization_id": org_id, "account_id": account_id, "client_id": client_id, "vat_bps": vat_bps,
            "assets": assets, "remote_calls": 0, "mode": "reviewed_draft_images"}
    plan["plan_sha256"] = hashlib.sha256(_canonical(plan)).hexdigest()
    return plan, data


class ImageApi(DraftApi):
    def upload(self, name, raw):
        response = self.transport.post(API_BASE + "adimages", headers=headers(self.token, self.login),
            json={"method": "add", "params": {"AdImages": [{"Name": name, "Type": "REGULAR",
                       "ImageData": base64.b64encode(raw).decode("ascii")}]}})
        payload = response_json(response, required=response.is_success)
        require(response.is_success and "error" not in payload and isinstance(payload.get("result"), dict), "upload error")
        row = self.one(payload["result"].get("AddResults", []))
        return row.get("AdImageHash"), bool(row.get("Warnings") or row.get("Errors"))

    def verify_image(self, image_hash):
        row = self.one(self.rows("adimages", {"SelectionCriteria": {"AdImageHashes": [image_hash]},
                    "FieldNames": ["AdImageHash", "Type"]}))
        require(row.get("AdImageHash") == image_hash and row.get("Type") == "REGULAR", "uploaded image not confirmed")


def _journal(path):
    require(path.name == JOURNAL and not path.is_symlink(), "use dedicated image journal")
    if path.exists():
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            require(db.execute("PRAGMA application_id").fetchone()[0] == APP_ID and db.execute("PRAGMA user_version").fetchone()[0] == 1, "foreign image journal")
        db = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=5)
        require(db.execute("PRAGMA application_id").fetchone()[0] == APP_ID, "journal identity changed")
    else:
        with path.open("xb"):
            pass
        db = sqlite3.connect(path, timeout=5)
        db.executescript(f"""BEGIN IMMEDIATE;PRAGMA application_id={APP_ID};PRAGMA user_version=1;
            CREATE TABLE ops (client INTEGER, asset TEXT, plan TEXT, state TEXT, image_hash TEXT,
                              PRIMARY KEY(client,asset));COMMIT;""")
    return db


def execute_images(plan, data, *, api, journal_path, confirm_hash, confirm):
    require(confirm == CONFIRM and confirm_hash == plan["plan_sha256"] and api.client_id == plan["client_id"], "exact image approval required")
    require(hashlib.sha256(_canonical({k:v for k,v in plan.items() if k != "plan_sha256"})).hexdigest() == confirm_hash,
            "modified image plan")
    require(all(hashlib.sha256(data[a["asset_id"]]).hexdigest() == a["sha256"] for a in plan["assets"]), "changed image bytes")
    api.check_account(plan["vat_bps"])
    client = plan["client_id"]
    hashes = {}
    with closing(_journal(journal_path)) as db:
        for a in plan["assets"]:
            aid = a["asset_id"]
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT plan,state,image_hash FROM ops WHERE client=? AND asset=?", (client, aid)).fetchone()
            if row:
                db.commit()
                require(row[0] == confirm_hash and row[1] == "verified", "uncertain image result; no resend")
                image_hash = row[2]
            else:
                db.execute("INSERT INTO ops VALUES(?,?,?,'reserved',NULL)", (client, aid, confirm_hash))
                db.commit()
                image_hash, issue = api.upload(a["name"], data[aid])
                require(isinstance(image_hash, str) and re.fullmatch(r"[A-Za-z0-9_-]{10,128}", image_hash), "unknown uploaded image hash")
                db.execute("UPDATE ops SET state='created',image_hash=? WHERE client=? AND asset=?", (image_hash, client, aid))
                db.commit()
                require(not issue, "upload warning; hash preserved, stop")
            api.verify_image(image_hash)
            db.execute("UPDATE ops SET state='verified' WHERE client=? AND asset=?", (client, aid))
            db.commit()
            hashes[aid] = image_hash
    return hashes


def main(argv=None):
    p = argparse.ArgumentParser(description="Review or upload reviewed PNGs into exact target account")
    p.add_argument("mode", choices=["review", "apply"])
    p.add_argument("manifest", type=Path)
    p.add_argument("--organization-id", required=True, type=int)
    p.add_argument("--account-id", required=True, type=int)
    p.add_argument("--client-id", required=True, type=int)
    p.add_argument("--vat-bps", required=True, type=int)
    p.add_argument("--confirm-plan-sha256")
    p.add_argument("--confirm")
    args = p.parse_args(argv)
    try:
        with args.manifest.open("rb") as f:
            raw = f.read(50_001)
        require(len(raw) <= 50_000, "manifest too large")
        manifest = json.loads(raw, object_pairs_hook=_reject_duplicate_json_keys)
        plan, data = prepare(manifest, args.manifest.parent, args.organization_id, args.account_id, args.client_id, args.vat_bps)
        if args.mode == "review":
            print(json.dumps(plan))
            return 0
        require(args.confirm == CONFIRM and args.confirm_plan_sha256 == plan["plan_sha256"], "exact image review approval required")
        output = args.manifest.parent / "draft-image-hashes.json"
        require(not output.is_symlink(), "image output symlink rejected")
        with local_api(args.organization_id, args.account_id, args.client_id, ImageApi) as (api, db):
            hashes = execute_images(plan, data, api=api, journal_path=db.with_name(JOURNAL),
                                   confirm_hash=args.confirm_plan_sha256, confirm=args.confirm)
        content = _canonical({"image_hashes": hashes})
        if output.exists():
            require(output.read_bytes() == content, "different existing hash file; not overwritten")
        else:
            with output.open("xb") as f:
                f.write(content)
        print(json.dumps({"status": "images_verified", "count": len(hashes)}))
        return 0
    except DraftRejected as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc)[:160]}), file=sys.stderr)
        return 2
    except ModuleError as exc:
        print(json.dumps({"status": "blocked", "reason": exc.code}), file=sys.stderr)
        return 2
    except Exception:
        print(json.dumps({"status": "blocked", "note": "inspect local image journal; no automatic retry"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
