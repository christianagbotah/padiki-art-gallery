import csv
import io
from decimal import Decimal
from types import SimpleNamespace
from django.contrib.auth.models import User, Permission
from django.test import Client, TestCase
from gallery.catalogue_quality import assess_artwork
from gallery.models import Artwork, Order


class CatalogueQualityDeskTests(TestCase):
    def setUp(self):
        opts={"HTTP_HOST":"padikiartgallery.com","HTTP_X_FORWARDED_PROTO":"https"}
        self.public=Client(**opts)
        self.editor=Client(**opts)
        self.no_permission=Client(**opts)
        self.user=User.objects.create_user(
            username="art-editor",email="editor@example.invalid",password="test-only",
            is_staff=True,
        )
        self.user.user_permissions.add(Permission.objects.get(
            codename="change_artwork",content_type__app_label="gallery"
        ))
        self.editor.force_login(self.user)
        self.other=User.objects.create_user(
            username="unpermitted-staff",password="test-only",is_staff=True
        )
        self.no_permission.force_login(self.other)
        self.work=Artwork.objects.create(
            title="Roots of Home",slug="roots-of-home",category="culture",
            artist_name="Padiki Artist",sku="PAD-ROOTS-001",
            price=Decimal("2150.00"),inventory=1,for_sale=True,available=True,
        )
        self.complete_except_photo=Artwork.objects.create(
            title="Confirmed Work",slug="confirmed-work",category="abstract",
            artist_name="Padiki Artist",sku="PAD-ABS-001",medium="Acrylic on canvas",
            dimensions="60 × 90 cm",year="2024",description="Artist-verified original painting.",
            price=Decimal("2500.00"),inventory=1,for_sale=True,available=True,
        )
        self.placeholder=Artwork.objects.create(
            title="Gallery-only Placeholder",slug="gallery-placeholder",
            for_sale=False,available=False,inventory=0,price=None,category="other",
        )

    def test_only_authorised_gallery_editor_can_read_private_dashboard(self):
        self.assertEqual(self.public.get("/ops/catalogue/").status_code,302)
        self.assertEqual(self.no_permission.get("/ops/catalogue/").status_code,403)
        staff=self.editor.get("/ops/catalogue/")
        self.assertEqual(staff.status_code,200)
        self.assertContains(staff,"Give every artwork")
        self.assertContains(staff,"Roots of Home")
        self.assertContains(staff,"Confirmed Work")
        self.assertNotContains(staff,"Gallery-only Placeholder")
        self.assertIn("no-store",staff["Cache-Control"])
        self.assertEqual(staff["X-Robots-Tag"],"noindex, nofollow")

    def test_private_csv_export_with_authorisation_and_spreadsheet_safety(self):
        self.assertEqual(self.public.get("/ops/catalogue/export/").status_code,302)
        self.assertEqual(self.no_permission.get("/ops/catalogue/export/").status_code,403)
        item=Artwork.objects.create(
            title='=HYPERLINK("https://evil.invalid")',
            slug="formula-text",sku="@SUM(A1:A2)",
            for_sale=True,price=Decimal("1999.00"),inventory=1
        )
        response=self.editor.get("/ops/catalogue/export/?status=all")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response["X-Robots-Tag"],"noindex, nofollow")
        self.assertIn("no-store",response["Cache-Control"])
        self.assertIn("attachment;",response["Content-Disposition"])
        decoded=response.content.decode("utf-8-sig")
        records=list(csv.DictReader(io.StringIO(decoded)))
        self.assertEqual(len(records),4)
        line=next(row for row in records if row["Artwork title"].startswith("'=HYPERLINK"))
        self.assertTrue(line["Artwork code"].startswith("'@SUM"))
        self.assertIn(f"/admin/snippets/gallery/artwork/edit/{item.pk}/",line["Wagtail artwork editor URL"])
        self.assertNotIn("customer@example.invalid",decoded)

    def test_missing_field_counts_are_transparent_and_no_invented_scores(self):
        view=self.editor.get("/ops/catalogue/")
        self.assertEqual(view.context["sellable_count"],2)
        self.assertEqual(view.context["attention_count"],2)
        self.assertEqual(view.context["complete_count"],0)
        fields={item["key"]:item["count"] for item in view.context["missing_fields"]}
        self.assertEqual(fields["image"],2)
        self.assertEqual(fields["description"],1)
        self.assertEqual(fields["medium"],1)
        self.assertEqual(fields["dimensions"],1)
        self.assertEqual(fields["year"],1)
        self.assertEqual(fields["sku"],0)
        self.assertIn("/admin/snippets/gallery/artwork/edit/",
                      view.content.decode())

    def test_field_presence_is_not_certification_or_verified_provenance(self):
        dummy=SimpleNamespace(
            image=object(),image_id=123,
            description="A statement from gallery",medium="Acrylic",
            dimensions="40 × 50 cm",year="2024",sku="PAD-TEST",
            artist_name="Attribution Pending Confirmation",
            price=Decimal("2000"),sale_price=None,for_sale=True,inventory=1,
            pk=123,
        )
        result=assess_artwork(dummy)
        self.assertEqual(result["completed"],7)
        self.assertEqual(result["missing"],[])
        self.assertIn("facts still need review",result["missing_label"])
        self.assertEqual(result["flags"],[])

    def test_filters_search_pagination_and_gallery_only_records(self):
        incomplete=self.editor.get("/ops/catalogue/?status=needs_details")
        self.assertEqual(incomplete.context["total_matching"],2)
        complete=self.editor.get("/ops/catalogue/?status=complete")
        self.assertEqual(complete.context["total_matching"],0)
        gallery=self.editor.get("/ops/catalogue/?status=gallery_only")
        self.assertEqual(gallery.context["total_matching"],0)
        self.assertNotContains(gallery,"Gallery-only Placeholder")
        self.assertNotContains(gallery,"Roots of Home")
        placeholders=self.editor.get("/ops/catalogue/?status=legacy_placeholders")
        self.assertContains(placeholders,"Gallery-only Placeholder")
        search=self.editor.get("/ops/catalogue/?status=all&q=PAD-ROOTS-001")
        self.assertEqual(search.context["total_matching"],1)
        self.assertContains(search,"Roots of Home")
        invalid=self.editor.get("/ops/catalogue/?status=__fake__")
        self.assertEqual(invalid.context["status"],"active")
        for i in range(23):
            Artwork.objects.create(
                title=f"Work {i:03d}",slug=f"work-{i:03d}",sku=f"PAD-{i:03d}",
                price=Decimal("600"),for_sale=True
            )
        page=self.editor.get("/ops/catalogue/?status=for_sale")
        self.assertEqual(page.context["total_matching"],25)
        self.assertContains(page,"page=2")
        second=self.editor.get("/ops/catalogue/?status=for_sale&page=2")
        self.assertEqual(len(second.context["items"]),5)

    def test_all_real_artworks_default_to_review_including_display_only(self):
        from io import BytesIO
        from django.core.files.base import ContentFile
        from PIL import Image
        from wagtail.images import get_image_model
        buf=BytesIO()
        Image.new("RGB",(80,110),(120,94,67)).save(buf,"PNG")
        picture=get_image_model().objects.create(
            title="Portfolio painting photograph",
            file=ContentFile(buf.getvalue(), name="gallery-display.png")
        )
        display=Artwork.objects.create(
            title="Portfolio Painting", slug="portfolio-painting",
            category="culture", image=picture,
            price=None, for_sale=False, inventory=0, available=False,
            legacy_wp_id=9999
        )
        default=self.editor.get("/ops/catalogue/")
        self.assertEqual(default.status_code,200)
        self.assertEqual(default.context["status"],"active")
        self.assertEqual(default.context["active_count"],3)
        self.assertEqual(default.context["sellable_count"],2)
        self.assertEqual(default.context["display_count"],1)
        self.assertEqual(default.context["legacy_placeholder_count"],1)
        self.assertEqual(default.context["attention_count"],3)
        self.assertContains(default,"Portfolio Painting")
        self.assertContains(default,"Gallery-only display")
        self.assertNotContains(default,"Gallery-only Placeholder")
        self.assertContains(default,"Review legacy records")
        self.assertContains(default,"gallery-display")

        filtered=self.editor.get("/ops/catalogue/?status=gallery_only")
        self.assertEqual(filtered.context["total_matching"],1)
        self.assertContains(filtered,"Portfolio Painting")
        self.assertNotContains(filtered,"Gallery-only Placeholder")

        placeholders=self.editor.get("/ops/catalogue/?status=legacy_placeholders")
        self.assertEqual(placeholders.context["total_matching"],1)
        self.assertContains(placeholders,"Gallery-only Placeholder")
        self.assertNotContains(placeholders,"Portfolio Painting")
        all_records=self.editor.get("/ops/catalogue/?status=all")
        self.assertEqual(all_records.context["total_matching"],4)

        # A historical display must not appear in the commerce-only shop.
        self.assertNotContains(self.public.get("/shop/"),"Portfolio Painting")
        self.assertContains(self.public.get("/artworks/"),"Portfolio Painting")

        csv_response=self.editor.get("/ops/catalogue/export/")
        records=list(csv.DictReader(io.StringIO(csv_response.content.decode("utf-8-sig"))))
        self.assertEqual(len(records),3)
        self.assertNotIn("Gallery-only Placeholder",[r["Artwork title"] for r in records])

    def test_historic_non_sale_placeholder_is_not_indexable(self):
        from gallery.sitemaps import ArtworkSitemap
        self.assertNotIn(self.placeholder.pk,
                         list(ArtworkSitemap().items().values_list("pk",flat=True)))
        page=self.public.get("/artwork/gallery-placeholder/")
        self.assertEqual(page.status_code,200)
        self.assertContains(page,'name="robots" content="noindex, follow"')

    def test_sale_issues_separated_from_missing_content(self):
        self.work.price=None
        self.work.inventory=0
        self.work.save(update_fields=["price","inventory"])
        flagged=self.editor.get("/ops/catalogue/?status=commerce_issues")
        self.assertEqual(flagged.context["total_matching"],2)  # no primary image on both
        self.assertContains(flagged,"Missing asking price")
        self.assertContains(flagged,"No available units")
        self.assertEqual(Order.objects.count(),0)
        self.assertEqual(self.editor.post("/ops/catalogue/").status_code,405)
        self.assertEqual(Order.objects.count(),0)

    def test_wagtail_editor_updates_are_reflected_without_touching_orders(self):
        missing_before=self.editor.get("/ops/catalogue/").context["attention_count"]
        self.work.medium="Watercolour on paper"
        self.work.dimensions="45 × 30 cm"
        self.work.year="2025"
        self.work.description="Artist-confirmed statement on a specific work."
        self.work.save(update_fields=["medium","dimensions","year","description"])
        view=self.editor.get("/ops/catalogue/")
        row=next(row for row in view.context["items"] if row["artwork"].pk==self.work.pk)
        self.assertNotIn("Materials and technique",row["missing"])
        self.assertNotIn("Physical dimensions",row["missing"])
        self.assertNotIn("Creation year or period",row["missing"])
        self.assertNotIn("Artwork story / description",row["missing"])
        self.assertEqual(view.context["attention_count"],missing_before)
        public=self.public.get(f"/artwork/{self.work.slug}/")
        self.assertEqual(public.status_code,200)
        self.assertContains(public,"Watercolour on paper")
        self.assertContains(public,"45 × 30 cm")
        self.assertContains(public,"Artist-confirmed statement on a specific work.")
        self.assertNotContains(public,"The artist's statement for this original artwork is being documented.")
        self.assertEqual(Order.objects.count(),0)

    def test_one_missing_specification_does_not_falsely_suggest_both_are_missing(self):
        self.work.medium="Verified tempera on paper"
        self.work.save(update_fields=["medium"])
        page=self.public.get(f"/artwork/{self.work.slug}/")
        self.assertContains(page,"Verified tempera on paper")
        self.assertContains(page,"Awaiting verified physical measurements")
        self.assertNotContains(page,"Medium and dimensions are awaiting gallery confirmation")

    def test_missing_description_public_page_is_explicitly_provisional(self):
        public=self.public.get(f"/artwork/{self.work.slug}/")
        self.assertEqual(public.status_code,200)
        self.assertContains(public,"artist's statement for this original artwork is being documented")
        self.assertContains(public,"Medium and dimensions are awaiting gallery confirmation")
        self.assertNotContains(public,"A distinctive work from Padiki Art Gallery")
        self.assertNotContains(self.public.get("/shop/"),"Sale setup concerns")

    def test_escaped_titles_and_search_are_not_executable_html(self):
        item=Artwork.objects.create(
            title="<img src=x onerror=alert(1)>",slug="escape-work",
            price=Decimal("550"),for_sale=True
        )
        result=self.editor.get("/ops/catalogue/?status=all&q=%3Cimg")
        self.assertEqual(result.status_code,200)
        self.assertContains(result,"&lt;img src=x onerror=alert(1)&gt;",html=False)
        self.assertNotContains(result,"<img src=x onerror=alert(1)>")
