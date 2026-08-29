"""The original uploaded file is kept for audit.

Parsing is lossy and normalising, so the structured rows cannot answer "what
did the supplier actually send us" -- the question a price dispute turns on.
These tests pin the bytes, the integrity digest, and the tenant boundary.
"""

import hashlib
import io

from tests.test_tenant_isolation import CSV_A, two_tenants


def _latest_version(client, hdr):
    versions = client.get("/api/catalog/versions", headers=hdr).json()
    return versions[0]


class TestSourceIsRetained:
    def test_uploaded_bytes_come_back_byte_for_byte(self, client):
        a, _ = two_tenants(client)
        v = _latest_version(client, a["hdr"])
        assert v["source_retained"] is True

        r = client.get(f"/api/catalog/versions/{v['version_id']}/source",
                       headers=a["hdr"])
        assert r.status_code == 200
        # Byte-for-byte, not "parses to the same thing" -- a normalised copy
        # is not evidence.
        assert r.content == CSV_A.encode()

    def test_digest_and_size_match_the_stored_file(self, client):
        a, _ = two_tenants(client)
        v = _latest_version(client, a["hdr"])
        raw = CSV_A.encode()
        assert v["source_sha256"] == hashlib.sha256(raw).hexdigest()
        assert v["source_bytes"] == len(raw)

    def test_download_is_an_attachment_with_the_original_filename(self, client):
        a, _ = two_tenants(client)
        v = _latest_version(client, a["hdr"])
        r = client.get(f"/api/catalog/versions/{v['version_id']}/source",
                       headers=a["hdr"])
        assert "attachment" in r.headers["content-disposition"]
        assert "catalog.csv" in r.headers["content-disposition"]


class TestSourceRespectsTheTenantBoundary:
    def test_another_tenant_cannot_download_it(self, client):
        a, b = two_tenants(client)
        v = _latest_version(client, a["hdr"])
        # Globex holds a valid session and a real version id belonging to Acme.
        r = client.get(f"/api/catalog/versions/{v['version_id']}/source",
                       headers=b["hdr"])
        # 404, not 403: a wrong id and another tenant's id must be
        # indistinguishable, or the response confirms the id exists.
        assert r.status_code == 404

    def test_unauthenticated_is_refused(self, client):
        a, _ = two_tenants(client)
        v = _latest_version(client, a["hdr"])
        r = client.get(f"/api/catalog/versions/{v['version_id']}/source")
        assert r.status_code == 401


class TestHonestAboutMissingSources:
    def test_unknown_version_is_404(self, client):
        a, _ = two_tenants(client)
        r = client.get("/api/catalog/versions/deadbeef/source", headers=a["hdr"])
        assert r.status_code == 404

    def test_row_kept_but_bytes_gone_is_410_not_404(self, client):
        """A lost volume is an operational fault. Reporting it as 404 would
        read as 'nothing was ever kept', hiding the data loss."""
        from app.db import get_db
        from app.main import app
        from app.models import CatalogVersion

        db = next(app.dependency_overrides[get_db]())
        a, _ = two_tenants(client)
        v = _latest_version(client, a["hdr"])
        row = db.get(CatalogVersion, v["version_id"])
        row.source_key = f"{row.tenant_id}/catalog-sources/vanished.csv"
        db.commit()

        r = client.get(f"/api/catalog/versions/{v['version_id']}/source",
                       headers=a["hdr"])
        assert r.status_code == 410

    def test_a_version_with_no_source_reads_as_not_retained(self, client):
        """Uploads that predate retention really were discarded; absence must
        not masquerade as a missing file."""
        from app.db import get_db
        from app.main import app
        from app.models import CatalogVersion

        db = next(app.dependency_overrides[get_db]())
        a, _ = two_tenants(client)
        v = _latest_version(client, a["hdr"])
        row = db.get(CatalogVersion, v["version_id"])
        row.source_key = None
        db.commit()

        listed = _latest_version(client, a["hdr"])
        assert listed["source_retained"] is False
        r = client.get(f"/api/catalog/versions/{v['version_id']}/source",
                       headers=a["hdr"])
        assert r.status_code == 404
