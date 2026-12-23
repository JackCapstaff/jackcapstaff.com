import importlib
import importlib.util
import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch


class PublicRelaunchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        exists = os.path.exists

        def without_rehearsal_app(path):
            if str(path).replace("\\", "/").endswith("/rehearsal_schedule/app.py"):
                return False
            return exists(path)

        with patch.dict(os.environ, {"DATABASE_URL": "sqlite:///:memory:", "SECRET_KEY": "test-key"}), \
                patch("os.path.exists", side_effect=without_rehearsal_app):
            cls.site = importlib.import_module("app")
        cls.app = cls.site.app
        cls.app.config.update(TESTING=True)

    def setUp(self):
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.site.db.drop_all()
        self.site.db.create_all()
        self.user = self.site.User(username="editor", email="editor@example.invalid", role="editor")
        self.user.set_password("test")
        self.site.db.session.add(self.user)
        self.site.db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        self.site.db.session.remove()
        self.ctx.pop()

    def login(self):
        from flask import g
        g.pop("_login_user", None)
        with self.client.session_transaction() as session:
            session["_user_id"] = str(self.user.id)
            session["_fresh"] = True

    def test_retired_quiz_routes_do_not_delete_existing_tables(self):
        from sqlalchemy import inspect, text

        self.site.db.session.execute(text("CREATE TABLE quiz_retained_test (id INTEGER PRIMARY KEY)"))
        self.site.db.session.execute(text("INSERT INTO quiz_retained_test (id) VALUES (42)"))
        self.site.db.session.commit()
        self.site.db.create_all()
        self.assertIn("quiz_retained_test", inspect(self.site.db.engine).get_table_names())
        self.assertEqual(self.site.db.session.execute(text("SELECT id FROM quiz_retained_test")).scalar(), 42)
        for path in ("/quiz", "/quiz/", "/quiz/auth/login", "/quiz/admin/", "/quiz/test/", "/quiz/results/",
                     "/quiz_app", "/quiz_app/", "/assets/quiz/quiz.js"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)
        self.site.db.session.execute(text("DROP TABLE quiz_retained_test"))
        self.site.db.session.commit()

    def test_home_and_concerts_show_published_upcoming_events_only(self):
        now = datetime.utcnow()
        for title, days, published in (
            ("Public Concert", 10, True), ("Private Draft", 10, False), ("Past Concert", -10, True),
        ):
            self.site.db.session.add(self.site.Event(
                title=title, slug=title.lower().replace(" ", "-"), event_date=now + timedelta(days=days),
                published=published, author_id=self.user.id,
            ))
        self.site.db.session.commit()
        for path in ("/", "/concerts"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"Public Concert", response.data)
            self.assertNotIn(b"Private Draft", response.data)
            self.assertNotIn(b"Past Concert", response.data)
        home = self.client.get("/")
        self.assertIn(b"Music without boundaries.", home.data)
        self.assertIn(b'href="/concerts"', home.data)
        self.assertNotIn(b">Learning<", home.data)
        self.assertIn(b"https://www.jackcapstaff.com/", home.data)
        self.assertIn(b"/concerts", self.client.get("/sitemap.xml").data)

    def test_unpublished_news_is_private_but_editors_can_preview(self):
        article = self.site.NewsItem(
            title="Draft article", slug="draft-article", content="Private draft text",
            published=False, author_id=self.user.id,
        )
        self.site.db.session.add(article)
        self.site.db.session.commit()
        self.assertEqual(self.client.get("/news/draft-article").status_code, 404)
        self.assertNotIn(b"draft-article", self.client.get("/sitemap.xml").data)
        self.login()
        response = self.client.get("/news/draft-article")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"noindex, nofollow", response.data)

    def test_public_page_copy_and_news_summaries(self):
        response = self.client.get("/")
        self.assertIn(b'href="#explore" class="more scrolly"', response.data)
        self.assertIn(b'id="explore"', response.data)
        self.assertIn(b'aria-label="Shopping cart"', response.data)
        banner = response.data.split(b'<section id="banner">', 1)[1].split(b"</section>", 1)[0]
        self.assertIn(b'Discuss a project</a>', banner)
        self.assertIn(b'Watch performances</a>', banner)
        self.assertLess(banner.index(b'Discuss a project'), banner.index(b'Watch performances'))
        self.assertIn(b'id="projects"', response.data)
        self.assertIn(b'Derwent Brass at the Royal Albert Hall', response.data)
        self.assertIn(b'Black Diamonds', response.data)
        self.assertIn(b'The Snow Queen', response.data)
        self.assertIn(b'enquiry=conducting', response.data)
        self.assertIn(b'enquiry=music', response.data)
        for image in ("royal-albert-hall-conducting.jpg", "jack-capstaff-speaking.jpg", "snow-queen-preview.jpg"):
            self.assertEqual(self.client.get("/images/" + image).status_code, 200)
        self.assertIn(b'<option value="music" selected>', self.client.get("/contact?enquiry=music").data)
        self.assertIn(b'<option value="conducting" selected>', self.client.get("/contact?enquiry=conducting").data)

        response = self.client.get("/Media")
        self.assertIn(b"Watch, listen and explore the music behind the projects.", response.data)
        self.assertIn(b"Featured work", response.data)
        self.assertIn(b"watch?v=OgF88qrOO1w", response.data)
        self.assertEqual(self.client.get("/images/jack-capstaff-conducting-stage.jpg").status_code, 200)
        self.assertNotIn(b"Add a block with a photo", response.data)
        self.assertIn(b"No products are available here yet", self.client.get("/shop").data)

        self.assertIn(b"No news articles yet.", self.client.get("/News").data)
        self.site.db.session.add(self.site.NewsItem(
            title="News with formatted content", slug="formatted-news",
            content="<p>First paragraph</p><p>Second paragraph</p>", published=True, author_id=self.user.id,
        ))
        self.site.db.session.commit()
        response = self.client.get("/News")
        self.assertIn(b"First paragraph Second paragraph", response.data)
        self.assertNotIn(b"<p><p>First paragraph", response.data)

    def test_homepage_keeps_published_cms_content_and_testimonials(self):
        self.site.db.session.add_all([
            self.site.PageContent(page="home", section="hero", title="CMS home block",
                                  content="<p>Published home content</p>", published=True, author_id=self.user.id),
            self.site.PageContent(page="home", section="featured", title="Unpublished block",
                                  published=False, author_id=self.user.id),
            self.site.Testimonial(author="Collaborator", quote="Published testimonial",
                                  published=True, author_id=self.user.id),
            self.site.Testimonial(author="Private", quote="Unpublished testimonial",
                                  published=False, author_id=self.user.id),
        ])
        self.site.db.session.commit()
        home = self.client.get("/").data
        self.assertIn(b"CMS home block", home)
        self.assertIn(b"Published testimonial", home)
        self.assertNotIn(b"Unpublished block", home)
        self.assertNotIn(b"Unpublished testimonial", home)

    def test_public_items_use_labelled_images_only_when_missing(self):
        event = self.site.Event(title="Concert", slug="concert", event_date=datetime.utcnow() + timedelta(days=10),
                                published=True, author_id=self.user.id)
        article = self.site.NewsItem(title="News", slug="news-test", content="Article",
                                     published=True, author_id=self.user.id)
        product = self.site.Product(title="Music", slug="music-test", published=True,
                                    has_pdf=False, has_print=True, price_print_cents=500, author_id=self.user.id)
        self.site.db.session.add_all([event, article, product])
        self.site.db.session.commit()
        for path in ("/", "/concerts", "/News", "/news/news-test", "/shop", "/shop/music-test"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(b"Illustrative performance photograph", response.data)
        event.featured_image = "/images/event-specific.jpg"
        article.featured_image = "/images/news-specific.jpg"
        product.cover_image_url = "/images/cover-specific.jpg"
        self.site.db.session.commit()
        for path, image in (("/concerts", b"event-specific.jpg"), ("/News", b"news-specific.jpg"),
                            ("/news/news-test", b"news-specific.jpg"), ("/shop", b"cover-specific.jpg"),
                            ("/shop/music-test", b"cover-specific.jpg")):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertIn(image, response.data)
                self.assertNotIn(b"Illustrative performance photograph", response.data)

    def test_editing_news_preserves_existing_shareable_url(self):
        article = self.site.NewsItem(
            title="Original title", slug="original-title", content="Story",
            published=True, author_id=self.user.id,
        )
        self.site.db.session.add(article)
        self.site.db.session.commit()
        self.login()
        response = self.client.post(f"/admin/news/{article.id}/edit", data={
            "title": "New title", "content": "Updated story", "published": "on",
        })
        self.assertEqual(response.status_code, 302)
        response = self.client.get("/news/original-title")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"New title", response.data)
        self.assertIn(b'https://www.jackcapstaff.com/news/original-title', response.data)

    def test_year_review_template_does_not_create_or_publish_an_article(self):
        self.login()
        response = self.client.get("/admin/news/create?template=year-in-music-2026")
        self.assertEqual(response.status_code, 200)
        self.assertIn("2026 – A Year in Music".encode(), response.data)
        self.assertEqual(self.site.NewsItem.query.count(), 0)
        self.assertNotIn(b'name="published" checked', response.data)

    def test_public_page_and_product_metadata(self):
        self.site.db.session.add(self.site.Product(
            title="Concert Piece", slug="concert-piece", description="Music for brass",
            published=True, author_id=self.user.id,
        ))
        self.site.db.session.commit()
        for path, canonical in (
            ("/Biography.html", "/Biography"),
            ("/Media.html", "/Media"),
            ("/Publishing.html", "/publishing"),
            ("/Shop", "/shop"),
            ("/shop/concert-piece", "/shop/concert-piece"),
            ("/Contact.html", "/contact"),
        ):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(f'href="https://www.jackcapstaff.com{canonical}"'.encode(), response.data)
                self.assertIn(b'<meta name="description"', response.data)
        response = self.client.get("/shop/concert-piece")
        self.assertIn(b'content="Music for brass"', response.data)
        self.assertIn(b'property="og:type" content="product"', response.data)

    def test_relaunch_import_previews_then_preserves_existing_biography(self):
        old = self.site.PageContent(page="biography", section="old", title="Old biography",
                                    content="<p>Existing content</p>", published=True, author_id=self.user.id)
        self.site.db.session.add(old)
        self.site.db.session.commit()
        runner = self.app.test_cli_runner()
        args = ["prepare-relaunch-content", "--author-id", str(self.user.id)]
        preview = runner.invoke(args=args)
        self.assertEqual(preview.exit_code, 0, preview.output)
        self.assertIn("Preview only; no content blocks changed", preview.output)
        self.assertTrue(old.published)
        self.assertEqual(self.site.PageContent.query.count(), 1)

        result = runner.invoke(args=args + ["--apply"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.site.db.session.refresh(old)
        self.assertFalse(old.published)
        self.assertEqual(old.content, "<p>Existing content</p>")
        home = self.client.get("/")
        self.assertIn(b"Career highlights", home.data)
        self.assertIn(b"Derby Concert Orchestra", home.data)
        bio = self.client.get("/Biography")
        self.assertIn(b"Projects in development", bio.data)
        self.assertIn(b"Derwent Brass", bio.data)
        self.assertNotIn(b"Existing content", bio.data)
        second = runner.invoke(args=args + ["--apply"])
        self.assertNotEqual(second.exit_code, 0)
        self.assertIn("already exist", second.output)
        self.assertEqual(self.site.PageContent.query.filter_by(page="biography", section="old").one().content,
                         "<p>Existing content</p>")

    def test_conducting_enquiry_and_contact_form(self):
        response = self.client.get("/contact?enquiry=conducting")
        self.assertIn(b'value="conducting" selected', response.data)
        with self.client.session_transaction() as session:
            token = session["contact_form_token"]
            session["contact_form_rendered_at"] -= 5
            rendered_at = session["contact_form_rendered_at"]
        with patch.object(self.site, "send_contact_email", return_value=(True, "")) as send:
            response = self.client.post("/contact", data={
                "contact_form_token": token, "contact_rendered_at": rendered_at,
                "enquiry": "conducting", "demo-name": "Test", "demo-email": "test@example.invalid",
                "demo-message": "Workshop details",
            })
        self.assertEqual(response.status_code, 302)
        message = self.site.ContactMessage.query.one()
        self.assertIn("Enquiry: Conducting, workshops or consultancy", message.message)
        self.assertIn("Workshop details", message.message)
        send.assert_called_once()

    def test_publishing_storefront_preserves_quote_routes(self):
        from io import BytesIO
        from pypdf import PdfWriter

        writer = PdfWriter()
        writer.add_blank_page(width=595, height=842)
        document = BytesIO()
        writer.write(document)
        document.seek(0)
        response = self.client.get("/publishing")
        self.assertIn(b"Music printing for scores and parts", response.data)
        self.assertIn(b'href="#quote-workspace"', response.data)
        self.assertIn(b'does not retain the uploaded files', response.data)
        self.assertIn(b'id="publishing-form"', response.data)
        self.assertIn(b'action="/publishing/pay"', response.data)
        self.assertEqual(self.client.get("/Publishing.html").status_code, 200)
        preview = self.client.post("/publishing/preview", data={
            "score_pdfs": (document, "score.pdf"),
            "item_qty": "2", "item_preset": "custom",
            "item_print_type": "A4 Double-sided", "item_binding": "None", "item_acetate": "None",
        }, content_type="multipart/form-data")
        self.assertEqual(preview.status_code, 200, preview.get_data(as_text=True))
        self.assertEqual(preview.json["quote"]["files_count"], 1)
        self.assertEqual(preview.json["quote_payload"]["items"][0]["qty"], 2)

    def test_bitesize_import_publication_and_enquiries(self):
        runner = self.app.test_cli_runner()
        args = ["prepare-bitesize-content", "--author-id", str(self.user.id)]
        preview = runner.invoke(args=args)
        self.assertEqual(preview.exit_code, 0, preview.output)
        self.assertEqual(self.site.PageContent.query.filter_by(page="bitesize-production").count(), 0)
        result = runner.invoke(args=args + ["--apply"])
        self.assertEqual(result.exit_code, 0, result.output)
        home = self.client.get("/bitesize/")
        self.assertEqual(home.status_code, 200)
        for title in ("The Snow Queen", "Peter and the Wolf", "The Nutcracker", "Bitesize Broadway",
                      "Wicked", "Sweet Charity", "Música de los Muertos"):
            self.assertIn(title.encode(), home.data)
        self.assertIn(b"Got an idea?", home.data)
        detail = self.client.get("/bitesize/the-snow-queen/")
        self.assertEqual(detail.status_code, 200)
        self.assertIn(b"Charlotte Capstaff", detail.data)
        self.assertIn(b"Approximately 30 minutes", detail.data)
        self.assertIn(b"Brass band and vocalists", detail.data)
        self.assertIn(b"https://www.youtube.com/embed/OgF88qrOO1w", detail.data)
        self.assertIn(b"https://i.ytimg.com/vi/OgF88qrOO1w/hqdefault.jpg", detail.data)
        for slug, filename in (
            ("peter-and-the-wolf", "bitesize-peter-wolf.jpg"),
            ("the-nutcracker", "bitesize-nutcracker.jpg"),
            ("bitesize-broadway", "bitesize-broadway.jpg"),
            ("wicked", "bitesize-wicked.jpg"),
        ):
            with self.subTest(slug=slug):
                detail = self.client.get(f"/bitesize/{slug}/")
                self.assertIn(f"/images/{filename}".encode(), detail.data)
                self.assertIn(b"AI-generated illustration", detail.data)
                self.assertIn(f"/images/{filename}".encode(), home.data)
                self.assertEqual(self.client.get("/images/" + filename).status_code, 200)
        nutcracker = self.site.PageContent.query.filter_by(page="bitesize-production", section="the-nutcracker").one()
        nutcracker.image_url = "https://example.com/custom.jpg"
        self.site.db.session.commit()
        detail = self.client.get("/bitesize/the-nutcracker/")
        self.assertIn(b"https://example.com/custom.jpg", detail.data)
        self.assertNotIn(b"AI-generated illustration", detail.data)
        self.assertNotIn(b"bitesize-nutcracker.jpg", detail.data)
        self.assertNotIn(b"Available music", detail.data)
        self.assertIn(b"/bitesize/the-snow-queen/", self.client.get("/sitemap.xml").data)
        self.assertIn(b"I would like to enquire about The Snow Queen.",
                      self.client.get("/contact?enquiry=bitesize&production=The+Snow+Queen").data)
        draft = self.site.PageContent.query.filter_by(page="bitesize-production", section="wicked").one()
        draft.published = False
        self.site.db.session.commit()
        self.assertEqual(self.client.get("/bitesize/wicked/").status_code, 404)
        self.assertNotIn(b"/bitesize/wicked/", self.client.get("/sitemap.xml").data)
        self.assertNotEqual(runner.invoke(args=args + ["--apply"]).exit_code, 0)

    def test_bitesize_editor_permissions_validation_and_product_visibility(self):
        product = self.site.Product(title="Licensed score", slug="licensed-score", published=True,
                                    has_pdf=True, has_print=False, author_id=self.user.id)
        self.site.db.session.add(product)
        self.site.db.session.commit()
        self.assertIn(self.client.get("/bitesize/manage/").status_code, (302, 401))
        self.login()
        self.assertEqual(self.client.get("/bitesize/manage/new/").status_code, 200)
        with self.client.session_transaction() as session:
            token = session["bitesize_form_token"]
        values = {"form_token": token, "title": "New show", "slug": "new-show", "category": "classics",
                  "synopsis": "A story", "products": str(product.id), "order": "1", "published": "on"}
        self.assertEqual(self.client.post("/bitesize/manage/new/", data={**values, "form_token": "bad"}).status_code, 400)
        self.assertEqual(self.client.post("/bitesize/manage/new/", data={**values, "image_url": "javascript:alert(1)"}).status_code, 400)
        self.assertEqual(self.client.post("/bitesize/manage/new/", data={**values, "youtube_url": "https://example.com/video"}).status_code, 400)
        self.assertEqual(self.client.post("/bitesize/manage/new/", data={**values, "slug": "manage"}).status_code, 400)
        self.assertEqual(self.client.post("/bitesize/manage/new/", data=values).status_code, 302)
        self.assertIn(b"Licensed score", self.client.get("/bitesize/new-show/").data)
        product.published = False
        self.site.db.session.commit()
        self.assertNotIn(b"Licensed score", self.client.get("/bitesize/new-show/").data)
        block = self.site.PageContent.query.filter_by(page="bitesize-production", section="new-show").one()
        edit_url = f"/bitesize/manage/{block.id}/edit/"
        self.assertNotIn(b"New show", self.client.get("/admin/pages").data)
        self.assertEqual(self.client.get(f"/admin/pages/{block.id}/edit").location, edit_url)
        self.assertEqual(self.client.post(f"/admin/pages/{block.id}/delete").status_code, 404)
        self.user.role = "admin"
        self.site.db.session.commit()
        self.login()
        self.assertEqual(self.client.post("/admin/api/page-content", json={
            "page": "bitesize-production", "section": "new-show", "content": "invalid",
        }).status_code, 400)
        self.assertIn(b"Licensed score (unavailable)", self.client.get(edit_url).data)
        with self.client.session_transaction() as session:
            values["form_token"] = session["bitesize_form_token"]
        self.assertEqual(self.client.post(edit_url, data=values).status_code, 302)
        product.published = True
        self.site.db.session.commit()
        self.assertIn(b"Licensed score", self.client.get("/bitesize/new-show/").data)
        product.published = False
        self.site.db.session.commit()
        self.assertEqual(self.client.post("/bitesize/manage/new/", data={**values, "slug": "another-show"}).status_code, 400)
        self.user.role = "viewer"
        self.site.db.session.commit()
        from flask import g
        g.pop("_login_user", None)
        self.assertEqual(self.client.get("/bitesize/manage/").status_code, 403)

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "Playwright is not installed")
    def test_homepage_and_concerts_fit_mobile_and_desktop(self):
        from bitesize_content import prepare_import
        prepare_import(self.site.db, self.site.PageContent, self.user, apply=True)
        from playwright.sync_api import Error, expect, sync_playwright
        from urllib.parse import urlsplit

        with sync_playwright() as playwright:
            try:
                browser = playwright.chromium.launch(headless=True, channel="chrome")
            except Error as error:
                self.skipTest(f"Chrome is unavailable: {error}")
            try:
                for width, height in ((375, 812), (1440, 900)):
                    with self.subTest(width=width):
                        context = browser.new_context(viewport={"width": width, "height": height})

                        def route_request(route):
                            parsed = urlsplit(route.request.url)
                            if parsed.hostname != "relaunch.test":
                                route.abort()
                                return
                            path = parsed.path + (("?" + parsed.query) if parsed.query else "")
                            response = self.client.open(path, method=route.request.method)
                            route.fulfill(status=response.status_code, body=response.data,
                                          headers={"content-type": response.content_type})
                            response.close()

                        context.route("**/*", route_request)
                        page = context.new_page()
                        for path in ("/", "/concerts", "/publishing", "/bitesize/", "/Media", "/News", "/shop", "/contact", "/Biography"):
                            page.goto("https://relaunch.test" + path)
                            self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                        for path, selector in (("/", "#explore-heading"), ("/bitesize/", "#productions h2"),
                                               ("/bitesize/the-nutcracker/", ".bitesize-detail h2"),
                                               ("/publishing", "#printing-services-heading"),
                                               ("/Media", ".media-card h3"), ("/contact", "section h3"),
                                               ("/concerts", ".concert-list, section .inner p"),
                                               ("/News", "section .inner p"),
                                               ("/shop", "section .inner p")):
                            page.goto("https://relaunch.test" + path)
                            bounds = page.locator(selector).first.bounding_box()
                            self.assertIsNotNone(bounds)
                            self.assertLess(bounds["y"], height, f"{path}: first content is below the viewport")
                        page.goto("https://relaunch.test/bitesize/")
                        track = page.locator("#bitesize-featured-track")
                        self.assertEqual(track.locator(".bitesize-carousel-card").count(), 7)
                        generated = track.locator('img[src="/images/bitesize-peter-wolf.jpg"]')
                        generated.scroll_into_view_if_needed()
                        page.wait_for_function(
                            "() => { const image = document.querySelector('#bitesize-featured-track img[src=\"/images/bitesize-peter-wolf.jpg\"]'); return image && image.complete && image.naturalWidth > 0; }"
                        )
                        controls = page.locator(".bitesize-carousel-controls")
                        self.assertTrue(controls.is_visible())
                        self.assertTrue(controls.get_by_role("button", name="Previous").is_disabled())
                        controls.get_by_role("button", name="Next").click()
                        page.wait_for_function("document.getElementById('bitesize-featured-track').scrollLeft > 0")
                        expect(controls.get_by_role("button", name="Previous")).to_be_enabled()
                        page.goto("https://relaunch.test/")
                        self.assertTrue(page.get_by_role("heading", name="Music without boundaries.").is_visible())
                        page.wait_for_function(
                            "() => Number(getComputedStyle(document.querySelector('#banner'), '::after').opacity) < 0.1",
                            timeout=3000,
                        )
                        self.assertEqual(page.locator(".hero-lead").evaluate(
                            "(element) => getComputedStyle(element).textTransform"), "none")
                        self.assertTrue(page.locator(".home-project img").first.evaluate(
                            "(image) => image.complete && image.naturalWidth > 0"))
                        for image in (".home-project img", ".home-introduction img"):
                            for item in page.locator(image).all():
                                item.scroll_into_view_if_needed()
                                page.wait_for_function(
                                    "(src) => { const image = Array.from(document.images).find(item => item.getAttribute('src') === src); return image && image.complete && image.naturalWidth > 0; }",
                                    arg=item.get_attribute("src"),
                                )
                        self.assertTrue(page.get_by_role("link", name="Discuss a project").first.is_visible())
                        context.close()
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
