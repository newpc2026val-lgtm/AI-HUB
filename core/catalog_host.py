"""Native, read-only-by-default controller for /module-catalog, separate from the GitHub connection UI.

No automatic network; GET is local. Caller MUST use the Hub's authenticated same-origin host. Private
remote operations require a credential supplied by an explicit, authorized native connection, never a
renderer/module parameter, plugin token, cached browser credential, environment lookup or cloud relay.
"""
from __future__ import annotations
import threading
from . import catalog_cache as cachemod, catalog_remote as remote, registry

KNOWN_ERRORS=frozenset({
    "github-connection-needed","invalid-request","stale-cache-revision","catalog-busy","no-previous-catalog",
    "package-not-in-snapshot","package-not-cached","invalid-snapshot","cache-busy","cache-pointer","catalog-record",
    "cache-inventory","cache-inventory-full","cache-unavailable","cache-package-size","cache-package-schema",
    "cache-package-identity","cached-file-integrity","cached-file-unavailable","cached-package-unavailable",
    "immutable-cache-conflict","module-conflict","package-integrity","package-identity","package-identity-mismatch",
    "commit-rewritten","retained-package-changed","released-package-changed","connection-unavailable",
    "authentication-required","not-authorized","not-found-or-private","empty-or-conflicting-repository",
    "rate-limited","github-unavailable","redirect-refused","invalid-module-package","invalid-json","invalid-index",
    "invalid-entry","invalid-baseline","invalid-commit","invalid-git-ref","duplicate-entry","invalid-response-body",
    "response-too-large","incomplete-or-large-response","invalid-module-id","invalid-module-version","invalid-module-file",
    "invalid-package-size","invalid-package-hash","unexpected-encoding","invalid-credential"
})

def _safe_code(error):
    code=str(error)
    if code=="connection-unavailable": return "network-unavailable"
    return code if code in KNOWN_ERRORS else "catalog-unavailable"

class CatalogHost:
    """Construct once per app host; pass registry_source into Registry(scope,catalog_provider=...)."""
    def __init__(self,app_root,*,client=None,credential_supplier=None,connection_ready=None,private=True):
        self.cache=cachemod.ModuleCache(app_root/"runtime"/"module-catalog")
        self.client=client if client is not None else remote.RemoteCatalog()
        self._credential_supplier=credential_supplier
        # This only reports whether the native connection is ready. It MUST NOT read a credential or use network.
        self._connection_ready=connection_ready
        self.private=bool(private)
        self._lock=threading.Lock()
        self.registry_source=self.cache.registry_source(registry.catalog)

    def _is_ready(self):
        if self._credential_supplier is None or self._connection_ready is None: return False
        try: return self._connection_ready() is True
        except Exception: return False

    def status(self):
        """GET: local snapshot only. Never opens a native sign-in sheet or contacts GitHub."""
        output={"ok":True,"error":None,"privateRepo":self.private,
                "connection":"native" if self._is_ready() else "disconnected"}
        try: output.update(self.cache.catalog_view())
        except (OSError,ValueError,cachemod.CacheError,remote.CatalogError):
            output.update(ok=False,error="cache-unavailable",revision=0,commit=None,entries=[],retained=0,
                          canRollbackCatalog=False,issues=["cache-unavailable"])
        return output

    def _error(self,msg):
        return {**self.status(),"ok":False,"error":msg}

    def _credential(self):
        if not self._is_ready():
            if self.private: raise remote.CatalogError("github-connection-needed")
            return None
        try:
            # Native only; value is not retained, logged, serialized, returned or inserted into a URL.
            token=self._credential_supplier()
            if token is None: raise ValueError("no account selected")
            return remote._credential(token)
        except Exception:
            raise remote.CatalogError("github-connection-needed") from None

    def action(self,request):
        """POST: fixed keys only. Never accept URLs, hashes, filenames, GitHub credentials or arbitrary refs."""
        if type(request) is not dict: return self._error("invalid-request")
        op=request.get("op")
        if op not in ("refresh","download","rollbackCatalog"): return self._error("invalid-request")
        fields={"op","revision","id","version"} if op=="download" else {"op","revision"}
        rev=request.get("revision")
        if set(request)!=fields or type(rev) is not int or rev<0: return self._error("invalid-request")
        if op=="download" and (not remote._matches(request["id"],remote.MODULE) or
                               not remote._matches(request["version"],remote.VERSION)):
            return self._error("invalid-request")
        if not self._lock.acquire(blocking=False): return self._error("catalog-busy")
        secret=None
        try:
            view=self.cache.catalog_view()
            if rev!=view["revision"]: raise cachemod.CacheError("stale-cache-revision")
            old=self.cache.snapshot()
            if op=="refresh":
                secret=self._credential()
                updated=self.client.refresh(credential=secret,previous=old)
                self.cache.remember(updated,revision=rev)
            elif op=="download":
                if old is None: raise remote.CatalogError("package-not-in-snapshot")
                mid,v=request["id"],request["version"]
                old.get(mid,v)
                already=any(x["id"]==mid and x["version"]==v and x["cached"] for x in view["entries"])
                secret=None if already else self._credential()
                self.cache.stage(self.client,old,mid,v,revision=rev,credential=secret)
            else:
                self.cache.rollback_catalog(revision=rev)
            return self.status()
        except (cachemod.CacheError,remote.CatalogError) as e:
            return self._error(_safe_code(e))
        except (OSError,ValueError):
            return self._error("catalog-unavailable")
        finally:
            secret=None
            self._lock.release()
