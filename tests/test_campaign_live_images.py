import base64
import hashlib
import json
import struct
import zlib
from pathlib import Path

import httpx
import pytest

from direct_module.campaign_draft import DraftRejected
from direct_module.campaign_live_images import CONFIRM, JOURNAL, ImageApi, execute_images, prepare


def png_bytes():
    def chunk(name, data):
        item = name + data
        return struct.pack(">I", len(data)) + item + struct.pack(">I", zlib.crc32(item))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB",450,450,8,2,0,0,0)) +
            chunk(b"IDAT", zlib.compress((b"\x00" + b"\x01" * (450*3)) * 450)) + chunk(b"IEND", b""))


def prepared(tmp_path):
    raw = png_bytes()
    (tmp_path / "example.png").write_bytes(raw)
    manifest = {"assets": [{"asset_id":"example-image", "file":"example.png", "sha256": hashlib.sha256(raw).hexdigest()}]}
    return prepare(manifest, tmp_path, 900001, 900002, 900005, 2200)


class Fake:
    def __init__(self):
        self.adds = 0
        self.timeout = False

    def reply(self, request):
        body = json.loads(request.content)
        service = request.url.path.rsplit("/",1)[1]
        if service == "clients":
            assert body["method"] == "get"
            result = {"Clients": [{"ClientId": 900005, "Login":"fictional", "Currency":"RUB", "Archived":"NO",
                        "Type":"CLIENT", "ForbiddenPlatform":"NONE", "AvailableCampaignTypes":["UNIFIED_CAMPAIGN"],
                        "VatRate":22, "Grants":[{"Privilege":"EDIT_CAMPAIGNS","Value":"YES"}],
                        "Representatives":[{"Login":"fictional","Role":"CHIEF"}]}]}
        else:
            assert service == "adimages"
            if body["method"] == "add":
                self.adds += 1
                row = body["params"]["AdImages"][0]
                assert row["Type"] == "REGULAR" and base64.b64decode(row["ImageData"]) == png_bytes()
                if self.timeout:
                    raise httpx.ReadTimeout("synthetic", request=request)
                result = {"AddResults": [{"AdImageHash": "synthetic_hash_01"}]}
            else:
                assert body["method"] == "get" and body["params"]["SelectionCriteria"] == {"AdImageHashes":["synthetic_hash_01"]}
                result = {"AdImages": [{"AdImageHash":"synthetic_hash_01","Type":"REGULAR"}]}
        return httpx.Response(200,json={"result":result})


def run(tmp_path, fake, plan, data, confirmation=CONFIRM):
    with httpx.Client(transport=httpx.MockTransport(fake.reply)) as http:
        api = ImageApi(http,"synthetic",None,"fictional",900005,True)
        return execute_images(plan,data,api=api,journal_path=tmp_path/JOURNAL,
                              confirm_hash=plan["plan_sha256"],confirm=confirmation)


def test_exact_image_and_replay(tmp_path):
    plan, data = prepared(tmp_path)
    fake = Fake()
    result = run(tmp_path,fake,plan,data)
    assert result == {"example-image":"synthetic_hash_01"}
    assert run(tmp_path,fake,plan,data) == result and fake.adds == 1


def test_block_wrong_approval_changed_data(tmp_path):
    plan, data = prepared(tmp_path)
    fake = Fake()
    with pytest.raises(DraftRejected):
        run(tmp_path,fake,plan,data,confirmation="yes")
    data["example-image"] += b"different"
    with pytest.raises(DraftRejected):
        run(tmp_path,fake,plan,data)
    assert fake.adds == 0


def test_timeout_never_replay(tmp_path):
    plan, data = prepared(tmp_path)
    fake = Fake()
    fake.timeout = True
    with pytest.raises(Exception):
        run(tmp_path,fake,plan,data)
    fake.timeout = False
    with pytest.raises(DraftRejected):
        run(tmp_path,fake,plan,data)
    assert fake.adds == 1


def test_manifest_no_traversal(tmp_path):
    with pytest.raises(DraftRejected):
        prepare({"assets":[{"asset_id":"x","file":"../other.png","sha256":"0"*64}]},tmp_path,1,2,3,2200)
    assert not list(Path(tmp_path).iterdir())
