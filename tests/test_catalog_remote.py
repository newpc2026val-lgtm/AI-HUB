"""Offline tests of the GitHub catalog path; no real accounts, tokens, repo reads or filesystem writes."""
from pathlib import Path
from unittest.mock import patch
import dataclasses
import hashlib
import io
import json
import sys
import unittest
import zipfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from core import catalog_remote as c, registry

def enc(x): return json.dumps(x,separators=(",",":")).encode()
def h(x): return hashlib.sha256(x).hexdigest()
SHA1="1"*40
SHA2="2"*40

def module(mid="demo.pulse",ver="1.0.0"):
    m={"manifestVersion":1,"id":mid,"version":ver,"hubApi":"1.0",
       "name":{"uk":"Тест","en":"Test"},"summary":{"uk":"Опис","en":"Summary"},
       "permissions":["module.storage"],"contributes":["sidebar.items@1","navigation.routes@1"],
       "view":{"type":"counter","label":{"uk":"Лічильник","en":"Count"},"icon":"activity"},
       "command":{"id":"increment","label":{"uk":"Збільшити","en":"Count"},"step":1}}
    return enc(m)

class Fixture:
    def __init__(self):
        self.commit=SHA1; self.calls=[]; self.private=False
        self.refs={}; self.history={}
    def put(self,commit,entries):
        idx=[]; packs={}
        for i,(mid,ver,raw,explicit) in enumerate(entries):
            package=registry.pack(raw)
            row={"version":ver,"size":len(package),"sha256":h(package)}
            if explicit:
                stem="model-similarity" if mid=="hub.model-similarity" else mid
                filename=stem+"-"+ver+".zip"; row.update(id=mid,file=filename)
            else: filename=f"pulse-{i}.zip"
            idx.append(row); packs[filename]=package
        self.history[commit]={"index.json":enc(idx),**packs}
    def __call__(self,path,*,accept,credential,limit):
        self.calls.append((path,accept,credential is not None,limit))
        if self.private and credential!="fixture-only":
            raise c.CatalogError("not-found-or-private")
        if path==c.REF:
            return enc({"ref":"refs/heads/main","object":{"type":"commit","sha":self.commit},**self.refs})
        p,ref=path.split("?ref=")
        return self.history[ref][p.rsplit("/",1)[-1]]

class Response:
    def __init__(self,status,body,headers):
        self.status=status; self.headers=headers; self.body=body
    def read(self,n):
        return self.body[:n]
    def getheader(self,k,default=None):
        return self.headers.get(k,default)

class HTTP:
    def __init__(self,reply,expect_private=False):
        self.reply=reply; self.expect_private=expect_private; self.requests=[]; self.closed=False
    def request(self,method,path,headers):
        # Validate supplied authorization in memory, keep only a boolean in the mock transcript.
        has="Authorization" in headers
        if has:
            assert headers["Authorization"]=="Bearer "+"fixture-only"
        assert has==self.expect_private
        self.requests.append((method,path,has,headers["Accept"]))
    def getresponse(self):
        return self.reply
    def close(self):
        self.closed=True

class Checks(unittest.TestCase):
    def setUp(self):
        self.f=Fixture()
        self.f.put(SHA1,[("demo.pulse","1.0.0",module(),False),
                         ("demo.pulse","1.1.0",module(ver="1.1.0"),False),
                         ("sample.stars","2.0.0",module("sample.stars","2.0.0"),True)])
        self.client=c.RemoteCatalog(transport=self.f,package_format="archive")
    def test_01_refresh_pins_commit_before_index(self):
        snap=self.client.refresh()
        self.assertEqual(snap.commit,SHA1)
        self.assertEqual([x[:3] for x in self.f.calls],[(c.REF,c.JSON_MEDIA,False),
                         (c.BASE+"/contents/catalog/index.json?ref="+SHA1,c.RAW_MEDIA,False)])
        self.assertEqual(snap.versions("demo.pulse"),("1.0.0","1.1.0"))
    def test_02_selected_download_only_and_pin_survives_branch_race(self):
        snap=self.client.refresh()
        self.f.commit=SHA2
        self.assertEqual(self.client.fetch(snap,"sample.stars","2.0.0"),module("sample.stars","2.0.0"))
        self.assertEqual(self.f.calls[-1][0],c.BASE+"/contents/catalog/sample.stars-2.0.0.zip?ref="+SHA1)
        self.assertEqual(len(self.f.calls),3)
    def test_03_explicit_private_auth_only(self):
        self.f.private=True
        with self.assertRaisesRegex(c.CatalogError,"not-found-or-private"):
            self.client.refresh()
        snap=self.client.refresh(credential="fixture-only")
        self.assertNotIn("fixture-only",repr(snap))
        with self.assertRaisesRegex(c.CatalogError,"not-found-or-private"):
            self.client.fetch(snap,"demo.pulse","1.0.0")
        self.assertEqual(self.client.fetch(snap,"demo.pulse","1.0.0",credential="fixture-only"),module())
        self.assertEqual(self.client.__dict__,{"_transport":self.f,"_format":"archive"})
    def test_04_refresh_same_commit_reads_only_ref(self):
        old=self.client.refresh()
        self.f.calls.clear()
        self.assertIs(self.client.refresh(previous=old),old)
        self.assertEqual(len(self.f.calls),1)
    def test_05_invalid_git_ref_and_tag(self):
        for d in ({"ref":"refs/tags/main"},{"object":{"type":"tag","sha":SHA1}},
                  {"object":{"type":"commit","sha":"../escape"}},{"object":{"type":"commit","sha":"A"*40}}):
            self.f.refs=d
            with self.assertRaisesRegex(c.CatalogError,"invalid-git-ref"):
                self.client.refresh()
        self.assertEqual(len(self.f.calls),4)
    def test_06_duplicate_json(self):
        self.f.history[SHA1]["index.json"]=b'[{"id":"demo.pulse","id":"other.test"}]'
        with self.assertRaisesRegex(c.CatalogError,"invalid-json"):
            self.client.refresh()
    def test_07_rows_shape_bounds(self):
        for value in ({},[None],[{}],[{}]*513):
            self.f.history[SHA1]["index.json"]=enc(value)
            with self.assertRaises(c.CatalogError):
                self.client.refresh()
        self.f.history[SHA1]["index.json"]=b"x"*(c.INDEX_MAX+1)
        with self.assertRaisesRegex(c.CatalogError,"invalid-response-body"):
            self.client.refresh()
    def test_08_no_external_files_or_execution(self):
        rows=json.loads(self.f.history[SHA1]["index.json"]); r=rows[-1]
        for bad in ("../../../private.env","https://elsewhere.invalid/a.zip","sample.stars-2.0.0.ZIP",
                    "/system/a.zip","sample.stars-%2e%2e.zip","folder/package.zip",":stream","CON"):
            self.f.history[SHA1]["index.json"]=enc([dict(r,file=bad)])
            with self.assertRaisesRegex(c.CatalogError,"invalid-module-file"):
                self.client.refresh()
    def test_09_shape_of_pin(self):
        base=json.loads(self.f.history[SHA1]["index.json"])[0]
        for field,value in (("version","2.3.4-preview"),("version",True),("size",True),("size",0),
                           ("size",c.PACKAGE_MAX+1),("sha256","zz"*32)):
            self.f.history[SHA1]["index.json"]=enc([dict(base,**{field:value})])
            with self.assertRaises(c.CatalogError):
                self.client.refresh()
    def test_10_duplicate_identity_and_file(self):
        e=json.loads(self.f.history[SHA1]["index.json"])[-1]
        self.f.history[SHA1]["index.json"]=enc([e,e])
        with self.assertRaisesRegex(c.CatalogError,"duplicate-entry"):
            self.client.refresh()
    def test_11_missing_selected_package_is_local_error(self):
        s=self.client.refresh()
        with self.assertRaisesRegex(c.CatalogError,"package-not-in-snapshot"):
            self.client.fetch(s,"unknown.test","1.0.0")
        self.assertEqual(len(self.f.calls),2)
    def test_12_tamper_truncate_or_grow_after_pin(self):
        s=self.client.refresh(); before=self.f.history[SHA1]["pulse-0.zip"]
        for tampered in (before[:-1],before+b"x",b"X"+before[1:]):
            self.f.history[SHA1]["pulse-0.zip"]=tampered
            with self.assertRaises(c.CatalogError):
                self.client.fetch(s,"demo.pulse","1.0.0")
    def test_13_zip_cannot_smuggle_extra_code(self):
        data=io.BytesIO()
        with zipfile.ZipFile(data,"w") as z:
            z.writestr("module.json",module()); z.writestr("script.js","/* fixture, never run */")
        bad=data.getvalue()
        self.f.history[SHA1]={"index.json":enc([{"size":len(bad),"version":"1.0.0","sha256":h(bad)}]),"pulse-0.zip":bad}
        with self.assertRaisesRegex(c.CatalogError,"invalid-module-package"):
            self.client.fetch(self.client.refresh(),"demo.pulse","1.0.0")
    def test_14_valid_package_but_wrong_manifest_identity(self):
        self.f.put(SHA1,[("sample.stars","2.0.0",module("other.test","2.0.0"),True)])
        with self.assertRaisesRegex(c.CatalogError,"package-identity-mismatch"):
            self.client.fetch(self.client.refresh(),"sample.stars","2.0.0")
    def test_15_republish_same_version_rejected(self):
        old=self.client.refresh()
        self.f.commit=SHA2; self.f.history[SHA2]=dict(self.f.history[SHA1])
        idx=json.loads(self.f.history[SHA2]["index.json"]); idx[0]["sha256"]="0"*64
        self.f.history[SHA2]["index.json"]=enc(idx)
        with self.assertRaisesRegex(c.CatalogError,"released-package-changed"):
            self.client.refresh(previous=old)
    def test_16_catalog_delta_never_auto_uninstalls(self):
        old=self.client.refresh()
        self.f.commit=SHA2
        self.f.put(SHA2,[("demo.pulse","1.0.0",module(),False),("sample.stars","2.1.0",module("sample.stars","2.1.0"),True)])
        snap=self.client.refresh(previous=old)
        self.assertEqual(snap.changes_from(old),{"added":(("sample.stars","2.1.0"),),
                          "retired":(("demo.pulse","1.1.0"),("sample.stars","2.0.0"))})
    def test_17_explicit_similarity_from_current_catalog(self):
        idx=json.loads((ROOT/"catalog"/"index.json").read_text(encoding="utf8"))
        candidate=next(x for x in idx if x.get("id")=="hub.model-similarity")
        name=candidate["file"]
        self.f.history[SHA1]={"index.json":enc([candidate]),name:(ROOT/"catalog"/name).read_bytes()}
        manifest=self.client.fetch(self.client.refresh(),"hub.model-similarity",candidate["version"])
        self.assertEqual(json.loads(manifest)["view"]["type"],"model-similarity")
    def test_18_header_injection_before_transport(self):
        for bad in ("",1,"abc\r\nHeader: foo","foo bar","a"*1025,"телеграм"):
            with self.assertRaisesRegex(c.CatalogError,"invalid-credential"):
                self.client.refresh(bad)
        self.assertFalse(self.f.calls)
    def test_19_default_transport_uses_only_same_origin(self):
        x=HTTP(Response(200,b"{}",{"Content-Length":"2"}),True)
        with patch("http.client.HTTPSConnection",return_value=x) as spy:
            result=c._same_origin_get(c.REF,credential="fixture-only",accept=c.JSON_MEDIA,limit=50)
        self.assertEqual(result,b"{}"); self.assertEqual(spy.call_args.args[0],"api.github.com")
        self.assertTrue(x.closed); self.assertEqual(x.requests,[("GET",c.REF,True,c.JSON_MEDIA)])
    def test_20_redirect_never_gets_authorization(self):
        for code in (301,302,307,308):
            x=HTTP(Response(code,b"",{"Location":"https://external.invalid/"}),True)
            with patch("http.client.HTTPSConnection",return_value=x) as spy:
                with self.assertRaisesRegex(c.CatalogError,"redirect-refused"):
                    c._same_origin_get(c.REF,credential="fixture-only",accept=c.JSON_MEDIA,limit=50)
            self.assertEqual(len(x.requests),1);self.assertEqual(spy.call_count,1)
    def test_21_friendly_http_failures_no_private_response(self):
        for status,headers,reason in ((401,{},"authentication-required"),(404,{},"not-found-or-private"),
                                     (403,{},"not-authorized"),(403,{"X-RateLimit-Remaining":"0"},"rate-limited"),
                                     (409,{},"empty-or-conflicting-repository"),(429,{},"rate-limited"),(503,{},"github-unavailable")):
            x=HTTP(Response(status,b"fixture-only",headers),True)
            with patch("http.client.HTTPSConnection",return_value=x):
                with self.assertRaises(c.CatalogError) as fail:
                    c._same_origin_get(c.REF,credential="fixture-only",accept=c.JSON_MEDIA,limit=50)
                self.assertEqual(str(fail.exception),reason)
    def test_22_transport_limits_and_invalid_size(self):
        for body,headers in ((b"x"*51,{}),(b"x",{"Content-Length":"99999"}),(b"x",{"Content-Encoding":"gzip"}),
                             (b"x",{"Content-Length":"2"}),(b"x",{"Content-Length":"bad"})):
            x=HTTP(Response(200,body,headers))
            with patch("http.client.HTTPSConnection",return_value=x):
                with self.assertRaises(c.CatalogError):
                    c._same_origin_get(c.REF,credential=None,accept=c.JSON_MEDIA,limit=50)
    def test_23_wrong_route_never_opens_connection(self):
        for bad in ("https://api.github.com/",c.BASE+"/contents/catalog/../../secret?ref="+SHA1,
                    c.BASE+"/contents/catalog/index.json?ref=main",c.BASE+"/contents/catalog/.env?ref="+SHA1):
            with patch("http.client.HTTPSConnection") as spy:
                with self.assertRaisesRegex(c.CatalogError,"invalid-api-path"):
                    c._same_origin_get(bad,credential=None,accept=c.JSON_MEDIA,limit=50)
                spy.assert_not_called()
    def test_24_declared_content_of_repository_static_pulse(self):
        original=(ROOT/"catalog"/"pulse-0.zip").read_bytes()
        idx=json.loads((ROOT/"catalog"/"index.json").read_text(encoding="utf8"))
        self.f.history[SHA1]={"index.json":enc([idx[0]]),"pulse-0.zip":original}
        raw=self.client.fetch(self.client.refresh(),"demo.pulse","1.0.0")
        self.assertEqual(h(registry.pack(raw)),h(original))
    def test_25_network_errors_do_not_expose_transport_inputs(self):
        x=HTTP(Response(200,b"",{}),True)
        with patch.object(x,"request",side_effect=OSError("do-not-expose-fixture-input")), patch("http.client.HTTPSConnection",return_value=x):
            with self.assertRaises(c.CatalogError) as exc:
                c._same_origin_get(c.REF,credential="fixture-only",accept=c.JSON_MEDIA,limit=50)
            self.assertEqual(str(exc.exception),"connection-unavailable")
        self.assertTrue(x.closed)

    def test_26_text_only_seed_all_real_sources(self):
        idx=json.loads((ROOT/"catalog"/"index.json").read_bytes())
        sources={"index.json":enc(idx)}
        for i,p in enumerate(idx):
            f="demo-"+str(i+1)+".json" if "file" not in p else p["file"][:-4]+".json"
            sources[f]=(ROOT/"catalog"/f).read_bytes()
        self.f.history[SHA1]=sources
        default=c.RemoteCatalog(transport=self.f)
        snap=default.refresh()
        for e in snap.entries:
            raw=default.fetch(snap,e.id,e.version)
            self.assertEqual(h(registry.pack(raw)),e.sha256)
        self.assertIn("hub.temperatures",{e.id for e in snap.entries})
        self.assertTrue(all(".zip?" not in entry[0] for entry in self.f.calls))
    def test_27_source_whitespace_drift_rejected(self):
        raw=module(); original=registry.pack(raw)
        idx=[{"version":"1.0.0","size":len(original),"sha256":h(original)}]
        self.f.history[SHA1]={"index.json":enc(idx),"demo-1.json":raw+b"\n"}
        default=c.RemoteCatalog(transport=self.f)
        with self.assertRaisesRegex(c.CatalogError,"package-integrity"):
            default.fetch(default.refresh(),"demo.pulse","1.0.0")
        self.assertTrue(self.f.calls[-1][0].endswith("demo-1.json?ref="+SHA1))
    def test_28_source_url_is_derived_never_taken_from_repo(self):
        idx=json.loads(self.f.history[SHA1]["index.json"])
        idx[0]["source"]="https://some.invalid/record.json"
        self.f.history[SHA1]["index.json"]=enc(idx)
        with self.assertRaisesRegex(c.CatalogError,"invalid-entry"):
            c.RemoteCatalog(transport=self.f).refresh()
        self.assertEqual(len(self.f.calls),2)


if __name__=="__main__":
    unittest.main(verbosity=2)
