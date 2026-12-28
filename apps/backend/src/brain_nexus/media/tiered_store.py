"""Two storage tiers behind the one media-store interface (Mission 43; operator OP-12, beyond RC4; sandbox).

``TieredStore`` = a managed store (Cloudinary) + a working store (the shared local media volume):

* ``put`` writes to the WORKING tier. No caller uploads by storing something, so a layer, a keyframe or a manifest never
  becomes a provider request and never uses up a GO;
* ``promote`` uploads one stored asset to the MANAGED tier. ``media.deliverables`` calls it for final deliverables and
  for assets a person marked reusable (``media.asset_roles``). The working copy stays until the retention sweep, so a
  failed upload loses nothing and is retried from it;
* reads look for a recorded managed object first and use the working copy otherwise. A managed object that cannot be
  read now (provider outage, exhausted GO) is served from the working copy while one exists; the hash is verified on
  either path.

Selecting ``cloudinary`` without its live activation is still refused where the store is built (``cloudinary_store``):
this class never turns a missing authorization into silent local-only operation. Everything else (settings, governor,
usage journal, client URLs, listings, purge) is the managed store's own and is reached through this object.
"""

from __future__ import annotations

import logging
from typing import Any

from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import AssetCorrupted, AssetNotFound, LocalAssetStore, MediaStoreError, StoredAsset

log = logging.getLogger("brain_nexus.media.tiered_store")


class TieredStore:
    def __init__(self, managed: Any, working: LocalAssetStore, *, read_only: bool = False, keep_local: bool = False):
        """``read_only``: the credential-free view of the core worker, which registers what other processes stored. ``keep_local`` (a
        server, Mission 47): the local copy is the first one and is never given up. It is read first, so nothing depends on the managed store
        while the disk is whole, and a file that is missing there is written back when it is read from the managed store."""
        self.managed, self.working, self.read_only, self.keep_local = managed, working, read_only, keep_local
        self.backend = managed.backend

    def __repr__(self) -> str:
        return f"TieredStore(managed={self.managed!r})"

    def __getattr__(self, name: str) -> Any:  # settings, gov, index_root, network_calls, download_url, purge_object ...
        if name in ("managed", "working", "read_only", "keep_local") or name.startswith("__"):
            raise AttributeError(name)
        return getattr(self.managed, name)

    # -- where an asset is
    def is_managed(self, tenant_id: str, brand_id: str, sha: str) -> bool:
        return self.managed.provider_object(tenant_id, brand_id, sha) is not None

    def provider_object(self, tenant_id: str, brand_id: str, sha: str) -> dict[str, Any] | None:
        return self.managed.provider_object(tenant_id, brand_id, sha)

    def storage_key(self, tenant_id: str, brand_id: str, sha: str) -> str:
        tier = self.managed if self.is_managed(tenant_id, brand_id, sha) else self.working
        return tier.storage_key(tenant_id, brand_id, sha)

    # -- the store interface
    def put(self, tenant_id: str, brand_id: str, data: bytes, provenance: Provenance, *, label: str = "") -> StoredAsset:
        if self.read_only:
            return self.managed.put(tenant_id, brand_id, data, provenance, label=label)  # refuses: no credentials
        return self.working.put(tenant_id, brand_id, data, provenance, label=label)

    def head(self, tenant_id: str, brand_id: str, sha: str) -> StoredAsset:
        try:
            return self.managed.head(tenant_id, brand_id, sha)
        except AssetNotFound:
            return self.working.head(tenant_id, brand_id, sha)

    def get(self, tenant_id: str, brand_id: str, sha: str) -> bytes:
        if not self.is_managed(tenant_id, brand_id, sha):
            return self.working.get(tenant_id, brand_id, sha)
        if self.keep_local:
            return self._local_first(tenant_id, brand_id, sha)
        try:
            return self.managed.get(tenant_id, brand_id, sha)
        except AssetNotFound:
            return self.working.get(tenant_id, brand_id, sha)
        except MediaStoreError as e:  # the provider cannot serve it now; an ownership refusal is not a store error
            try:
                data = self.working.get(tenant_id, brand_id, sha)
            except AssetNotFound:
                raise e from None
            log.warning("managed copy unavailable (%s); served the verified working copy", getattr(e, "code", "ERROR"))
            return data

    def _local_first(self, tenant_id: str, brand_id: str, sha: str) -> bytes:
        try:
            return self.working.get(tenant_id, brand_id, sha)
        except (AssetNotFound, AssetCorrupted) as e:
            log.warning("the server's own copy is %s; reading the managed one", "missing" if isinstance(e, AssetNotFound) else "damaged")
        data = self.managed.get(tenant_id, brand_id, sha)  # hash verified
        rec = self.managed.head(tenant_id, brand_id, sha)
        self.working.delete(tenant_id, brand_id, sha)
        self.working.put(tenant_id, brand_id, data, rec.provenance, label=rec.label)
        return data

    def list(self, tenant_id: str, brand_id: str) -> list[StoredAsset]:
        out = {a.sha256: a for a in self.working.list(tenant_id, brand_id)}
        out.update({a.sha256: a for a in self.managed.list(tenant_id, brand_id)})
        return [out[s] for s in sorted(out)]

    def to_ref(self, rec: StoredAsset, asset_id: str | None = None) -> Any:
        tier = self.managed if self.is_managed(rec.tenant_id, rec.brand_id, rec.sha256) else self.working
        return tier.to_ref(rec, asset_id)

    def delete(self, tenant_id: str, brand_id: str, sha: str) -> bool:
        """Local copies and the index entry. Never the remote object (only the audited operator purge removes that)."""
        a = self.managed.delete(tenant_id, brand_id, sha)
        return self.working.delete(tenant_id, brand_id, sha) or a

    def cleanup_partials(self, tenant_id: str, brand_id: str) -> int:
        return self.managed.cleanup_partials(tenant_id, brand_id) + self.working.cleanup_partials(tenant_id, brand_id)

    # -- tiers
    def promote(self, tenant_id: str, brand_id: str, sha: str) -> StoredAsset:
        """Upload one working asset to the managed store (idempotent: a managed asset is not sent again)."""
        try:
            return self.managed.head(tenant_id, brand_id, sha)
        except AssetNotFound:
            rec = self.working.head(tenant_id, brand_id, sha)
        data = self.working.get(tenant_id, brand_id, sha)  # hash verified
        return self.managed.put(tenant_id, brand_id, data, rec.provenance, label=rec.label)


__all__ = ["TieredStore"]
