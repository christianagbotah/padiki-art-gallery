import csv
import io
from decimal import Decimal
from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from gallery.models import Artwork, ArtworkContentChange, ArtworkContentImport, Order


class VerifiedArtworkIntakeTests(TestCase):
    def setUp(self):
        opts = {"HTTP_HOST": "padikiartgallery.com", "HTTP_X_FORWARDED_PROTO": "https"}
        self.client = Client(**opts)
        self.staff = Client(**opts)
        self.unprivileged = Client(**opts)
        self.second_staff = Client(**opts)
        edit_perm = Permission.objects.get(
            codename="change_artwork", content_type__app_label="gallery"
        )
        self.editor = User.objects.create_user(
            username="content-editor", password="test-only", is_staff=True
        )
        self.editor.user_permissions.add(edit_perm)
        self.staff.force_login(self.editor)
        other = User.objects.create_user(
            username="no-artwork-access", password="test-only", is_staff=True
        )
        self.unprivileged.force_login(other)
        second = User.objects.create_user(
            username="second-art-editor", password="test-only", is_staff=True
        )
        second.user_permissions.add(edit_perm)
        self.second_staff.force_login(second)
        self.first = Artwork.objects.create(
            title="Rooted in Home", slug="rooted-in-home", sku="PAD-ROOT-001",
            price=Decimal("2100.00"), inventory=1, for_sale=True,
            description="", medium="", dimensions="", year="",
        )
        self.second = Artwork.objects.create(
            title="A Life in Colour", slug="life-in-colour", sku="PAD-ABS-002",
            price=Decimal("3500.00"), inventory=1, for_sale=True,
            description="", medium="", dimensions="", year="",
        )

    def _template(self):
        response = self.staff.get("/ops/catalogue/intake/template/")
        self.assertEqual(response.status_code, 200)
        data = response.content.decode("utf-8-sig")
        return list(csv.reader(io.StringIO(data)))

    def _upload(self, rows, client=None):
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        writer.writerows(rows)
        upload = SimpleUploadedFile(
            "padiki-verified.csv", buffer.getvalue().encode("utf-8"),
            content_type="text/csv",
        )
        return (client or self.staff).post(
            "/ops/catalogue/intake/", {"mode": "preview", "file": upload}
        )

    def _prepared(self):
        data = self._template()
        match = next(row for row in data[1:] if row[0] == self.first.slug)
        match[4] = "An artist-verified original exploring the place we call home."
        match[5] = "Acrylic on canvas"
        match[6] = "60 × 90 cm"
        match[7] = "2024"
        return data

    def _apply(self, token, client=None, **fields):
        args = {
            "mode": "apply", "token": token,
            "verified": "yes", "confirmation": "APPLY VERIFIED CONTENT",
        }
        args.update(fields)
        return (client or self.staff).post("/ops/catalogue/intake/", args)

    def test_restricted_access_to_download_preview_history_and_update(self):
        for path in (
            "/ops/catalogue/intake/",
            "/ops/catalogue/intake/template/",
            "/ops/catalogue/intake/history/",
        ):
            self.assertEqual(self.client.get(path).status_code, 302)
            self.assertEqual(self.unprivileged.get(path).status_code, 403)
            response = self.staff.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn("no-store", response["Cache-Control"])
            self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(self.staff.get("/ops/catalogue/intake/").context["recent_batches"].count(), 0)
        self.assertContains(self.staff.get("/ops/catalogue/"),"Bulk update verified details")
        self.assertEqual(self.client.post("/ops/catalogue/intake/",{}).status_code,302)

    def test_import_template_contains_real_records_with_version_marker(self):
        rows = self._template()
        self.assertEqual(rows[0],[
            "artwork_slug","artwork_title","artwork_code","record_version",
            "description","medium","dimensions","year",
        ])
        selected = next(row for row in rows[1:] if row[0] == self.first.slug)
        self.assertEqual(selected[1], self.first.title)
        self.assertEqual(selected[2], self.first.sku)
        self.assertEqual(len(selected[3]), 24)
        self.assertFalse(selected[4])
        self.assertEqual(Order.objects.count(),0)

    def test_preview_does_not_write_then_explicit_apply_is_audited(self):
        response = self._upload(self._prepared())
        self.assertEqual(response.status_code,200)
        self.assertContains(response,"Review 1 artwork")
        self.assertContains(response,"60 × 90 cm")
        self.assertTrue(response.context["token"])
        self.first.refresh_from_db()
        self.assertEqual(self.first.description,"")
        self.assertEqual(ArtworkContentImport.objects.count(),0)
        token=response.context["token"]
        deny=self._apply(token,confirmation="APPROVE")
        self.assertContains(deny,"type APPLY VERIFIED CONTENT")
        self.first.refresh_from_db()
        self.assertEqual(self.first.medium,"")
        apply=self._apply(token)
        self.assertEqual(apply.status_code,302)
        self.first.refresh_from_db()
        self.assertEqual(self.first.description,"An artist-verified original exploring the place we call home.")
        self.assertEqual(self.first.medium,"Acrylic on canvas")
        self.assertEqual(self.first.dimensions,"60 × 90 cm")
        self.assertEqual(self.first.year,"2024")
        self.assertEqual(self.first.price,Decimal("2100.00"))
        self.assertEqual(self.first.inventory,1)
        self.assertEqual(Order.objects.count(),0)
        batch=ArtworkContentImport.objects.get()
        self.assertEqual(batch.actor,self.editor)
        self.assertEqual(batch.record_count,1)
        audit=ArtworkContentChange.objects.get()
        self.assertEqual(audit.artwork,self.first)
        self.assertEqual(audit.before["medium"],"")
        self.assertEqual(audit.after["medium"],"Acrylic on canvas")
        public=self.client.get("/artwork/rooted-in-home/")
        self.assertContains(public,"Acrylic on canvas")
        self.assertContains(public,"60 × 90 cm")
        history=self.staff.get("/ops/catalogue/intake/history/")
        self.assertContains(history,"rooted-in-home")
        self.assertContains(history,"Acrylic on canvas")

    def test_applied_token_cannot_be_replayed(self):
        token=self._upload(self._prepared()).context["token"]
        self.assertEqual(self._apply(token).status_code,302)
        replay=self._apply(token)
        self.assertEqual(replay.status_code,200)
        self.assertContains(replay,"already applied")
        self.assertEqual(ArtworkContentImport.objects.count(),1)
        self.assertEqual(ArtworkContentChange.objects.count(),1)

    def test_other_account_cannot_apply_signed_preview(self):
        token=self._upload(self._prepared()).context["token"]
        rejected=self._apply(token, client=self.second_staff)
        self.assertEqual(rejected.status_code,200)
        self.assertContains(rejected,"different staff account")
        self.first.refresh_from_db()
        self.assertEqual(self.first.medium,"")
        self.assertEqual(ArtworkContentImport.objects.count(),0)

    def test_stale_csv_and_changed_after_preview_are_rejected(self):
        content=self._prepared()
        self.first.subtitle="Changed by gallery editor"
        self.first.save(update_fields=["subtitle","updated_at"])
        rejected=self._upload(content)
        self.assertEqual(rejected.status_code,200)
        self.assertContains(rejected,"changed in Wagtail")
        self.first.refresh_from_db()
        self.assertEqual(self.first.medium,"")

        new=self._prepared()
        token=self._upload(new).context["token"]
        self.first.subtitle="Another fresh update"
        self.first.save(update_fields=["subtitle","updated_at"])
        apply=self._apply(token)
        self.assertEqual(apply.status_code,200)
        self.assertContains(apply,"changed in Wagtail")
        self.assertEqual(ArtworkContentImport.objects.count(),0)

    def test_existing_values_can_be_retained_but_never_overwritten(self):
        self.first.medium="Oil on linen"
        self.first.save(update_fields=["medium","updated_at"])
        proposal=self._prepared()
        rejected=self._upload(proposal)
        self.assertContains(rejected,"already has a different value")
        for row in proposal[1:]:
            if row[0]==self.first.slug:
                row[5]="Oil on linen"
        accepted=self._upload(proposal)
        self.assertEqual(accepted.status_code,200)
        self.assertEqual(len(accepted.context["changes"]),1)
        self.assertNotIn("medium",accepted.context["changes"][0]["changes"])
        self._apply(accepted.context["token"])
        self.first.refresh_from_db()
        self.assertEqual(self.first.medium,"Oil on linen")

    def test_invalid_dimensions_year_unknown_slug_duplicate_and_headers_fail_closed(self):
        for field_index,invalid_value,expected in (
            (6,"sixty by ninety","measured value"),
            (7,"tomorrow","use YYYY"),
            (7,"2999","plausible"),
        ):
            rows=self._prepared()
            for row in rows[1:]:
                if row[0]==self.first.slug:row[field_index]=invalid_value
            res=self._upload(rows)
            self.assertContains(res,expected)
        base=self._prepared()
        base[0][3]="changed_header"
        self.assertContains(self._upload(base),"CSV headers changed")
        base=self._prepared()
        base.append(list(base[1]))
        self.assertContains(self._upload(base),"duplicate artwork slug")
        base=self._prepared()
        base[1][0]="nonexistent-artwork"
        self.assertContains(self._upload(base),"was not found")
        self.assertEqual(ArtworkContentImport.objects.count(),0)
        self.first.refresh_from_db()
        self.assertEqual(self.first.description,"")

    def test_invalid_signature_and_missing_attestation_do_not_modify_artwork(self):
        token=self._upload(self._prepared()).context["token"]
        missing=self._apply(token,verified="")
        self.assertContains(missing,"Tick the verification declaration")
        corrupted=self._apply(token + "TAMPER")
        self.assertContains(corrupted,"expired or been altered")
        self.assertEqual(ArtworkContentImport.objects.count(),0)

    def test_zero_changes_avoids_audit_and_commercial_edits_not_supported(self):
        rows=self._template()
        response=self._upload(rows)
        self.assertContains(response,"No new information to apply")
        self.assertEqual(ArtworkContentImport.objects.count(),0)
        original=self.first.price
        rows=self._prepared()
        rows[0].append("price")
        for row in rows[1:]:row.append("0")
        self.assertContains(self._upload(rows),"CSV headers changed")
        self.first.refresh_from_db()
        self.assertEqual(self.first.price,original)

    def test_csrf_verification_and_get_only_csv_views(self):
        protected=Client(
            enforce_csrf_checks=True,
            HTTP_HOST="padikiartgallery.com",
            HTTP_X_FORWARDED_PROTO="https",
        )
        protected.force_login(self.editor)
        self.assertEqual(protected.post("/ops/catalogue/intake/",{"mode":"apply"}).status_code,403)
        self.assertEqual(self.staff.post("/ops/catalogue/intake/template/",{}).status_code,405)
        self.assertEqual(self.staff.post("/ops/catalogue/intake/history/",{}).status_code,405)

    def test_existing_multiline_description_is_preserved_on_export_and_upload(self):
        self.first.description="First artist paragraph.\nSecond artist paragraph."
        self.first.save(update_fields=["description","updated_at"])
        rows=self._template()
        item=next(row for row in rows[1:] if row[0]==self.first.slug)
        self.assertEqual(item[4],self.first.description)
        item[6]="45 × 70 cm"
        preview=self._upload(rows)
        self.assertEqual(preview.status_code,200)
        self.assertEqual(len(preview.context["changes"]),1)
        self.assertEqual(preview.context["changes"][0]["changes"],{"dimensions":"45 × 70 cm"})
        self._apply(preview.context["token"])
        self.first.refresh_from_db()
        self.assertEqual(self.first.description,"First artist paragraph.\nSecond artist paragraph.")
        self.assertEqual(self.first.dimensions,"45 × 70 cm")

    def _quick(self, *, artwork=None, client=None, **changes):
        from gallery.catalogue_intake import _version
        item = artwork or self.first
        values = {
            "mode": "quick_preview",
            "artwork_slug": item.slug,
            "record_version": _version(item),
            "description": "", "medium": "", "dimensions": "", "year": "",
        }
        values.update(changes)
        return (client or self.staff).post("/ops/catalogue/intake/", values)

    def test_quick_entry_lists_missing_sale_artworks_without_exposing_secrets(self):
        page = self.staff.get("/ops/catalogue/intake/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Quick verified entry")
        self.assertContains(page, "Rooted in Home")
        self.assertContains(page, "A Life in Colour")
        self.assertContains(page, 'name="mode" value="quick_preview"', count=2)
        self.assertIn("no-store", page["Cache-Control"])
        self.assertEqual(page["X-Robots-Tag"], "noindex, nofollow")
        self.assertNotContains(page, 'name="price"')
        self.assertNotContains(page, 'name="inventory"')
        hidden = Artwork.objects.create(
            title="Retired archive", slug="retired-archive", for_sale=False,
            description="", medium="", dimensions="", year=""
        )
        page = self.staff.get("/ops/catalogue/intake/")
        self.assertNotContains(page, "Retired archive")
        self.assertEqual(self.unprivileged.post(
            "/ops/catalogue/intake/", {"mode":"quick_preview"}
        ).status_code, 403)

    def test_quick_entry_uses_same_preview_and_audit_as_csv(self):
        preview = self._quick(
            description="The gallery has confirmed the original description.",
            medium="Acrylic on canvas", dimensions="60 × 90 cm", year="2023",
            price="1", inventory="999", artist_name="FAKE",
        )
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(len(preview.context["changes"]), 1)
        self.assertContains(preview, "Review 1 artwork")
        self.assertContains(preview, "60 × 90 cm")
        self.assertNotIn("price", preview.context["changes"][0]["changes"])
        self.assertEqual(ArtworkContentChange.objects.count(), 0)
        self.first.refresh_from_db()
        self.assertEqual(self.first.medium, "")
        self.assertEqual(self._apply(preview.context["token"]).status_code, 302)
        self.first.refresh_from_db()
        self.assertEqual(self.first.description, "The gallery has confirmed the original description.")
        self.assertEqual(self.first.dimensions, "60 × 90 cm")
        self.assertEqual(self.first.year, "2023")
        self.assertEqual(self.first.price, Decimal("2100.00"))
        self.assertEqual(self.first.inventory, 1)
        self.assertEqual(ArtworkContentImport.objects.count(), 1)
        self.assertEqual(ArtworkContentChange.objects.get().artwork, self.first)
        self.assertEqual(self._apply(preview.context["token"]).status_code, 200)

    def test_quick_entry_stale_review_and_other_editor_are_rejected(self):
        preview = self._quick(medium="Artist verified acrylic").context["token"]
        self.first.subtitle = "Another editor updated this artwork"
        self.first.save(update_fields=["subtitle", "updated_at"])
        response = self._apply(preview)
        self.assertContains(response, "changed in Wagtail")
        self.assertEqual(ArtworkContentImport.objects.count(), 0)
        new_preview = self._quick(medium="Artist verified acrylic").context["token"]
        rejected = self._apply(new_preview, client=self.second_staff)
        self.assertContains(rejected, "different staff account")
        self.first.refresh_from_db()
        self.assertEqual(self.first.medium, "")

    def test_quick_entry_cannot_overwrite_facts_or_save_unverified_values(self):
        self.first.medium = "Oil on linen"
        self.first.save(update_fields=["medium", "updated_at"])
        rejected = self._quick(medium="Acrylic")
        self.assertContains(rejected, "already has a different value")
        self.assertEqual(ArtworkContentImport.objects.count(), 0)
        for field, value, fragment in (
            ("dimensions", "guessing dimensions", "measured value"),
            ("year", "3000", "plausible"),
        ):
            result = self._quick(**{field: value})
            self.assertContains(result, fragment)
        empty = self._quick()
        self.assertContains(empty, "No new information to apply")
        self.assertEqual(ArtworkContentImport.objects.count(), 0)

    def test_whitespace_only_legacy_fields_can_be_completed_not_overwritten(self):
        self.first.medium="  "
        self.first.description="  \t"
        self.first.save(update_fields=["medium", "description", "updated_at"])
        page = self.staff.get("/ops/catalogue/intake/")
        row = next(row for row in page.context["quick_artworks"]
                   if row["artwork"].pk == self.first.pk)
        self.assertTrue(row["missing"]["description"])
        self.assertTrue(row["missing"]["medium"])
        preview = self._quick(medium="Acrylic on canvas",
                              description="Artist confirmed original description.")
        self.assertEqual(preview.status_code, 200)
        self.assertIn("medium", preview.context["changes"][0]["changes"])
        self.assertEqual(self._apply(preview.context["token"]).status_code, 302)
        audit = ArtworkContentChange.objects.get()
        self.assertEqual(audit.before["medium"], "  ")
        self.assertEqual(audit.after["medium"], "Acrylic on canvas")
        self.first.refresh_from_db()
        self.assertEqual(self.first.medium, "Acrylic on canvas")

    def test_csv_spreadsheet_formula_is_escaped_on_export(self):
        art=Artwork.objects.create(
            title='=HYPERLINK("https://bad.invalid")',
            slug="formula-artwork",
            sku="@SUM(A1:A2)",for_sale=False,
        )
        rows=self._template()
        matched=next(row for row in rows[1:] if row[0]==art.slug)
        self.assertTrue(matched[1].startswith("'="))
        self.assertTrue(matched[2].startswith("'@"))
