"""Concert operator controls and fully disconnected local export."""
import importlib.util
import base64
import struct
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit


@unittest.skipUnless(importlib.util.find_spec("playwright"), "Playwright is not installed")
class ConcertToolsBrowserTests(unittest.TestCase):
    def setUp(self):
        from playwright.sync_api import sync_playwright, Error
        from test_presentations import PresentationTests
        from test_presentation_import_browser import PNG
        self.png = PNG
        self.fixture = PresentationTests()
        self.fixture.setUpClass()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDownClass)
        self.addCleanup(self.fixture.tearDown)
        self.playwright = sync_playwright().start()
        self.addCleanup(self.playwright.stop)
        try:
            self.browser = self.playwright.chromium.launch(headless=True, channel="chrome")
        except Error as error:
            self.skipTest(str(error))
        self.addCleanup(self.browser.close)
        self.context = self.browser.new_context(accept_downloads=True)
        self.context.route("https://studio.test/**", self.serve)
        self.context.route("https://media.test/**", lambda route: route.fulfill(content_type="image/png",
            body=self.png, headers={"Access-Control-Allow-Origin": "*"}))
        self.page = self.context.new_page()
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        asset = self.fixture.asset()
        self.show = self.fixture.save(self.fixture.create(), [
            self.fixture.cue("Entrance", kind="image", assetId=asset["id"], duration=30, note="Wait for conductor", marker=True),
            self.fixture.cue("Finale", start=30, duration=30, marker=True)]).json

    def serve(self, route):
        request = route.request
        response = self.fixture.client.open(urlsplit(request.url).path, method=request.method,
            data=request.post_data_buffer, content_type=request.headers.get("content-type"))
        route.fulfill(status=response.status_code, body=response.data, content_type=response.content_type)
        response.close()

    def video_file(self):
        data = self.page.evaluate("""async () => {
            const canvas = document.createElement('canvas');
            canvas.width = canvas.height = 32;
            const drawing = canvas.getContext('2d'), stream = canvas.captureStream(20);
            const recorder = new MediaRecorder(stream, {mimeType:'video/webm;codecs=vp8'}), chunks = [];
            recorder.ondataavailable = event => chunks.push(event.data);
            const stopped = new Promise(resolve => recorder.onstop = resolve);
            recorder.start();
            const timer = setInterval(() => {
                drawing.fillStyle = '#008800'; drawing.fillRect(0,0,32,32);
            }, 50);
            await new Promise(resolve => setTimeout(resolve, 2200));
            recorder.stop(); await stopped; clearInterval(timer);
            stream.getTracks().forEach(track => track.stop());
            const bytes = new Uint8Array(await new Blob(chunks).arrayBuffer());
            return btoa(String.fromCharCode(...bytes));
        }""")
        # MediaRecorder leaves duration unset. Add an EBML Duration to the Info
        # element to model an ordinary saved/downloaded WebM file.
        data = bytearray(base64.b64decode(data))
        offset = data.index(b"\x15\x49\xa9\x66") + 4
        length = 1
        while not data[offset] & (1 << (8 - length)):
            length += 1
        size = int.from_bytes(data[offset:offset + length], "big") & ((1 << (7 * length)) - 1)
        end = offset + length + size
        duration = b"\x44\x89\x88" + struct.pack(">d", 2200)
        data[offset:offset + length] = ((1 << (7 * length)) | (size + len(duration))).to_bytes(length, "big")
        data[end:end] = duration
        return {"name": "Snowman.webm", "mimeType": "video/webm", "buffer": bytes(data)}

    def test_slide_organiser_notes_and_safe_deletion(self):
        self.page.goto("https://studio.test" + self.show["editUrl"])
        slides = self.page.locator("#editor-slides .cue-card")
        self.page.wait_for_function("document.querySelectorAll('#editor-slides .cue-card').length === 2")
        slides.nth(1).click()
        self.page.wait_for_function("document.querySelector('#preview-time').value === '30.0'")
        self.assertEqual(slides.nth(1).get_attribute("aria-pressed"), "true")
        slides.nth(1).dblclick()
        self.assertTrue(self.page.locator('[name="name"]').evaluate("el => el === document.activeElement"))
        self.page.fill('[name="note"]', "Read this aloud\nThen pause")
        self.page.click('#cue-form button[type="submit"]')
        self.assertIn("Presenter notes", slides.nth(1).text_content())
        self.page.click("#save-show")
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Presentation saved')")
        self.page.reload()
        self.page.wait_for_function("document.querySelectorAll('#editor-slides .cue-card').length === 2")
        slides.nth(1).dblclick()
        self.assertEqual(self.page.locator('[name="note"]').input_value(), "Read this aloud\nThen pause")
        self.page.locator('[name="note"]').press("End")
        self.page.locator('[name="note"]').press("Delete")
        self.assertEqual(slides.count(), 2)
        slides.nth(1).focus()
        self.page.once("dialog", lambda dialog: dialog.dismiss())
        self.page.keyboard.press("Delete")
        self.assertEqual(slides.count(), 2)
        self.page.once("dialog", lambda dialog: dialog.accept())
        self.page.keyboard.press("Delete")
        self.assertEqual(slides.count(), 1)
        self.page.click("#undo-edit")
        self.assertEqual(slides.count(), 2)
        self.page.click("#save-show")
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Presentation saved')")
        self.page.click("#open-controller")
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Ready.')")
        self.page.click('[data-action="start"]')
        self.page.wait_for_function("document.querySelector('#version-status').textContent.includes('On air')")
        self.page.wait_for_function("document.querySelector('#next-operator-note').textContent.includes('Read this aloud')")
        self.assertIn("Wait for conductor", self.page.locator("#operator-note").text_content())
        public = self.fixture.guest.get(self.show["url"] + "state")
        self.assertEqual(public.status_code, 200)
        self.assertNotIn(b"Read this aloud", public.data)
        self.assertNotIn(b"Wait for conductor", public.data)
        self.assertEqual(self.errors, [])

    def test_delete_cue_warns_about_and_undo_restores_music_links(self):
        self.fixture.client.post("/live/api/tracks", json={"title": "Linked music", "sections": [
            {"name": "Opening", "bpm": 120, "num": 4, "bars": 1}]})
        track = self.fixture.client.get("/presentations/api/music-tracks").json["tracks"][0]
        music = {"trackId": track["id"], "signature": track["signature"], "events": [
            {"id": "entry", "section": 0, "bar": 1, "beat": 1, "cueId": "Entrance", "mode": "run"}], "holds": {}}
        updated = self.fixture.save(self.show, self.show["cues"], music=music).json
        self.page.goto("https://studio.test" + updated["editUrl"])
        self.page.wait_for_function("document.querySelectorAll('#editor-slides .cue-card').length === 2")
        self.page.locator("#editor-slides .cue-card").first.click()
        messages = []
        def accept(dialog):
            messages.append(dialog.message)
            dialog.accept()
        self.page.once("dialog", accept)
        self.page.click("#delete-selected-cue")
        self.assertIn("musical links", messages[0])
        self.assertEqual(self.page.locator("#music-events li").count(), 0)
        self.page.click("#undo-edit")
        self.assertEqual(self.page.locator("#music-events li").count(), 1)
        self.page.click("#save-show")
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Presentation saved')")
        saved = self.fixture.client.get(f"/presentations/api/shows/{updated['id']}").json
        self.assertEqual(saved["music"]["events"][0]["cueId"], "Entrance")
        self.assertEqual(self.errors, [])

    def test_public_fullscreen_entry_exit_setup_and_windowed_fallback(self):
        self.page.goto("https://studio.test" + self.show["url"])
        self.assertTrue(self.page.locator("#start-fullscreen").is_visible())
        self.page.click("#start-fullscreen")
        self.page.wait_for_function("document.fullscreenElement === document.documentElement")
        self.assertTrue(self.page.locator("#audience-fullscreen").is_hidden())
        self.assertTrue(self.page.locator("#open-local-media").is_hidden())
        self.assertEqual(self.page.locator("#preview").evaluate("node => getComputedStyle(node).cursor"), "none")
        self.page.keyboard.press("KeyL")
        self.assertTrue(self.page.locator("#local-media-panel").is_visible())
        self.page.click("#close-local-media")
        self.page.evaluate("document.exitFullscreen()")
        self.page.wait_for_function("!document.fullscreenElement && !document.querySelector('#audience-fullscreen').hidden")
        self.page.click("#continue-windowed")
        self.assertTrue(self.page.locator("#audience-fullscreen").is_hidden())
        self.page.keyboard.press("KeyF")
        self.page.wait_for_function("!!document.fullscreenElement")
        self.page.evaluate("document.exitFullscreen()")
        self.page.wait_for_function("!document.fullscreenElement")
        self.page.evaluate("() => { document.documentElement.requestFullscreen = () => Promise.reject(new Error('Permission denied')); }")
        self.page.click("#start-fullscreen")
        self.page.wait_for_function("document.querySelector('#fullscreen-status').textContent.includes('Permission denied')")
        self.assertTrue(self.page.locator("#continue-windowed").is_visible())
        self.assertEqual(self.errors, [])

    def test_import_existing_track_into_new_concert_and_play_compiled_music(self):
        self.fixture.client.post("/live/api/tracks", json={"title": "Snowman score", "sections": [
            {"name": "Opening", "bars": 1, "num": 4, "bpm": 120, "countIn": 0, "advance": "manual"}]})
        concert = self.fixture.create()
        logo = self.fixture.asset()
        self.page.goto("https://studio.test" + concert["editUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Drag media')")
        self.page.check("#concert-mode")
        self.page.select_option("#concert-placeholder", str(logo["id"]))
        self.page.click("#add-concert-track")
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Click track added and concert saved')")
        self.assertIn("Snowman score", self.page.locator("#concert-sets").text_content())
        saved = self.fixture.client.get(f"/presentations/api/shows/{concert['id']}").json
        self.assertEqual(len(saved["programme"]["sets"]), 1)
        self.page.goto("https://studio.test" + saved["controlUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Ready.')")
        self.page.click('[data-action="start"]')
        self.page.wait_for_function("!document.querySelector('#linked-music').hidden")
        music = self.page.frame_locator("#music-performer")
        music.locator("#btn-play").click()
        self.page.wait_for_function("document.querySelector('#music-connection').textContent.includes('Playing')")
        self.page.wait_for_function("document.querySelector('#cue-buttons [aria-current=true]') !== null")
        self.assertEqual(self.errors, [])

    def test_collection_builder_drag_multiple_and_media_item(self):
        logo = self.fixture.asset()
        media = self.fixture.asset()
        other = self.fixture.save(self.fixture.create(), [self.fixture.cue("Other")]).json
        collection = self.fixture.client.post("/presentations/api/shows", json={"title": "Collection", "kind": "collection"}).json
        self.page.goto("https://studio.test" + collection["editUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Drag media')")
        self.assertTrue(self.page.locator("#concert-mode").is_checked())
        self.assertTrue(self.page.locator("#timeline-panel").is_hidden())
        self.page.select_option("#concert-placeholder", str(logo["id"]))
        self.page.select_option("#collection-multiple", [str(self.show["id"]), str(other["id"])])
        self.page.click("#collection-add-multiple")
        self.assertEqual(self.page.locator("#concert-sets li").count(), 2,
                         (self.page.locator("#status").text_content(), self.errors))
        initial = self.page.locator("#concert-sets li a").evaluate_all(
            "links => links.map(link => Number(new URL(link.href).pathname.split('/')[2]))")
        transfer = self.page.evaluate_handle("new DataTransfer()")
        self.page.locator("#concert-sets li").nth(1).dispatch_event("dragstart", {"dataTransfer": transfer})
        self.page.locator("#concert-sets li").nth(0).dispatch_event("drop", {"dataTransfer": transfer})
        reordered = self.page.locator("#concert-sets li a").evaluate_all(
            "links => links.map(link => Number(new URL(link.href).pathname.split('/')[2]))")
        self.assertEqual(reordered, initial[::-1])
        source = self.page.locator(f'.asset-card[data-id="{media["id"]}"]')
        transfer = self.page.evaluate_handle("new DataTransfer()")
        source.dispatch_event("dragstart", {"dataTransfer": transfer})
        self.page.locator("#concert-sets li").first.dispatch_event("drop", {"dataTransfer": transfer})
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('save the collection to keep its new order')")
        self.page.click("#save-show")
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Presentation saved')")
        saved = self.fixture.client.get(f"/presentations/api/shows/{collection['id']}").json
        self.assertEqual(saved["programme"]["sets"][1:], initial[::-1])
        item = self.fixture.client.get(f"/presentations/api/shows/{saved['programme']['sets'][0]}").json
        self.assertEqual(item["cues"][0]["assetId"], media["id"])
        self.assertEqual(item["cues"][0]["advance"], "manual")
        self.page.click("#load-concert-preview")
        self.page.wait_for_function("document.querySelector('#concert-order-status').textContent.includes('Showing the saved concert')")
        order = self.page.locator("#concert-order").text_content()
        self.assertIn("Hold for Next", order)
        self.assertIn("Interval after", order)
        self.page.locator("#concert-sets li").last.get_by_role("button", name="Move up").click()
        self.assertEqual(self.page.locator("#concert-order li").count(), 0)
        self.assertIn("reload", self.page.locator("#concert-order-status").text_content())
        self.assertEqual(self.errors, [])

    def test_running_order_video_settings_and_pre_show_review(self):
        youtube = self.fixture.asset("youtube")
        self.fixture.client.post("/live/api/tracks", json={"title": "Music", "sections": [
            {"name": "Opening", "bars": 8, "num": 4, "bpm": 120}]})
        track = self.fixture.client.get("/presentations/api/music-tracks").json["tracks"][0]
        music = {"trackId": track["id"], "signature": track["signature"], "events": [
            {"id": "entry", "section": 0, "bar": 1, "beat": 1, "cueId": "film", "mode": "run"}], "holds": {}}
        show = self.fixture.save(self.show, [
            self.fixture.cue("film", kind="youtube", assetId=youtube["id"], duration=10, offset=2,
                             transition="fade", fade=1, advance="manual"),
            self.fixture.cue("slide", start=12, duration=5),
            self.fixture.cue("finish", start=16, duration=5),
        ], music=music).json
        self.context.add_init_script("""window.YT = {Player: function(frame, config) {
            this.getDuration = () => 30; this.getCurrentTime = () => 0; this.getPlayerState = () => 2;
            this.seekTo = () => {}; this.playVideo = () => {}; this.pauseVideo = () => {};
            this.mute = () => {}; this.unMute = () => {}; this.setVolume = () => {}; this.destroy = () => {};
            setTimeout(() => config.events.onReady({target:this}), 0);
        }};""")
        self.page.goto("https://studio.test" + show["editUrl"])
        self.page.wait_for_function("document.querySelectorAll('#editor-slides .cue-card').length === 3")
        film = self.page.locator("#editor-slides .cue-card").first
        self.assertIn("Hold for Next", film.text_content())
        self.assertIn("Musical event mapped", film.text_content())
        self.assertIn("Source length unknown", film.text_content())
        self.assertIn("2.0–12.0s", film.text_content())
        film.dblclick()
        self.assertIn("Source length unknown", self.page.locator("#video-settings-length").text_content())
        self.page.click("#cancel-video-settings")
        self.page.click("#run-preflight")
        self.page.wait_for_function("document.querySelector('#preflight-status').textContent.includes('Media checks finished')")
        review = self.page.locator("#preflight-review").text_content()
        self.assertIn("Gap of 2.0s", review)
        self.assertIn("Overlap of 1.0s", review)
        self.assertIn("no saved source length", review)
        self.assertIn("internet connection", review)
        self.assertIn("2 picture cue(s) have no direct musical event", review)
        self.assertEqual(self.errors, [])

    def test_youtube_playlist_import_to_library_and_retry(self):
        existing = self.fixture.asset("youtube")
        self.context.route("https://www.youtube-nocookie.com/**", lambda route: route.fulfill(
            content_type="text/html", body="<html></html>"))
        self.context.add_init_script("""window.YT = {Player: function(frame, config) {
            const id = new URL(frame.src).pathname.split('/').pop();
            this.destroy = () => {}; this.mute = () => {}; this.playVideo = () => {};
            this.getDuration = () => id === 'BBBBBBBBBBB' ? 0 : 42;
            this.getVideoData = () => ({title: 'Title ' + id});
            this.getPlaylist = () => ['AAAAAAAAAAA', 'BBBBBBBBBBB', 'abcdefghijk'];
            this.cuePlaylist = () => setTimeout(() => config.events.onStateChange({data:5, target:this}), 0);
            if (id === 'BBBBBBBBBBB') {
                setTimeout(() => config.events.onError({data:150}), 0);
            } else setTimeout(() => config.events.onReady({target:this}), 0);
        }};""")
        self.page.goto("https://studio.test" + self.show["editUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Drag media')")
        self.page.locator("summary").filter(has_text="Import a YouTube playlist").click()
        self.page.fill("#youtube-playlist-url", "https://example.com/playlist?list=PLabcdefghij")
        self.page.click("#youtube-playlist-form button")
        self.assertIn("HTTPS YouTube", self.page.locator("#youtube-playlist-status").text_content())
        self.page.fill("#youtube-playlist-url", "https://www.youtube.com/playlist?list=PLabcdefghij")
        self.page.click("#youtube-playlist-form button")
        self.page.wait_for_function("document.querySelectorAll('#youtube-playlist-items li').length === 3")
        checks = self.page.locator("#youtube-playlist-items input")
        self.assertTrue(checks.nth(0).is_checked())
        self.assertFalse(checks.nth(2).is_checked())
        self.assertIn("already in library", self.page.locator("#youtube-playlist-items").text_content())
        failure = {"once": True}
        def fail_once(route):
            if failure["once"] and "AAAAAAAAAAA" in route.request.post_data:
                failure["once"] = False
                route.fulfill(status=503, content_type="application/json", body='{"error":"Test save failure"}')
            else:
                self.serve(route)
        self.context.route("https://studio.test/presentations/api/assets/youtube", fail_once)
        self.page.click("#youtube-playlist-import")
        self.page.wait_for_function("document.querySelector('#youtube-playlist-status').textContent.includes('Import stopped')")
        self.assertIn("Test save failure", self.page.locator("#youtube-playlist-status").text_content())
        self.assertTrue(checks.nth(0).is_checked())
        self.assertTrue(checks.nth(1).is_disabled())
        self.assertIn("Metadata unavailable", self.page.locator("#youtube-playlist-items").text_content())
        self.page.click("#youtube-playlist-import")
        self.page.wait_for_function("document.querySelector('#youtube-playlist-status').textContent.includes('1 video(s) added')")
        assets = self.fixture.client.get("/presentations/api/assets").json["assets"]
        added = [asset for asset in assets if asset["kind"] == "youtube" and asset["id"] != existing["id"]]
        self.assertEqual([asset["url"] for asset in added], ["AAAAAAAAAAA", "BBBBBBBBBBB"])
        self.assertEqual(added[0]["name"], "Title AAAAAAAAAAA")
        self.assertEqual(added[0]["duration"], 42)
        self.assertIsNone(added[1]["duration"])
        self.assertEqual(self.fixture.client.get(f"/presentations/api/shows/{self.show['id']}").json["cues"], self.show["cues"])
        self.assertTrue(self.page.locator("#youtube-playlist-import").is_disabled())
        self.assertEqual(self.errors, [])

    def test_visual_cut_bypasses_entrance_fade_in_audience(self):
        asset = self.fixture.asset()
        show = self.fixture.save(self.show, [
            self.fixture.cue("one", kind="image", assetId=asset["id"], duration=30),
            self.fixture.cue("two", kind="image", assetId=asset["id"], start=30, duration=30,
                             transition="fade", fade=5),
        ]).json
        audience = self.context.new_page()
        audience.goto("https://studio.test" + show["url"])
        self.page.goto("https://studio.test" + show["controlUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Ready.')")
        self.page.click('[data-action="start"]')
        self.page.wait_for_function("document.querySelector('#version-status').textContent.includes('On air')")
        self.page.click("#cut-next-visual")
        audience.wait_for_function("document.querySelector('[data-cue=\"two\"]')?.style.opacity === '1'")
        self.assertEqual(self.fixture.guest.get(show["url"] + "state").json["cutCue"], "two")
        self.assertEqual(self.errors, [])
        audience.close()

    def test_youtube_black_transition_and_music_exclusion(self):
        youtube = self.fixture.asset("youtube", duration=20)
        show = self.fixture.save(self.show, [
            self.fixture.cue("first", kind="youtube", assetId=youtube["id"], duration=10,
                             fade=0, youtubeBlackHold=2, youtubeBlackFade=1),
            self.fixture.cue("second", kind="youtube", assetId=youtube["id"], start=10, duration=10,
                             fade=0, youtubeBlackHold=3, youtubeBlackFade=1),
        ]).json
        self.assertEqual(show["cues"][0]["youtubeBlackHold"], 2)
        self.page.goto("https://studio.test" + show["editUrl"])
        self.page.wait_for_function("document.querySelectorAll('#editor-slides .cue-card').length === 2")
        self.page.locator("#editor-slides .cue-card").first.dblclick()
        self.assertEqual(self.page.locator('[name="youtubeHold"]').input_value(), "2")
        self.page.fill('[name="youtubeHold"]', "2.5")
        self.page.click("#video-settings-form button[type=submit]")
        self.page.click("#save-show")
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Presentation saved')")
        saved = self.fixture.client.get(f"/presentations/api/shows/{show['id']}").json
        self.assertEqual(saved["cues"][0]["youtubeBlackHold"], 2.5)
        result = self.page.evaluate("""async () => {
          const {PresentationPlayer} = await import('/assets/js/presentations/player.js');
          const host = document.createElement('div'); document.body.append(host);
          const player = new PresentationPlayer(host, document.createElement('p'), document.createElement('button'));
          player.create = cue => {
            const node = document.createElement('div'); node.dataset.cue = cue.id; host.append(node);
            const yt = {time:0, state:2, volume:0, getDuration:()=>20, getCurrentTime(){return this.time},
              getPlayerState(){return this.state}, seekTo(time){this.time=time}, pauseVideo(){this.state=2},
              playVideo(){this.state=1}, mute(){this.volume=0}, unMute(){},
              setVolume(value){this.volume=value}, destroy(){}};
            const layer = {node,cue,yt,ready:true,lastSeek:-10000,lastPlay:-10000};
            player.layers.set(cue.id,layer); return layer;
          };
          const cue = {id:'one',name:'One',kind:'youtube',lane:'picture',start:0,duration:10,
            offset:0,transition:'cut',fade:0,fadeOut:0,volume:1,advance:'auto',asset:{url:'abcdefghijk'}};
          const second = {...cue,id:'two',start:10,youtubeBlackHold:3,youtubeBlackFade:1};
          const caption = {...cue,id:'caption',kind:'text',lane:'text',start:0,duration:20,volume:0};
          const show = {cues:[cue,second,caption],youtubeTransitions:true};
          const snapshot = id => {const layer=player.layers.get(id); return layer && {opacity:Number(layer.node.style.opacity),volume:layer.yt.volume};};
          player.render(show,9.5,true); const outgoing=snapshot('one');
          player.render(show,10.5,true); const opening=snapshot('two'), captionBlack=snapshot('caption');
          player.render(show,13.5,true); const fade=snapshot('two'), captionFade=snapshot('caption');
          player.render(show,10.5,true,false,null,false,'two'); const cut=snapshot('two');
          player.render({...show,youtubeTransitions:false},10.5,true); const linked=snapshot('two');
          player.clear();
          const manual={...show,cues:[{...cue,advance:'manual'},second]};
          player.render(manual,9.999,false); const held=snapshot('one');
          player.render(manual,10.5,true); const manualPrevious=snapshot('one'), manualNext=snapshot('two');
          player.clear(); host.remove();
          return {outgoing,opening,fade,captionBlack,captionFade,cut,linked,held,manualPrevious,manualNext};
        }""")
        self.assertEqual(result["outgoing"]["opacity"], 0.5)
        self.assertEqual(result["opening"], {"opacity": 0, "volume": 0})
        self.assertEqual(result["fade"], {"opacity": 0.5, "volume": 50})
        self.assertEqual(result["captionBlack"]["opacity"], 0)
        self.assertEqual(result["captionFade"]["opacity"], 0.5)
        self.assertEqual(result["cut"]["opacity"], 1)
        self.assertEqual(result["linked"]["opacity"], 1)
        self.assertEqual(result["held"]["opacity"], 1)
        self.assertEqual(result["manualPrevious"]["opacity"], 0.5)
        self.assertEqual(result["manualNext"]["opacity"], 0)
        path = f"/presentations/api/shows/{show['id']}/live"
        started = self.fixture.client.put(path, json={"version": 0, "action": "start"}).json
        self.assertTrue(self.fixture.guest.get(show["url"] + "state").json["show"]["youtubeTransitions"])
        self.fixture.client.put(path, json={"version": started["version"], "action": "stop"})
        self.fixture.client.post("/live/api/tracks", json={"title": "Linked", "sections": [
            {"name": "Music", "bars": 8, "num": 4, "bpm": 120}]})
        track = self.fixture.client.get("/presentations/api/music-tracks").json["tracks"][0]
        music = {"trackId": track["id"], "signature": track["signature"], "events": [
            {"id": "entry", "section": 0, "bar": 1, "beat": 1, "cueId": "first", "mode": "run"}], "holds": {}}
        linked_show = self.fixture.save(saved, saved["cues"], music=music).json
        version = self.fixture.client.get(path).json["version"]
        response = self.fixture.client.put(path, json={"version": version, "action": "start"})
        self.assertEqual(response.status_code, 200)
        public = self.fixture.guest.get(linked_show["url"] + "state").json["show"]
        self.assertFalse(public["youtubeTransitions"])
        self.assertNotIn("music", public)
        self.assertEqual(self.errors, [])

    def test_presenter_current_next_and_live_status(self):
        image = self.fixture.asset()
        show = self.fixture.save(self.show, [
            self.fixture.cue("first", kind="image", assetId=image["id"], duration=1,
                             advance="manual", note="First note"),
            self.fixture.cue("caption", kind="text", lane="text", start=0.2, duration=0.5, fade=0,
                             text="Words", fontSize=6, color="#ffffff", position="bottom"),
            self.fixture.cue("second", start=1, duration=5, note="Second note"),
        ]).json
        self.page.goto("https://studio.test" + show["controlUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Ready.')")
        self.assertEqual(self.page.locator("#progression-status").text_content(), "OFF AIR")
        self.page.click('[data-action="start"]')
        self.page.wait_for_function("document.querySelector('#progression-status').textContent === 'WAITING FOR NEXT'")
        self.assertEqual(self.page.locator("#current-cue-name").text_content(), "first")
        self.assertIn("second", self.page.locator("#up-next").text_content())
        self.assertIn("Second note", self.page.locator("#next-operator-note").text_content())
        self.assertIn("First note", self.page.locator("#operator-note").text_content())
        self.assertIn("Pauses linked music", self.page.locator(".cut-controls .cut-warning").text_content())
        self.assertTrue(self.page.locator("#cut-music-option").is_hidden())
        self.page.click("#blackout")
        self.page.wait_for_function("document.querySelector('#output-warning').textContent.includes('BLACKOUT')")
        self.page.click("#blackout")
        self.page.wait_for_function("document.querySelector('#output-warning').hidden")
        self.page.click('[data-action="next"]')
        self.page.wait_for_function("document.querySelector('#current-cue-name').textContent === 'second'")
        self.assertEqual(self.page.locator("#progression-status").text_content(), "AUTO-ADVANCING")
        self.page.click('[data-action="pause"]')
        self.page.wait_for_function("document.querySelector('#progression-status').textContent === 'PAUSED'")
        self.page.click('[data-action="stop"]')
        self.page.wait_for_function("document.querySelector('#progression-status').textContent === 'OFF AIR'")
        self.assertEqual(self.page.locator("#operator-note").text_content(), "")
        self.assertEqual(self.errors, [])

    def test_preview_and_live_scrub_with_linked_music(self):
        self.fixture.client.post("/live/api/tracks", json={"title": "Scrub score", "sections": [
            {"name": "Music", "bars": 8, "num": 4, "bpm": 120, "countIn": 0}]})
        track = self.fixture.client.get("/presentations/api/music-tracks").json["tracks"][0]
        music = {"trackId": track["id"], "signature": track["signature"], "events": [
            {"id": "entry", "section": 0, "bar": 1, "beat": 1, "cueId": "Entrance", "mode": "run"}], "holds": {}}
        show = self.fixture.save(self.show, self.show["cues"], music=music).json
        self.page.goto("https://studio.test" + show["editUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Drag media')")
        self.page.locator("#preview-scrub").fill("15")
        self.page.wait_for_function("document.querySelector('#preview-scrub-position').textContent === '15.0 s'")
        self.assertAlmostEqual(self.fixture.client.get(f"/presentations/api/shows/{show['id']}/live").json["position"], 0)
        self.page.goto("https://studio.test" + show["controlUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Ready.')")
        self.page.click('[data-action="start"]')
        player = self.page.frame_locator("#music-performer")
        player.locator("#btn-play").click()
        self.page.wait_for_function("document.querySelector('#music-connection').textContent.includes('Playing')")
        self.page.locator("#live-scrub").fill("30")
        self.assertLess(self.fixture.client.get(f"/presentations/api/shows/{show['id']}/live").json["position"], 10)
        self.assertEqual(self.page.locator("#seek-time").input_value(), "30")
        self.page.click('#seek-form button[type="submit"]')
        self.page.wait_for_function("document.querySelector('#clock').textContent.startsWith('30.')")
        self.page.wait_for_function("""() => {
            const button = document.querySelector('#music-performer').contentDocument?.querySelector('#btn-play');
            return button && (button.textContent.includes('Resume') || button.textContent.includes('Start'));
        }""")
        self.assertIn("Visual-only override", self.page.locator("#music-connection").text_content())
        self.page.wait_for_function("document.querySelector('#progression-status').textContent.includes('MUSIC PAUSED (VISUAL ONLY)')")
        self.assertEqual(self.errors, [])

    def test_music_linked_cut_requires_mapping_and_jumps_both(self):
        self.fixture.client.post("/live/api/tracks", json={"title": "Cut score", "sections": [
            {"name": "Music", "bars": 8, "num": 4, "bpm": 120, "countIn": 0}]})
        track = self.fixture.client.get("/presentations/api/music-tracks").json["tracks"][0]
        events = [{"id": "first", "section": 0, "bar": 1, "beat": 1, "cueId": "Entrance", "mode": "run"}]
        music = {"trackId": track["id"], "signature": track["signature"], "events": events, "holds": {}}
        show = self.fixture.save(self.show, self.show["cues"], music=music).json
        self.page.goto("https://studio.test" + show["controlUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Ready.')")
        self.page.click('[data-action="start"]')
        self.page.wait_for_function("!document.querySelector('#linked-music').hidden")
        player = self.page.frame_locator("#music-performer")
        player.locator("#btn-play").click()
        self.page.wait_for_function("document.querySelector('#music-connection').textContent.includes('Playing')")
        self.page.wait_for_function("document.querySelector('#progression-status').textContent.startsWith('FOLLOWING MUSIC')")
        self.assertTrue(self.page.locator("#cut-music-option").is_visible())
        self.assertIn("musical transport", self.page.locator("#next-action-help").text_content())
        self.page.click("#cut-next-music")
        self.assertIn("no musical event", self.page.locator("#status").text_content())
        self.assertIsNone(self.fixture.guest.get(show["url"] + "state").json["cutCue"])
        self.page.click("#cut-next-visual")
        self.page.wait_for_function("""() => {
            const button = document.querySelector('#music-performer').contentDocument?.querySelector('#btn-play');
            return button && (button.textContent.includes('Resume') || button.textContent.includes('Start'));
        }""")
        self.assertIn("Visual-only override", self.page.locator("#music-connection").text_content())
        self.page.wait_for_function("document.querySelector('#progression-status').textContent.includes('MUSIC PAUSED (VISUAL ONLY)')")
        self.page.wait_for_function("document.querySelector('#clock').textContent.startsWith('30.')")
        self.assertEqual(self.fixture.guest.get(show["url"] + "state").json["cutCue"], "Finale")
        events.append({"id": "second", "section": 0, "bar": 3, "beat": 1, "cueId": "Finale", "mode": "run"})
        updated = self.fixture.save(show, show["cues"], music={**music, "events": events}).json
        self.page.once("dialog", lambda dialog: dialog.accept())
        self.page.click('[data-action="start"]')
        self.page.wait_for_function("document.querySelector('#music-connection').textContent.includes('connected')")
        player.locator("#btn-play").click()
        self.page.wait_for_function("document.querySelector('#music-connection').textContent.includes('Playing')")
        self.page.click("#cut-next-music")
        self.page.wait_for_function("document.querySelector('#operator-note').textContent === '' && document.querySelector('#clock').textContent.startsWith('30.')")
        self.assertEqual(self.fixture.guest.get(updated["url"] + "state").json["cutCue"], "Finale")
        self.assertEqual(self.errors, [])

    def test_bulk_local_video_registration_reports_each_result(self):
        self.page.goto("https://studio.test" + self.show["editUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Drag media')")
        video = self.video_file()
        self.page.set_input_files("#local-video-file", [
            {**video, "name": "Scene 1.webm"},
            {"name": "Broken.webm", "mimeType": "video/webm", "buffer": b""},
            {**video, "name": "Scene 2.webm"},
        ])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('2 local-only video references saved')")
        self.assertIn("1 failed", self.page.locator("#status").text_content())
        results = self.page.locator("#local-video-import-results").text_content()
        self.assertIn("Saved: Scene 1.webm", results)
        self.assertIn("Not saved: Broken.webm", results)
        self.assertIn("Saved: Scene 2.webm", results)
        names = [item["name"] for item in self.fixture.client.get("/presentations/api/assets").json["assets"] if item["localOnly"]]
        self.assertEqual(sorted(names), ["Scene 1.webm", "Scene 2.webm"])
        self.assertEqual(self.errors, [])

    def test_registered_local_video_previews_and_can_be_reselected_after_reload(self):
        self.page.goto("https://studio.test" + self.show["editUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Drag media')")
        video = self.video_file()
        self.page.set_input_files("#local-video-file", video)
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Local-only video reference saved')")
        self.page.locator(".asset-card").filter(has_text="Snowman.webm").get_by_role("button", name="Add to picture").click()
        self.page.click("#cancel-video-settings")
        self.page.locator("#editor-slides .cue-card").last.click()
        self.page.click("#preview-play")
        self.page.wait_for_function("""() => {
            const video = document.querySelector('#preview video');
            return video && video.readyState >= 2 && video.currentTime > 0.3 &&
                Number(video.parentElement.style.opacity) > 0;
        }""")
        self.assertTrue(self.page.locator("#preview video").get_attribute("src").startswith("blob:"))
        pixel = self.page.locator("#preview video").evaluate("""video => {
            const canvas = document.createElement('canvas'); canvas.width = canvas.height = 1;
            const context = canvas.getContext('2d'); context.drawImage(video, 0, 0, 1, 1);
            return [...context.getImageData(0, 0, 1, 1).data];
        }""")
        self.assertGreater(pixel[1], 40)
        self.page.click("#save-show")
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Presentation saved')")
        self.page.reload()
        self.page.wait_for_function("document.querySelectorAll('#editor-slides .cue-card').length === 3")
        self.page.locator("#editor-slides .cue-card").last.click()
        self.page.wait_for_function("document.querySelector('#player-status').textContent.includes('Local video required')")
        self.page.locator("#preview-panel summary").click()
        self.page.set_input_files("#preview-local-bulk", video)
        self.page.wait_for_function("document.querySelector('#preview-local-status').textContent.includes('1 local video(s) selected')")
        self.page.wait_for_function("document.querySelector('#preview video')?.readyState >= 2")
        self.assertTrue(self.page.locator("#preview video").get_attribute("src").startswith("blob:"))
        audience = self.context.new_page()
        audience.goto("https://studio.test" + self.show["url"])
        audience.click("#open-local-media")
        audience.click("#load-local-media")
        audience.wait_for_selector("#local-media-files input")
        self.assertIn("No local file selected", audience.locator("#local-media-files").text_content())
        controller = self.context.new_page()
        controller.goto("https://studio.test" + self.show["controlUrl"])
        controller.wait_for_function("document.querySelector('#status').textContent.includes('Ready.')")
        controller.locator("summary").filter(has_text="Local video setup for controller preview").click()
        controller.set_input_files("#control-local-bulk", video)
        controller.wait_for_function("document.querySelector('#control-local-status').textContent.includes('1 local video(s) selected')")
        controller.click('[data-action="start"]')
        controller.wait_for_function("document.querySelector('#version-status').textContent.includes('On air')")
        controller.get_by_role("button", name="Go to Snowman.webm").first.click()
        controller.wait_for_function("document.querySelector('#preview video')?.readyState >= 2")
        self.assertTrue(controller.locator("#preview video").get_attribute("src").startswith("blob:"))
        self.assertIn("No local file selected", audience.locator("#local-media-files").text_content())
        self.assertEqual(self.errors, [])
        controller.close()
        audience.close()

    def test_bulk_local_sequence_order_settings_and_manual_hold(self):
        self.page.goto("https://studio.test" + self.show["editUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Drag media')")
        video = self.video_file()
        names = [f"Scene {index}.webm" for index in range(1, 25)]
        self.page.set_input_files("#local-video-file", [{**video, "name": name} for name in names])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('24 local-only video references saved')")
        self.page.locator("#preview-panel summary").click()
        self.page.get_by_role("button", name="Save selected videos on this browser").click()
        self.page.wait_for_function("""() => [...document.querySelectorAll('#preview-panel p')]
            .some(p => p.textContent.includes('Saved 24 video(s) on this browser.'))""")
        self.page.locator("#local-sequence > summary").click()
        rows = self.page.locator("#local-sequence-list li")
        self.assertEqual(rows.count(), 24)
        self.page.get_by_role("button", name="Move Scene 2.webm up").click()
        self.assertIn("Scene 2.webm", rows.nth(0).text_content())
        rows.nth(2).drag_to(rows.nth(1))
        self.assertIn("Scene 3.webm", rows.nth(1).text_content())
        self.page.fill("#local-sequence-fade-out", "3")
        self.page.click("#local-sequence-add")
        self.assertIn("No videos added", self.page.locator("#local-sequence-status").text_content())
        self.assertEqual(self.page.locator("#editor-slides .cue-card").count(), 2)
        self.page.fill("#local-sequence-fade-out", "0")
        self.page.check("#local-sequence-sound")
        self.page.click("#local-sequence-add")
        self.assertIn("24 videos appended", self.page.locator("#local-sequence-status").text_content())
        self.assertEqual(self.page.locator("#local-sequence-list input:checked").count(), 0)
        self.page.click("#save-show")
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Presentation saved')")
        saved = self.fixture.client.get(f"/presentations/api/shows/{self.show['id']}").json
        cues = sorted(saved["cues"], key=lambda cue: cue["start"])[2:]
        self.assertEqual(len(cues), 24)
        self.assertEqual([cue["name"] for cue in cues], [names[1], names[2], names[0], *names[3:]])
        for cue in cues:
            self.assertEqual(cue["advance"], "manual")
            self.assertEqual(cue["transition"], "cut")
            self.assertEqual(cue["fade"], 0)
            self.assertEqual(cue["fadeOut"], 0)
            self.assertFalse(cue["muted"])
        self.page.goto("https://studio.test" + saved["controlUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Ready.')")
        self.page.click('[data-action="start"]')
        self.page.wait_for_function("document.querySelector('#version-status').textContent.includes('On air')")
        self.page.get_by_role("button", name="Go to Scene 2.webm").first.click()
        self.page.wait_for_function("document.querySelector('#progression-status').textContent.includes('WAITING FOR NEXT')", timeout=10000)
        self.assertIn("Scene 2.webm", self.page.locator("#current-cue-name").text_content())
        self.page.click('[data-action="next"]')
        self.page.wait_for_function("document.querySelector('#current-cue-name').textContent.includes('Scene 3.webm')")
        self.assertEqual(self.errors, [])

    def test_browser_saved_local_video_restores_across_tabs_and_reload(self):
        self.page.goto("https://studio.test" + self.show["editUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Drag media')")
        video = self.video_file()
        self.page.set_input_files("#local-video-file", video)
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Local-only video reference saved')")
        asset = next(item for item in self.fixture.client.get("/presentations/api/assets").json["assets"] if item["localOnly"])
        saved = self.fixture.save(self.show, [
            self.fixture.cue("Local film", kind="video", assetId=asset["id"], duration=1.5)]).json
        controller = self.context.new_page()
        controller.goto("https://studio.test" + saved["controlUrl"])
        controller.wait_for_function("document.querySelector('#status').textContent.includes('Ready.')")
        controller.locator("summary").filter(has_text="Local video setup for controller preview").click()
        self.assertIn("No local file selected", controller.locator("#control-local-files").text_content())
        self.page.locator("#preview-panel summary").click()
        self.page.get_by_role("button", name="Save selected videos on this browser").click()
        self.page.wait_for_function("""() => [...document.querySelectorAll('#preview-panel p')]
            .some(p => p.textContent.includes('Saved 1 video(s) on this browser.'))""")
        controller.wait_for_function("document.querySelector('#control-local-files').textContent.includes('Selected: Snowman.webm')")
        separate_context = self.browser.new_context()
        separate_context.route("https://studio.test/**", self.serve)
        separate = separate_context.new_page()
        separate.goto("https://studio.test" + saved["url"])
        separate.click("#open-local-media")
        separate.click("#load-local-media")
        separate.wait_for_selector("#local-media-files input")
        self.assertIn("No local file selected", separate.locator("#local-media-files").text_content())
        separate_context.close()
        audience = self.context.new_page()
        audience.goto("https://studio.test" + saved["url"])
        audience.click("#open-local-media")
        audience.click("#load-local-media")
        audience.wait_for_function("document.querySelector('#local-media-files').textContent.includes('Selected: Snowman.webm')")
        audience.reload()
        audience.click("#open-local-media")
        audience.click("#load-local-media")
        audience.wait_for_function("document.querySelector('#local-media-files').textContent.includes('Selected: Snowman.webm')")
        self.fixture.client.put(f"/presentations/api/shows/{saved['id']}/live", json={"version": 0, "action": "start"})
        audience.wait_for_function("document.querySelector('#preview video')?.readyState >= 2")
        self.assertTrue(audience.locator("#preview video").get_attribute("src").startswith("blob:"))
        audience.once("dialog", lambda dialog: dialog.accept())
        audience.get_by_role("button", name="Delete all saved video copies on this browser").click()
        audience.wait_for_function("""() => [...document.querySelectorAll('#local-media-panel p')]
            .some(p => p.textContent.includes('Saved browser copies deleted'))""")
        audience.reload()
        audience.click("#open-local-media")
        audience.click("#load-local-media")
        audience.wait_for_function("document.querySelector('#local-media-files').textContent.includes('No local file selected')")
        self.assertEqual(self.errors, [])
        audience.close()
        controller.close()

    def test_browser_storage_failure_keeps_selection_and_reports_error(self):
        self.page.goto("https://studio.test" + self.show["editUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Drag media')")
        video = self.video_file()
        self.page.set_input_files("#local-video-file", video)
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Local-only video reference saved')")
        self.page.locator("#preview-panel summary").click()
        self.page.evaluate("""() => { IDBObjectStore.prototype.put = function () {
            throw new DOMException('Storage full', 'QuotaExceededError');
        }; }""")
        self.page.get_by_role("button", name="Save selected videos on this browser").click()
        self.page.wait_for_function("""() => [...document.querySelectorAll('#preview-panel p')]
            .some(p => p.textContent.includes('Could not save the rest'))""")
        self.assertIn("Storage full", self.page.locator("#preview-panel").text_content())
        self.assertIn("Selected: Snowman.webm", self.page.locator("#preview-local-files").text_content())
        self.assertEqual(self.errors, [])

    def test_bulk_local_matching_is_conservative_and_per_audience_tab(self):
        video = self.video_file()
        def local_asset(name):
            response = self.fixture.client.post("/presentations/api/assets/local-video",
                                                json={"name": name, "duration": 4})
            self.assertEqual(response.status_code, 201)
            return response.json

        first = local_asset("Scene 1.webm")
        short = local_asset("Short.webm")
        duplicate1 = local_asset("Duplicate.webm")
        duplicate2 = local_asset("duplicate.mp4")
        youtube = self.fixture.asset(kind="youtube")
        cues = [
            self.fixture.cue("first", kind="video", assetId=first["id"], duration=1.5),
            self.fixture.cue("short", kind="video", assetId=short["id"], start=1.5, duration=3),
            self.fixture.cue("duplicate1", kind="video", assetId=duplicate1["id"], start=4.5, duration=1),
            self.fixture.cue("duplicate2", kind="video", assetId=duplicate2["id"], start=5.5, duration=1),
            self.fixture.cue("youtube", kind="youtube", assetId=youtube["id"], start=6.5, duration=1),
        ]
        saved = self.fixture.save(self.show, cues).json
        self.page.goto("https://studio.test" + saved["url"])
        self.page.click("#open-local-media")
        self.page.set_input_files("#local-media-bulk", video)
        self.assertIn("Load the saved", self.page.locator("#local-media-status").text_content())
        self.page.click("#load-local-media")
        self.page.wait_for_selector("#local-media-files input")
        self.page.set_input_files("#local-media-bulk", [
            {**video, "name": "scene 1.WEBM"},
            {**video, "name": "Short.webm"},
            {**video, "name": "Duplicate.webm"},
            {**video, "name": "Test youtube.webm"},
            {**video, "name": "Unknown.webm"},
        ])
        self.page.wait_for_function("document.querySelector('#local-media-status').textContent.includes('2 local video(s) selected')")
        results = self.page.locator("#local-media-bulk-results").text_content()
        self.assertIn("scene 1.WEBM: Selected", results)
        self.assertIn("Short.webm: The local file is too short", results)
        self.assertIn("Duplicate.webm: Ambiguous", results)
        self.assertIn("Test youtube.webm: Selected", results)
        self.assertIn("Unknown.webm: No matching", results)
        self.assertIn("No local file selected for Short.webm", results)
        self.page.set_input_files("#local-media-bulk", {**video, "name": "Scene 1.webm"})
        self.page.wait_for_function("document.querySelector('#local-media-status').textContent.includes('1 file(s) not selected')")
        self.assertIn("Already selected; existing choice kept", self.page.locator("#local-media-bulk-results").text_content())
        self.page.set_input_files("#local-media-bulk", [
            {**video, "name": "Scene 1.webm"}, {**video, "name": "SCENE 1.mp4"}])
        self.page.wait_for_function("document.querySelector('#local-media-status').textContent.includes('2 file(s) not selected')")
        self.assertIn("Ambiguous", self.page.locator("#local-media-bulk-results").text_content())
        self.assertIn("Selected: scene 1.WEBM", self.page.locator("#local-media-files").text_content())
        other = self.context.new_page()
        other.goto("https://studio.test" + saved["url"])
        other.click("#open-local-media")
        other.click("#load-local-media")
        other.wait_for_selector("#local-media-files input")
        self.assertNotIn("Selected: scene 1.WEBM", other.locator("#local-media-files").text_content())
        self.assertIn("No local file selected", other.locator("#local-media-files").text_content())
        self.fixture.client.put(f"/presentations/api/shows/{saved['id']}/live", json={"version": 0, "action": "start"})
        self.page.wait_for_function("document.querySelector('#preview video')?.readyState >= 2")
        self.assertTrue(self.page.locator("#preview video").get_attribute("src").startswith("blob:"))
        self.assertEqual(self.errors, [])
        other.close()

    def test_local_video_registration_audience_selection_and_no_media_stream(self):
        self.page.goto("https://studio.test" + self.show["editUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Drag media')")
        video = self.video_file()
        self.page.set_input_files("#local-video-file", video)
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Local-only video reference saved')")
        assets = self.fixture.client.get("/presentations/api/assets").json["assets"]
        asset = next(item for item in assets if item["localOnly"])
        show = self.fixture.client.get(f"/presentations/api/shows/{self.show['id']}").json
        saved = self.fixture.save(show, [self.fixture.cue("Local film", kind="video", duration=1.5, offset=0.1,
                                                       advance="manual", assetId=asset["id"])]).json
        audience = self.context.new_page()
        errors, requests = [], []
        audience.on("pageerror", lambda error: errors.append(str(error)))
        audience.on("request", lambda request: requests.append(request.url))
        audience.goto("https://studio.test" + saved["url"])
        audience.click("#open-local-media")
        audience.click("#load-local-media")
        audience.wait_for_selector("#local-media-files input")
        self.assertIn("Local file required", audience.locator("#local-media-files").text_content())
        audience.set_input_files("#local-media-files input", video)
        audience.wait_for_function("document.querySelector('#local-media-status').textContent.includes('Local video selected')")
        audience.click("#close-local-media")
        self.assertTrue(audience.locator("#open-local-media").is_hidden())
        self.page.goto("https://studio.test" + saved["controlUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Ready.')")
        self.page.click('[data-action="start"]')
        audience.wait_for_function("document.querySelector('#preview video')?.readyState >= 2")
        audience.wait_for_function("document.querySelector('#preview video').currentTime >= 0.1")
        self.assertTrue(audience.locator("#preview video").get_attribute("src").startswith("blob:"))
        self.page.wait_for_function("document.querySelector('#screen-reports').textContent.includes('1 local video(s) selected')")
        self.assertFalse(any(url.startswith(("local:", "https://media.test", "https://www.youtube")) for url in requests))
        audience.keyboard.press("KeyL")
        audience.wait_for_selector("#local-media-panel")
        audience.locator("#local-media-files button").click()
        self.page.wait_for_function("document.querySelector('#screen-reports').textContent.includes('LOCAL VIDEO MISSING')")
        audience.reload()
        audience.click("#open-local-media")
        audience.wait_for_function("document.querySelector('#local-media-files').textContent.includes('No local file selected')")
        self.assertEqual(errors, [])
        self.assertEqual(self.errors, [])
        audience.close()

    def test_local_replacement_bounds_and_youtube_substitution(self):
        self.page.goto("https://studio.test" + self.show["editUrl"])
        video = self.video_file()
        # Exercise the same selector against a YouTube source without loading
        # the network player: preparation happens before the broadcast starts.
        youtube = self.fixture.asset(kind="youtube")
        saved = self.fixture.save(self.show, [self.fixture.cue("Film", kind="youtube", assetId=youtube["id"], duration=3)]).json
        self.page.goto("https://studio.test" + saved["url"])
        self.page.click("#open-local-media")
        self.page.click("#load-local-media")
        self.page.wait_for_selector("#local-media-files input")
        self.page.set_input_files("#local-media-files input", video)
        self.page.wait_for_function("document.querySelector('#local-media-status').textContent.includes('too short')")
        self.assertIn("No local file selected", self.page.locator("#local-media-files").text_content())
        self.fixture.save(saved, [self.fixture.cue("Film", kind="youtube", assetId=youtube["id"], duration=1.5)])
        self.page.click("#load-local-media")
        self.page.wait_for_function("document.querySelector('#local-media-files').textContent.includes('1.50s')")
        self.page.set_input_files("#local-media-files input", video)
        self.page.wait_for_function("document.querySelector('#local-media-status').textContent.includes('Local video selected')")
        state = self.fixture.client.put(f"/presentations/api/shows/{saved['id']}/live", json={"version": 0, "action": "start"}).json
        self.page.wait_for_function("document.querySelector('#preview video')?.readyState >= 2")
        self.assertEqual(self.page.locator("#preview iframe").count(), 0)
        self.assertTrue(self.page.locator("#preview video").get_attribute("src").startswith("blob:"))
        self.fixture.client.put(f"/presentations/api/shows/{saved['id']}/live", json={"version": state["version"], "action": "stop"})
        self.assertEqual(self.errors, [])

    def test_operator_countdown_emergency_calibration_and_keyboard_pedal(self):
        self.context.add_init_script("""window.testMidi = {id:'concert-pedal'};
          navigator.requestMIDIAccess = async () => ({inputs:new Map([['concert-pedal',window.testMidi]])});""")
        self.page.goto("https://studio.test" + self.show["controlUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Ready.')")
        self.page.click('[data-action="start"]')
        self.page.wait_for_function("document.querySelector('#version-status').textContent.includes('On air')")
        self.page.wait_for_function("document.querySelector('#operator-note').textContent.includes('Wait for conductor')")
        self.assertIn("remaining", self.page.locator("#cue-countdown").text_content())
        self.page.click('[data-action="pause"]')
        self.page.wait_for_function("document.querySelector('#clock').textContent.includes('Paused')")
        self.page.click("#blackout")
        self.page.wait_for_function("document.querySelector('#blackout').getAttribute('aria-pressed') === 'true'")
        self.page.click("#mute-all")
        self.page.wait_for_function("document.querySelector('#mute-all').getAttribute('aria-pressed') === 'true'")
        self.page.click('[data-action="return"]')
        self.page.wait_for_function("document.querySelector('#blackout').getAttribute('aria-pressed') === 'false'")
        self.page.select_option('#output-form [name="aspect"]', "4:3")
        self.page.select_option('#output-form [name="pattern"]', "grid")
        self.page.check('#output-form [name="safeArea"]')
        self.page.click("#output-form button")
        self.page.wait_for_function("document.querySelector('.output-overlay').dataset.pattern === 'grid'")
        self.page.click('[data-action="return"]')
        self.page.wait_for_function("document.querySelector('.output-overlay').dataset.pattern === 'off'")
        self.assertEqual(self.page.locator("#blackout").get_attribute("aria-pressed"), "false")
        self.page.locator("#visual-bindings button").first.click()
        self.page.keyboard.press("F8")
        self.page.check("#visual-input-enabled")
        self.page.click("#show-heading")
        self.page.keyboard.press("F8")
        self.page.wait_for_function("document.querySelector('#operator-note').textContent === '' && document.querySelector('#clock').textContent.startsWith('30.')")
        self.page.keyboard.press("F8")
        self.page.click("#enable-visual-midi")
        self.page.wait_for_function("document.querySelector('#visual-input-status').textContent.includes('1 MIDI')")
        self.page.locator("#visual-bindings button").nth(4).click()
        self.page.evaluate("window.testMidi.onmidimessage({data:[144,60,127]})")
        self.page.evaluate("window.testMidi.onmidimessage({data:[128,60,0]})")
        self.page.wait_for_timeout(320)
        self.page.evaluate("window.testMidi.onmidimessage({data:[144,60,127]})")
        self.page.wait_for_function("document.querySelector('#clock').textContent.includes('Paused')")
        self.page.click("#run-preflight")
        self.page.wait_for_function("document.querySelector('#preflight-status').textContent.includes('0 failed, 0 warnings')")
        self.assertEqual(self.errors, [])

    def test_audience_reports_readiness_and_receives_output_configuration(self):
        self.page.goto("https://studio.test" + self.show["controlUrl"])
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Ready.')")
        self.page.click('[data-action="start"]')
        audience = self.context.new_page()
        audience.goto("https://studio.test" + self.show["url"])
        audience.wait_for_function("document.querySelector('#preview img')?.naturalWidth > 0")
        self.page.wait_for_function("document.querySelector('#screen-reports').textContent.includes('Ready')")
        self.page.select_option('#output-form [name="aspect"]', "4:3")
        self.page.fill('#output-form [name="scale"]', "80")
        self.page.select_option('#output-form [name="pattern"]', "bars")
        self.page.click("#output-form button")
        audience.wait_for_function("document.querySelector('.output-overlay').dataset.pattern === 'bars'")
        self.assertIn("scale(0.8)", audience.locator("#preview").get_attribute("style"))
        audience.wait_for_function("""() => {
          const box = document.querySelector('#preview').getBoundingClientRect();
          return Math.abs(box.width / box.height - 4/3) < 0.001;
        }""")
        self.page.click('[data-action="return"]')
        audience.wait_for_function("document.querySelector('.output-overlay').dataset.pattern === 'off'")
        audience.close()
        self.assertEqual(self.errors, [])

    def test_downloaded_show_plays_embedded_media_with_network_disabled(self):
        self.page.goto(f"https://studio.test/presentations/{self.show['id']}/local/")
        self.page.wait_for_function("document.querySelector('#local-heading').textContent.includes('local playback')")
        self.page.click("#cache-local")
        self.page.wait_for_function("/Uploaded media cached|Using cached|Caching stopped/.test(document.querySelector('#status').textContent)")
        self.assertNotIn("Caching stopped", self.page.locator("#status").text_content())
        self.page.wait_for_function("document.querySelector('#preview img')?.src.startsWith('blob:')")
        with tempfile.TemporaryDirectory(prefix="concert-offline-") as directory:
            destination = Path(directory) / "show.html"
            with self.page.expect_download() as download:
                self.page.click("#download-local")
            download.value.save_as(str(destination))
            offline = self.browser.new_context(offline=True)
            local = offline.new_page()
            errors = []
            local.on("pageerror", lambda error: errors.append(str(error)))
            local.goto(destination.as_uri())
            local.wait_for_function("document.querySelector('#local-heading').textContent.includes('local playback')")
            local.wait_for_function("document.querySelector('#preview img')?.complete && document.querySelector('#preview img').naturalWidth > 0")
            self.assertTrue(local.locator("#preview img").get_attribute("src").startswith("data:image/png"))
            local.click('[data-local="play"]')
            local.wait_for_function("document.querySelector('#clock').textContent.includes('Playing')")
            local.click('[data-local="next"]')
            local.wait_for_function("document.querySelector('#clock').textContent.startsWith('30.')")
            local.click("#fullscreen-local")
            local.wait_for_function("document.fullscreenElement?.id === 'preview'")
            local.keyboard.press("KeyB")
            local.wait_for_function("[...document.querySelectorAll('.media-layer')].every(layer => layer.style.opacity === '0')")
            local.evaluate("document.exitFullscreen()")
            local.wait_for_function("!document.fullscreenElement && document.querySelector('#preview').style.position === ''")
            self.assertEqual(errors, [])
            offline.close()
        self.assertEqual(self.errors, [])

    def test_operator_editor_notes_persist_and_do_not_reach_audience(self):
        self.page.goto("https://studio.test" + self.show["editUrl"])
        self.page.wait_for_function("document.querySelectorAll('.timeline-cue').length === 2")
        self.page.locator(".timeline-cue").first.click()
        self.page.fill('[name="note"]', "Private stage manager cue")
        self.page.uncheck("#cue-marker")
        self.page.click('#cue-form button[type="submit"]')
        self.page.click("#save-show")
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Presentation saved')")
        saved = self.fixture.client.get(f"/presentations/api/shows/{self.show['id']}").json
        self.assertEqual(saved["cues"][0]["note"], "Private stage manager cue")
        self.assertFalse(saved["cues"][0]["marker"])
        self.assertEqual(self.errors, [])
