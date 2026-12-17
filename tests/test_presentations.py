"""Isolated API and browser tests for layered presentations (no app startup jobs)."""
import io
import os
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy

from models import init_models
from presentationstudio import presentations_bp
from clicktrack import clicktrack_bp


class PresentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.app = Flask(__name__, template_folder=str(root / "templates"), static_folder=str(root / "assets"))
        cls.app.config.update(TESTING=True, SECRET_KEY="presentation-tests",
                              SQLALCHEMY_DATABASE_URI="sqlite:///:memory:")
        cls.db = SQLAlchemy(cls.app)
        cls.models = init_models(cls.db)
        cls.app.db = cls.db
        cls.app.StudioPresentation = cls.models["StudioPresentation"]
        cls.app.PresentationAsset = cls.models["PresentationAsset"]
        cls.app.ClickTrack = cls.models["ClickTrack"]
        cls.app.User = cls.models["User"]
        cls.app.ClickTrackVideoDraft = cls.models["ClickTrackVideoDraft"]
        login = LoginManager(cls.app)
        login.login_view = "login"

        @login.user_loader
        def load_user(user_id):
            return cls.db.session.get(cls.models["User"], int(user_id))

        cls.app.add_url_rule("/", endpoint="index", view_func=lambda: "")
        cls.app.add_url_rule("/login", endpoint="login", view_func=lambda: "Sign in")
        cls.app.register_blueprint(clicktrack_bp)
        cls.app.register_blueprint(presentations_bp)

    def setUp(self):
        with self.app.app_context():
            self.db.create_all()
            admin = self.models["User"](username="admin", email="admin@example.invalid", password_hash="unused", role="admin")
            other = self.models["User"](username="other", email="other@example.invalid", password_hash="unused", role="admin")
            viewer = self.models["User"](username="viewer", email="viewer@example.invalid", password_hash="unused", role="viewer")
            self.db.session.add_all([admin, other, viewer])
            self.db.session.commit()
            self.admin_id, self.other_id, self.viewer_id = admin.id, other.id, viewer.id
        self.client = self.login(self.admin_id)
        self.guest = self.app.test_client()

    def login(self, user_id):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session["_user_id"] = str(user_id)
            session["_fresh"] = True
        return client

    def tearDown(self):
        with self.app.app_context():
            self.db.session.remove()
            self.db.drop_all()

    def create(self):
        response = self.client.post("/presentations/api/shows", json={"title": "Concert"})
        self.assertEqual(response.status_code, 201)
        return response.json

    def asset(self, kind="image", owner=None, duration=None):
        with self.app.app_context():
            asset = self.models["PresentationAsset"](user_id=owner or self.admin_id,
                name="Test " + kind, kind=kind, url="abcdefghijk" if kind == "youtube" else "https://media.test/example." + ("png" if kind == "image" else "mp4"),
                duration=duration)
            self.db.session.add(asset)
            self.db.session.commit()
            return asset.to_dict()

    def cue(self, cue_id="one", kind="blank", lane="picture", start=0, duration=5, **kwargs):
        return {"id": cue_id, "name": cue_id, "kind": kind, "lane": lane, "start": start,
                "duration": duration, "transition": "cut", "fade": 0.8, "fadeOut": 0,
                "advance": "auto", "offset": 0, "volume": 0, **kwargs}

    def save(self, show, cues, **extra):
        return self.client.put(f"/presentations/api/shows/{show['id']}", json={
            "revision": show["revision"], "title": show["title"], "cues": cues, **extra,
        })

    def test_permissions_ownership_and_public_link_lifecycle(self):
        show = self.create()
        self.assertEqual(self.guest.get("/presentations/").status_code, 302)
        viewer, other = self.login(self.viewer_id), self.login(self.other_id)
        for client, expected in ((self.guest, 401), (viewer, 403)):
            for path in ("/presentations/api/shows", "/presentations/api/assets"):
                self.assertEqual(client.get(path).status_code, expected)
                self.assertEqual(client.post(path, json={}).status_code, expected)
            self.assertEqual(client.put(f"/presentations/api/shows/{show['id']}/live", json={}).status_code, expected)
        self.assertEqual(other.get(f"/presentations/api/shows/{show['id']}").status_code, 404)
        for path in ("/presentations/", show["editUrl"], show["controlUrl"], show["url"]):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        self.assertEqual(self.guest.get(show["url"] + "state").headers["Cache-Control"], "no-store")
        self.assertFalse(self.guest.get(show["url"] + "state").json["active"])
        self.assertEqual(self.guest.post(show["url"] + "state", json={}).status_code, 405)
        self.assertEqual(self.save(show, [self.cue()]).status_code, 200)
        live_path = f"/presentations/api/shows/{show['id']}/live"
        live = self.client.put(live_path, json={"version": 0, "action": "start"}).json
        self.assertTrue(self.guest.get(show["url"] + "state").json["active"])
        self.assertEqual(self.client.put(live_path, json={"version": 0, "action": "pause"}).status_code, 409)
        revoked = self.client.put(live_path, json={"version": live["version"], "action": "revoke"}).json
        self.assertNotEqual(revoked["url"], show["url"])
        self.assertEqual(self.guest.get(show["url"]).status_code, 404)
        self.assertFalse(self.guest.get(revoked["url"] + "state").json["active"])

    def test_performance_home_only_shows_media_centre_to_admins(self):
        self.assertEqual(self.guest.get("/live/home/").status_code, 302)
        admin_home = self.client.get("/live/home/")
        self.assertEqual(admin_home.status_code, 200)
        self.assertIn(b'Open Click Tracks', admin_home.data)
        self.assertIn(b'href="/presentations/"', admin_home.data)
        self.assertIn(b'Open Media Centre', admin_home.data)
        for role in ("viewer", "editor", "performer"):
            with self.app.app_context():
                user = self.db.session.get(self.models["User"], self.viewer_id)
                user.role = role
                self.db.session.commit()
            client = self.login(self.viewer_id)
            home = client.get("/live/home/")
            self.assertEqual(home.status_code, 200)
            self.assertIn(b'Open Click Tracks', home.data)
            self.assertNotIn(b'Media Centre', home.data)
            self.assertNotIn(b'/presentations/', home.data)
            for path in ("/presentations/", "/presentations/api/shows", "/presentations/api/assets"):
                self.assertEqual(client.get(path).status_code, 403)
        media = self.client.get("/presentations/")
        self.assertIn(b'Media Centre', media.data)
        self.assertIn(b'href="/live/home/"', media.data)

    def test_timeline_validation_and_revision_conflicts(self):
        show = self.create()
        image, video, audio = self.asset(), self.asset("video", duration=20), self.asset("audio", duration=30)
        cues = [self.cue(kind="image", assetId=image["id"], advance="manual"),
                self.cue("next", start=5, kind="video", assetId=video["id"], transition="crossfade", volume=0.37, muted=True),
                self.cue("caption", lane="text", kind="text", text="<b>Literal text</b>"),
                self.cue("music", lane="audio", kind="audio", assetId=audio["id"], volume=1)]
        saved = self.save(show, cues)
        self.assertEqual(saved.status_code, 200, saved.json)
        self.assertEqual(saved.json["revision"], 2)
        video_cue = next(cue for cue in saved.json["cues"] if cue["id"] == "next")
        self.assertTrue(video_cue["muted"])
        self.assertEqual(video_cue["volume"], 0.37)
        self.assertFalse(next(cue for cue in saved.json["cues"] if cue["id"] == "music")["muted"])
        self.assertEqual(self.save(show, cues).status_code, 409)
        show = saved.json
        for invalid in (
            {**cues[0], "start": True}, {**cues[0], "duration": -1},
            {**cues[0], "fade": 6}, {**cues[0], "start": float("inf")},
            {**cues[1], "offset": 19}, {**cues[2], "color": "url(evil)"},
            {**cues[2], "text": ""}, {**cues[0], "lane": "audio"},
            {**cues[0], "assetId": self.asset(owner=self.other_id)["id"]},
            {**cues[1], "muted": "false"}, {**cues[1], "muted": 1},
            {**cues[1], "volume": 1.01}, {**cues[1], "volume": -0.01},
        ):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.save(show, [invalid]).status_code, 400)
        self.assertEqual(self.save(show, [self.cue(), self.cue("contained", start=1, duration=2)]).status_code, 400)
        self.assertEqual(self.save(show, [self.cue(), self.cue()]).status_code, 400)

    def test_partial_crossfade_overlaps_and_invalid_nested_or_three_way_overlaps(self):
        for lane, kind in (("picture", "blank"), ("text", "text"), ("audio", "audio")):
            with self.subTest(lane=lane):
                extra = {"text": "Caption"} if kind == "text" else (
                    {"assetId": self.asset("audio", duration=30)["id"]} if kind == "audio" else {})
                def cue(name, start, duration=5):
                    return self.cue(name, lane=lane, kind=kind, start=start, duration=duration,
                                    transition="crossfade", **extra)
                show = self.create()
                for invalid in (
                    [cue("a", 0), cue("b", 0, 6)],
                    [cue("a", 0), cue("b", 2, 2)],
                    [cue("a", 0), cue("b", 2, 3)],
                    [cue("a", 0), cue("b", 2), cue("c", 4)],
                ):
                    self.assertEqual(self.save(show, invalid).status_code, 400)
                saved = self.save(show, [cue("a", 0), cue("b", 4), cue("c", 8)])
                self.assertEqual(saved.status_code, 200, saved.json)
                compiled = self.client.get(f"/presentations/api/shows/{show['id']}/compiled").json
                self.assertEqual([item["start"] for item in compiled["cues"]], [0, 4, 8])

    def test_controller_shows_saved_version_and_flags_live_and_linked_set_changes(self):
        old_image, new_image, logo = self.asset(), self.asset(), self.asset()
        show = self.save(self.create(), [self.cue(kind="image", assetId=old_image["id"])]).json
        path = f"/presentations/api/shows/{show['id']}/live"
        preview = self.client.get(path).json
        self.assertFalse(preview["active"])
        self.assertFalse(preview["hasSavedChanges"])
        self.assertEqual(preview["show"]["cues"][0]["assetId"], old_image["id"])
        live = self.client.put(path, json={"version": preview["version"], "action": "start"}).json
        self.assertFalse(live["hasSavedChanges"])
        show = self.save(show, [self.cue(kind="image", assetId=new_image["id"])]).json
        live = self.client.get(path).json
        self.assertTrue(live["hasSavedChanges"])
        self.assertEqual(live["show"]["cues"][0]["assetId"], old_image["id"])
        self.assertEqual(self.guest.get(show["url"] + "state").json["show"]["cues"][0]["assetId"], old_image["id"])
        live = self.client.put(path, json={"version": live["version"], "action": "start"}).json
        self.assertFalse(live["hasSavedChanges"])
        self.assertEqual(live["show"]["cues"][0]["assetId"], new_image["id"])
        concert = self.save(self.create(), [], programme={"sets": [show["id"]], "placeholderId": logo["id"]}).json
        concert_path = f"/presentations/api/shows/{concert['id']}/live"
        live = self.client.put(concert_path, json={"version": 0, "action": "start"}).json
        self.assertFalse(live["hasSavedChanges"])
        show = self.save(show, [self.cue(kind="image", assetId=old_image["id"])]).json
        self.assertTrue(self.client.get(concert_path).json["hasSavedChanges"])
        # Stopping releases the old snapshot in the controller, but never exposes an offline preview publicly.
        current = self.client.get(path).json
        stopped = self.client.put(path, json={"version": current["version"], "action": "stop"}).json
        self.assertFalse(stopped["active"])
        self.assertEqual(stopped["show"]["cues"][0]["assetId"], old_image["id"])
        self.assertFalse(self.client.get(path).json["hasSavedChanges"])
        self.assertEqual(self.guest.get(show["url"] + "state").json["show"]["cues"], [])

    def test_youtube_detected_duration_permissions_and_validation(self):
        youtube = self.asset("youtube")
        endpoint = f"/presentations/api/assets/{youtube['id']}/youtube-duration"
        self.assertEqual(self.guest.put(endpoint, json={"duration": 120}).status_code, 401)
        self.assertEqual(self.login(self.viewer_id).put(endpoint, json={"duration": 120}).status_code, 403)
        self.assertEqual(self.login(self.other_id).put(endpoint, json={"duration": 120}).status_code, 404)
        for value in (None, True, 0, -1, "120", float("inf"), 31536001):
            self.assertEqual(self.client.put(endpoint, json={"duration": value}).status_code, 400)
        image = self.asset()
        self.assertEqual(self.client.put(
            f"/presentations/api/assets/{image['id']}/youtube-duration", json={"duration": 120}).status_code, 400)
        response = self.client.put(endpoint, json={"duration": 123.4567})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["duration"], 123.457)
        show = self.create()
        self.assertEqual(self.save(show, [self.cue(kind="youtube", assetId=youtube["id"],
                                                  offset=23.457, duration=100)]).status_code, 200)
        self.assertEqual(self.save(show, [self.cue(kind="youtube", assetId=youtube["id"],
                                                  offset=24, duration=100)]).status_code, 400)

    def test_uploaded_media_and_youtube_validation(self):
        data = {"url": "https://youtu.be/abcdefghijk", "name": "Film excerpt"}
        yt = self.client.post("/presentations/api/assets/youtube", json=data)
        self.assertEqual(yt.status_code, 201)
        self.assertEqual(yt.json["kind"], "youtube")
        for url in ("javascript:alert(1)", "https://evil.test/watch?v=abcdefghijk", "https://youtube.com/watch?v=bad", "https://[bad"):
            self.assertEqual(self.client.post("/presentations/api/assets/youtube", json={**data, "url": url}).status_code, 400)
        show = self.create()
        long_show = self.save(show, [self.cue(kind="youtube", assetId=yt.json["id"], duration=7200, offset=120)])
        self.assertEqual(long_show.status_code, 200, long_show.json)
        self.assertEqual(long_show.json["cues"][0]["duration"], 7200)
        self.assertEqual(self.save(long_show.json, [self.cue(
            kind="youtube", assetId=yt.json["id"], duration=86400, start=1
        )]).status_code, 400)

        upload_data = {"publicId": f"jackcapstaff/presentations/{self.admin_id}/" + "a" * 32, "name": "clip.mp4"}
        def upload():
            return self.client.post("/presentations/api/assets", json=upload_data)

        with patch.dict(os.environ, {"CLOUDINARY_URL": ""}):
            self.assertEqual(upload().status_code, 503)
        result = {"resource_type": "video", "duration": 30, "width": 1280, "height": 720,
                  "format": "mp4", "bytes": 1000, "secure_url": "https://res.cloudinary.com/test/video/upload/clip.mp4"}
        with patch.dict(os.environ, {"CLOUDINARY_URL": "cloudinary://test:test@test"}):
            with patch("presentationstudio.cloudinary.config", return_value=SimpleNamespace(
                cloud_name="test", api_key="test-key", api_secret="test-secret"
            )):
                signed = self.client.post("/presentations/api/uploads/sign", json={"name": "clip.mp4", "size": 1000})
                self.assertEqual(signed.status_code, 200, signed.json)
                self.assertEqual(signed.json["endpoint"], "https://api.cloudinary.com/v1_1/test/video/upload")
                self.assertIn("signature", signed.json["parameters"])
                self.assertNotIn("api_secret", signed.json["parameters"])
                self.assertEqual(self.client.post("/presentations/api/uploads/sign", json={
                    "name": "clip.mp4", "size": 100 * 1024 * 1024
                }).status_code, 200)
                self.assertEqual(self.client.post("/presentations/api/uploads/sign", json={
                    "name": "clip.mp4", "size": 100 * 1024 * 1024 + 1
                }).status_code, 400)
            result["duration"] = 180
            with patch("presentationstudio.cloudinary.api.resource", return_value=result) as uploader:
                response = upload()
                self.assertEqual(response.status_code, 201, response.json)
                self.assertEqual(response.json["duration"], 180)
                self.assertEqual(uploader.call_args.kwargs["resource_type"], "video")
                asset_id = response.json["id"]
                self.assertEqual(upload().status_code, 200)
                self.assertEqual(uploader.call_count, 1)
            upload_data["publicId"] = f"jackcapstaff/presentations/{self.admin_id}/" + "b" * 32
            with patch("presentationstudio.cloudinary.api.resource", return_value={**result, "duration": 181}), \
                 patch("presentationstudio.cloudinary.uploader.destroy", return_value={"result": "ok"}) as cleanup:
                self.assertEqual(upload().status_code, 400)
                cleanup.assert_called_once()
            from cloudinary.exceptions import Error
            with patch("presentationstudio.cloudinary.api.resource", side_effect=Error("Test failure")):
                with self.assertLogs(self.app.logger, level="ERROR"):
                    self.assertEqual(upload().status_code, 502)
            upload_data["publicId"] = f"jackcapstaff/presentations/{self.other_id}/" + "b" * 32
            self.assertEqual(upload().status_code, 400)
            with patch("presentationstudio.cloudinary.uploader.destroy", return_value={"result": "ok"}):
                self.assertEqual(self.client.delete(f"/presentations/api/assets/{asset_id}", json={}).status_code, 200)
        self.assertEqual(self.client.post("/presentations/api/assets", data={"file": (io.BytesIO(b"x"), "clip.mp4")}).status_code, 400)

    def test_used_media_cannot_be_deleted_until_saved_and_live_references_are_removed(self):
        image = self.asset()
        show = self.save(self.create(), [self.cue(kind="image", assetId=image["id"])]).json
        path = f"/presentations/api/assets/{image['id']}"
        self.assertEqual(self.login(self.other_id).delete(path, json={}).status_code, 404)
        self.assertEqual(self.client.delete(path, json={}).status_code, 409)
        live_path = f"/presentations/api/shows/{show['id']}/live"
        live = self.client.put(live_path, json={"version": 0, "action": "start"}).json
        self.save(show, [self.cue()])
        self.assertEqual(self.client.delete(path, json={}).status_code, 409)
        self.client.put(live_path, json={"version": live["version"], "action": "stop"})
        self.assertEqual(self.client.delete(path, json={}).status_code, 200)

    def test_musical_links_validate_positions_and_freeze_broadcast_snapshot(self):
        created = self.client.post("/live/api/tracks", json={"title": "Musical set", "sections": [
            {"name": "Opening", "bars": 4, "num": 4, "den": 4, "countIn": 0},
            {"name": "Wait", "type": "pause"}, {"name": "Finale", "bars": 2},
        ]})
        self.assertEqual(created.status_code, 201, created.json)
        track = self.client.get("/presentations/api/music-tracks").json["tracks"][0]
        show = self.create()
        cues = [self.cue("first", duration=10), self.cue("second", start=10, duration=20)]
        music = {"trackId": track["id"], "signature": track["signature"], "holds": {"1": "continue"}, "events": [
            {"id": "opening", "section": 0, "bar": 1, "beat": 1, "cueId": "first", "mode": "hold"},
            {"id": "change", "section": 0, "bar": 3, "beat": 2, "cueId": "second", "mode": "run"},
        ]}
        saved = self.save(show, cues, music=music)
        self.assertEqual(saved.status_code, 200, saved.json)
        show = saved.json
        path = f"/presentations/api/shows/{show['id']}"
        for invalid in (
            {**music, "signature": "old"}, {**music, "trackId": 999999},
            {**music, "events": [{**music["events"][0], "bar": 5}]},
            {**music, "events": [{**music["events"][0], "beat": 5}]},
            {**music, "events": [{**music["events"][0], "cueId": "missing"}]},
            {**music, "events": [music["events"][0], music["events"][0]]},
            {**music, "holds": {"999": "pause"}},
        ):
            self.assertIn(self.save(show, cues, music=invalid).status_code, (400, 409))
        live = self.client.put(path + "/live", json={"version": 0, "action": "start"}).json
        self.assertFalse(live["playing"])
        session = live["show"]["music"]["session"]
        performer_url = f"/presentations/{show['id']}/music/{session}/"
        self.assertEqual(self.guest.get(performer_url).status_code, 302)
        self.assertEqual(self.login(self.other_id).get(performer_url).status_code, 404)
        performer = self.client.get(performer_url)
        self.assertEqual(performer.status_code, 200)
        self.assertIn(b'musicBridge:', performer.data)
        version = live["version"]
        def command(**values):
            nonlocal version
            result = self.client.put(path + "/live", json={"version": version, "action": "music",
                "session": session, "playing": True, **values})
            if result.status_code == 200:
                version = result.json["version"]
            return result
        held = command(eventId="opening", elapsed=0.1).json
        self.assertEqual(held["position"], 0)
        self.assertFalse(held["playing"])
        self.assertTrue(held["musicFrozen"])
        running = command(eventId="change", elapsed=0.2).json
        self.assertEqual(running["position"], 10.2)
        self.assertTrue(running["playing"])
        self.assertFalse(running["musicFrozen"])
        self.assertEqual(command(session="wrong").status_code, 409)
        self.assertEqual(command(eventId="missing").status_code, 400)
        self.assertFalse(command(playing=False).json["playing"])
        self.assertNotIn("music", self.guest.get(show["url"] + "state").json["show"])
        # A running musical snapshot survives track edits; restarting requires a reviewed link.
        changed = self.client.put(f"/live/api/tracks/{track['id']}", json={
            "title": track["title"], "sections": [{**section, "bpm": 80} for section in track["sections"]],
        })
        self.assertEqual(changed.status_code, 200)
        self.assertTrue(command().json["playing"])
        self.assertEqual(self.client.put(path + "/live", json={"version": version, "action": "start"}).status_code, 409)
        programme = {"sets": [show["id"]], "placeholderId": self.asset()["id"]}
        concert = self.save(self.create(), [], programme=programme).json
        self.assertEqual(self.client.get(f"/presentations/api/shows/{concert['id']}/compiled").status_code, 409)

    def test_video_local_hits_and_nested_concert_music_compilation(self):
        created = self.client.post("/live/api/tracks", json={"title": "Film score", "sections": [
            {"name": "First scene", "bpm": 120, "bars": 8, "countIn": 0},
            {"name": "Wait", "type": "pause"},
            {"name": "Second scene", "bpm": 90, "bars": 8, "countIn": 0},
        ]})
        self.assertEqual(created.status_code, 201)
        track = self.client.get("/presentations/api/music-tracks").json["tracks"][0]
        cues = [
            self.cue("video-one", kind="youtube", assetId=self.asset("youtube")["id"], offset=30, duration=20),
            self.cue("video-two", kind="video", assetId=self.asset("video", duration=100)["id"],
                     offset=60, start=20, duration=30),
        ]
        music = {"trackId": track["id"], "signature": track["signature"], "holds": {"1": "continue"}, "events": [
            {"id": "hit-one", "section": 0, "bar": 1, "beat": 1, "cueId": "video-one", "mediaTime": 32.125, "mode": "run"},
            {"id": "hit-two", "section": 2, "bar": 1, "beat": 1, "cueId": "video-two", "mediaTime": 65, "mode": "hold"},
        ]}
        show = self.create()
        for value in (True, "32", -1, 29.999, 50):
            invalid = {**music, "events": [{**music["events"][0], "mediaTime": value}]}
            self.assertEqual(self.save(show, cues, music=invalid).status_code, 400)
        self.assertEqual(self.save(show, [self.cue("video-one")], music={
            **music, "events": [music["events"][0]]}).status_code, 400)
        show = self.save(show, cues, music=music).json
        path = f"/presentations/api/shows/{show['id']}"
        live = self.client.put(path + "/live", json={"version": 0, "action": "start"}).json
        def trigger(state, event_id, elapsed=0):
            response = self.client.put(path + "/live", json={"version": state["version"], "action": "music",
                "session": state["show"]["music"]["session"], "eventId": event_id, "elapsed": elapsed, "playing": True})
            self.assertEqual(response.status_code, 200, response.json)
            return response.json
        hit = trigger(live, "hit-one", 0.1)
        self.assertAlmostEqual(hit["position"], 2.225)
        hit = trigger(hit, "hit-two", 0.1)
        self.assertEqual(hit["position"], 25)
        self.assertFalse(hit["playing"])
        self.assertTrue(hit["musicFrozen"])
        logo = self.asset()
        visual_set = self.save(self.create(), [self.cue("unscored", start=1, duration=5)], title="Visuals only").json
        nested = self.save(self.create(), [], programme={
            "sets": [show["id"], visual_set["id"]], "placeholderId": logo["id"]}).json
        concert = self.save(self.create(), [], programme={
            "sets": [nested["id"], show["id"]], "placeholderId": logo["id"]}).json
        path = f"/presentations/api/shows/{concert['id']}"
        compiled = self.client.get(path + "/compiled")
        self.assertEqual(compiled.status_code, 200, compiled.json)
        combined = compiled.json["music"]
        self.assertEqual([section["type"] for section in combined["track"]["sections"]],
                         ["click", "pause", "click", "pause", "pause", "pause", "click", "pause", "click"])
        self.assertEqual(len({event["id"] for event in combined["events"]}), 7)
        self.assertEqual([event["section"] for event in combined["events"]], [0, 2, 3, 4, 5, 6, 8])
        self.assertEqual(combined["holds"], {"1": "continue", "3": "pause", "4": "continue", "5": "pause", "7": "continue"})
        self.assertEqual(combined["track"]["videoOffset"], 0)
        self.assertIsNone(combined["track"]["videoDraftId"])
        live = self.client.put(path + "/live", json={"version": 0, "action": "start"}).json
        session = live["show"]["music"]["session"]
        first = trigger(live, "0/0/hit-one", 100)
        self.assertAlmostEqual(first["position"], 49.999)
        self.assertFalse(first["playing"])
        interval = trigger(first, "generated-0/interval-0", 10)
        self.assertEqual(interval["position"], 50)
        self.assertFalse(interval["playing"])
        self.assertTrue(interval["musicFrozen"])
        unscored = trigger(interval, "generated-0/1/unscored")
        self.assertEqual(unscored["position"], 50.1)
        self.assertTrue(unscored["playing"])
        second = trigger(unscored, "1/hit-two")
        self.assertAlmostEqual(second["position"], 81.2)
        # Repeated child sets receive unique event/cue IDs; a running concert is immutable.
        changed = self.save(show, cues, music={**music, "events": [
            {**music["events"][0], "mediaTime": 35}, music["events"][1]]})
        self.assertEqual(changed.status_code, 200)
        frozen = self.client.get(path + "/live").json
        self.assertEqual(frozen["show"]["music"]["session"], session)
        self.assertEqual(frozen["show"]["music"]["events"][0]["mediaTime"], 32.125)
        public = self.guest.get(concert["url"] + "state").json
        self.assertNotIn("music", public["show"])
        self.assertIn("musicBoundary", public)

    def test_linked_concert_compilation_intervals_snapshot_and_cycles(self):
        logo = self.asset()
        sets = [self.save(self.create(), [self.cue(duration=2, advance="manual"),
                self.cue("music", lane="audio", kind="audio", duration=2, assetId=self.asset("audio", duration=10)["id"]) ]).json
                for _ in range(3)]
        concert = self.create()
        programme = {"sets": [item["id"] for item in sets], "placeholderId": logo["id"]}
        concert = self.save(concert, [], programme=programme).json
        self.assertEqual(concert["programme"], programme)
        path = f"/presentations/api/shows/{concert['id']}"
        compiled = self.client.get(path + "/compiled")
        self.assertEqual(compiled.status_code, 200, compiled.json)
        cues = compiled.json["cues"]
        self.assertEqual(len({cue["id"] for cue in cues}), len(cues))
        intervals = [cue for cue in cues if cue["kind"] == "image"]
        self.assertEqual([cue["start"] for cue in intervals], [2, 4.1])
        self.assertTrue(all(cue["advance"] == "manual" for cue in intervals))
        first = next(cue for cue in cues if cue["start"] == 0 and cue["lane"] == "picture")
        self.assertEqual(first["advance"], "auto")
        self.assertEqual(self.login(self.other_id).get(path + "/compiled").status_code, 404)
        self.assertEqual(self.guest.get(path + "/compiled").status_code, 401)
        self.assertEqual(self.client.delete(f"/presentations/api/shows/{sets[0]['id']}",
            json={"revision": sets[0]["revision"]}).status_code, 409)
        self.assertEqual(self.client.delete(f"/presentations/api/assets/{logo['id']}", json={}).status_code, 409)
        for invalid in (
            {"sets": [concert["id"]], "placeholderId": logo["id"]},
            {"sets": [999999], "placeholderId": logo["id"]},
            {"sets": [sets[0]["id"]], "placeholderId": self.asset(owner=self.other_id)["id"]},
            {"sets": [True], "placeholderId": logo["id"]},
        ):
            self.assertEqual(self.save(concert, [], programme=invalid).status_code, 400)
        self.assertEqual(self.save(sets[0], [], programme={
            "sets": [concert["id"]], "placeholderId": logo["id"],
        }).status_code, 400)
        version = 0
        clock = time.time()
        def command(action):
            nonlocal version
            with patch("presentationstudio.time.time", return_value=clock):
                result = self.client.put(path + "/live", json={"version": version, "action": action})
            self.assertEqual(result.status_code, 200, result.json)
            version = result.json["version"]
            return result.json
        command("start")
        clock += 3
        held = command("heartbeat")
        self.assertFalse(held["playing"])
        self.assertAlmostEqual(held["position"], 2.099)
        clock += 300
        self.assertAlmostEqual(command("heartbeat")["position"], 2.099)
        self.assertEqual(command("next")["position"], 2.1)
        # Edits to linked sets affect a subsequent start, never the active snapshot.
        sets[0] = self.save(sets[0], [self.cue(duration=10)]).json
        self.assertEqual(command("heartbeat")["show"]["cues"][0]["duration"], 2)
        self.assertEqual(command("start")["show"]["cues"][0]["duration"], 10)
        nested = self.save(self.create(), [], programme={
            "sets": [concert["id"], concert["id"]], "placeholderId": logo["id"],
        }).json
        nested_show = self.client.get(f"/presentations/api/shows/{nested['id']}/compiled")
        self.assertEqual(nested_show.status_code, 200, nested_show.json)
        self.assertEqual(len({cue["id"] for cue in nested_show.json["cues"]}), len(nested_show.json["cues"]))

    def test_placeholder_pauses_all_layers_resumes_and_preserves_selection(self):
        image = self.asset()
        foreign = self.asset(owner=self.other_id)
        show = self.save(self.create(), [self.cue(duration=60), self.cue("next", start=60)]).json
        path = f"/presentations/api/shows/{show['id']}/live"
        clock = time.time()
        version = 0
        def command(action, expected=200, **extra):
            nonlocal version
            with patch("presentationstudio.time.time", return_value=clock):
                result = self.client.put(path, json={"version": version, "action": action, **extra})
            self.assertEqual(result.status_code, expected, result.json)
            if expected == 200:
                version = result.json["version"]
            return result.json
        command("setPlaceholder", expected=400, assetId=foreign["id"])
        command("setPlaceholder", expected=400, assetId=self.asset("audio")["id"])
        command("setPlaceholder", assetId=image["id"])
        command("start")
        clock += 3
        held = command("placeholder")
        self.assertEqual(held["position"], 3)
        self.assertTrue(held["placeholder"])
        self.assertFalse(held["playing"])
        clock += 20
        held = command("heartbeat")
        self.assertEqual(held["position"], 3)
        with patch("presentationstudio.time.time", return_value=clock):
            public = self.guest.get(show["url"] + "state").json
        self.assertTrue(public["placeholder"])
        self.assertEqual(public["placeholderAsset"]["id"], image["id"])
        command("setPlaceholder", expected=400, assetId=None)
        self.assertEqual(self.client.delete(f"/presentations/api/assets/{image['id']}", json={}).status_code, 409)
        resumed = command("play")
        self.assertFalse(resumed["placeholder"])
        self.assertEqual(resumed["position"], 3)
        clock += 2
        self.assertEqual(command("heartbeat")["position"], 5)
        command("placeholder")
        jumped = command("jump", cueId="next")
        self.assertEqual(jumped["position"], 60)
        self.assertTrue(jumped["playing"])
        self.assertFalse(jumped["placeholder"])
        command("jump", expected=400, cueId="missing")
        command("stop")
        restarted = command("start")
        self.assertEqual(restarted["placeholderAsset"]["id"], image["id"])
        command("stop")
        command("setPlaceholder", assetId=None)
        self.assertEqual(self.client.delete(f"/presentations/api/assets/{image['id']}", json={}).status_code, 200)

    def test_manual_auto_layers_snapshot_seek_blackout_and_heartbeat(self):
        show = self.create()
        cues = [self.cue(advance="manual"), self.cue("two", start=5),
                self.cue("title", lane="text", kind="text", text="Hello", duration=10)]
        show = self.save(show, cues).json
        path = f"/presentations/api/shows/{show['id']}/live"
        clock = time.time()
        version = 0

        def command(action, **kwargs):
            nonlocal version
            with patch("presentationstudio.time.time", return_value=clock):
                response = self.client.put(path, json={"version": version, "action": action, **kwargs})
            self.assertEqual(response.status_code, 200, response.json)
            version = response.json["version"]
            return response.json

        command("start")
        clock += 6
        held = command("heartbeat")
        self.assertFalse(held["playing"])
        self.assertAlmostEqual(held["position"], 4.999)
        moved = command("next")
        self.assertEqual(moved["position"], 5)
        self.assertTrue(moved["playing"])
        clock += 1
        command("black")
        with patch("presentationstudio.time.time", return_value=clock):
            self.assertTrue(self.guest.get(show["url"] + "state").json["black"])
        command("pause")
        clock += 10
        self.assertEqual(command("heartbeat")["position"], 6)
        command("seek", position=2)
        self.assertEqual(command("play")["position"], 2)
        # A draft edit must not mutate the broadcast snapshot.
        self.save(show, [self.cue("changed", duration=30)])
        with patch("presentationstudio.time.time", return_value=clock):
            self.assertEqual(len(self.guest.get(show["url"] + "state").json["show"]["cues"]), 3)
        with patch("presentationstudio.time.time", return_value=clock + 9):
            stale = self.guest.get(show["url"] + "state").json
        self.assertFalse(stale["active"])
        self.assertEqual(stale["show"]["cues"], [])
        command("stop")
        self.assertFalse(command("start")["black"])

    def test_show_operator_can_run_without_editing_or_admin_privileges(self):
        show = self.save(self.create(), [self.cue()]).json
        path = f"/presentations/api/shows/{show['id']}"
        grant = self.client.put(path + "/operators", json={"usernames": ["viewer"]})
        self.assertEqual(grant.status_code, 200)
        operator = self.login(self.viewer_id)
        self.assertIn(b"Open Media Centre", operator.get("/live/home/").data)
        listed = operator.get("/presentations/api/shows").json["shows"]
        self.assertEqual([item["id"] for item in listed], [show["id"]])
        self.assertFalse(listed[0]["canEdit"])
        page = operator.get(show["controlUrl"])
        self.assertEqual(page.status_code, 200)
        self.assertNotIn(b'id="operators-form"', page.data)
        for endpoint, method in ((path, "PUT"), (path + "/duplicate", "POST"),
                                 (path + "/operators", "PUT"), (path + "/versions", "POST"),
                                 ("/presentations/api/uploads/sign", "POST")):
            self.assertEqual(operator.open(endpoint, method=method, json={}).status_code, 403)
        self.assertEqual(operator.get(show["editUrl"]).status_code, 403)
        self.assertEqual(operator.get(path + "/readiness").status_code, 200)
        state = operator.put(path + "/live", json={"version": 0, "action": "start"})
        self.assertEqual(state.status_code, 200)
        self.assertEqual(operator.put(path + "/live", json={"version": state.json["version"], "action": "revoke"}).status_code, 403)
        self.client.put(path + "/operators", json={"usernames": []})
        self.assertEqual(operator.get(path + "/live").status_code, 403)
        self.assertEqual(self.client.put(path + "/operators", json={"usernames": ["missing-account"]}).status_code, 400)

    def test_collection_media_items_are_atomic_and_keep_interval_holds(self):
        logo = self.asset()
        picture = self.asset()
        video = self.asset("video", duration=12)
        collection = self.client.post("/presentations/api/shows", json={"title": "Programme", "kind": "collection"}).json
        self.assertEqual(collection["programme"], {"sets": [], "placeholderId": None})
        path = f"/presentations/api/shows/{collection['id']}/asset-items"
        request = {"revision": collection["revision"], "title": "Programme",
                   "programme": {"sets": [], "placeholderId": logo["id"]}, "assetId": picture["id"]}
        self.assertEqual(self.guest.post(path, json=request).status_code, 401)
        self.assertEqual(self.login(self.viewer_id).post(path, json=request).status_code, 403)
        self.assertEqual(self.login(self.other_id).post(path, json=request).status_code, 404)
        response = self.client.post(path, json=request)
        self.assertEqual(response.status_code, 201)
        image_item = response.json["item"]
        self.assertEqual(image_item["cues"][0]["advance"], "manual")
        collection = response.json["show"]
        self.assertEqual(self.client.post(path, json=request).status_code, 409)
        request.update(revision=collection["revision"], programme=collection["programme"], assetId=video["id"])
        response = self.client.post(path, json=request)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["item"]["cues"][0]["duration"], 12)
        collection = response.json["show"]
        compiled = self.client.get(f"/presentations/api/shows/{collection['id']}/compiled").json
        self.assertEqual([cue["advance"] for cue in compiled["cues"]], ["manual", "manual", "auto"])
        unknown = self.asset("youtube")
        request.update(revision=collection["revision"], programme=collection["programme"], assetId=unknown["id"])
        self.assertEqual(self.client.post(path, json=request).status_code, 400)
        self.assertEqual(self.client.get(f"/presentations/api/shows/{collection['id']}").json["revision"], collection["revision"])

    def test_cut_marker_reaches_public_player_and_clears_on_navigation(self):
        show = self.save(self.create(), [self.cue("first", duration=5), self.cue("second", start=5, duration=5)]).json
        path = f"/presentations/api/shows/{show['id']}/live"
        state = self.client.put(path, json={"version": 0, "action": "start"}).json
        result = self.client.put(path, json={"version": state["version"], "action": "jump", "cueId": "second", "cut": True})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json["cutCue"], "second")
        self.assertEqual(self.guest.get(show["url"] + "state").json["cutCue"], "second")
        state = result.json
        self.assertEqual(self.client.put(path, json={"version": state["version"], "action": "jump",
                                                    "cueId": "first", "cut": "yes"}).status_code, 400)
        state = self.client.put(path, json={"version": state["version"], "action": "previous"}).json
        self.assertIsNone(state["cutCue"])

    def test_import_saved_click_track_as_editable_concert_item(self):
        logo = self.asset()
        set_show = self.save(self.create(), [self.cue("regular-set", duration=3)]).json
        concert = self.save(self.create(), [], programme={"sets": [set_show["id"]], "placeholderId": logo["id"]}).json
        self.client.post("/live/api/tracks", json={"title": "Snowman", "sections": [
            {"name": "Opening", "bars": 8, "countIn": 0}, {"type": "pause", "name": "Wait"},
            {"name": "Finale", "bars": 4, "countIn": 0}]})
        track = self.client.get("/presentations/api/music-tracks").json["tracks"][0]
        path = f"/presentations/api/shows/{concert['id']}"
        payload = {"revision": concert["revision"], "trackId": track["id"], "signature": track["signature"]}
        self.assertEqual(self.client.post(path + "/track-items", json={**payload, "signature": "stale"}).status_code, 409)
        other_track = self.login(self.other_id).post("/live/api/tracks", json={"title": "Private", "sections": [{"bars": 1}]}).json
        self.assertEqual(self.client.post(path + "/track-items", json={**payload, "trackId": other_track["id"]}).status_code, 400)
        with self.app.app_context():
            self.assertEqual(self.models["StudioPresentation"].query.count(), 2)
        added = self.client.post(path + "/track-items", json=payload)
        self.assertEqual(added.status_code, 201, added.json)
        item = added.json["item"]
        concert = added.json["show"]
        self.assertEqual(concert["revision"], payload["revision"] + 1)
        self.assertEqual(concert["programme"]["sets"], [set_show["id"], item["id"]])
        self.assertEqual(item["music"]["trackId"], track["id"])
        self.assertEqual(item["music"]["events"][0]["mode"], "hold")
        self.assertEqual(item["cues"][0]["assetId"], logo["id"])
        self.assertEqual(self.client.post(path + "/track-items", json=payload).status_code, 409)
        compiled = self.client.get(path + "/compiled").json
        self.assertEqual(len(compiled["music"]["track"]["sections"]), 5)  # visual set, interval, three track sections
        self.assertIn("Snowman", compiled["music"]["track"]["sections"][2]["name"])
        first = self.client.put(path + "/live", json={"version": 0, "action": "start"}).json
        self.assertEqual(len(first["show"]["music"]["track"]["sections"]), 5)
        # A generated item remains an ordinary editable music-linked presentation.
        item["cues"][0]["note"] = "Hold this logo for Snowman"
        self.assertEqual(self.save(item, item["cues"], music=item["music"]).status_code, 200)
        self.assertTrue(self.client.get(path + "/live").json["hasSavedChanges"])
        self.client.put(path + "/operators", json={"usernames": ["viewer"]})
        self.assertEqual(self.login(self.viewer_id).post(path + "/track-items", json=payload).status_code, 403)
        empty = self.create()
        first = self.client.post(f"/presentations/api/shows/{empty['id']}/track-items", json={
            "revision": empty["revision"], "title": "Tracks-only concert", "trackId": track["id"], "signature": track["signature"],
            "programme": {"sets": [], "placeholderId": logo["id"]}})
        self.assertEqual(first.status_code, 201, first.json)
        self.assertEqual(first.json["show"]["title"], "Tracks-only concert")
        self.assertEqual(first.json["show"]["programme"]["sets"], [first.json["item"]["id"]])

    def test_local_video_references_manifest_permissions_and_limits(self):
        response = self.client.post("/presentations/api/assets/local-video", json={"name": "Long film.mp4", "duration": 5400})
        self.assertEqual(response.status_code, 201, response.json)
        asset = response.json
        self.assertTrue(asset["localOnly"])
        self.assertTrue(asset["url"].startswith("local:"))
        self.assertEqual(asset["duration"], 5400)
        for invalid in ({"name": "../film.exe", "duration": 10}, {"name": "film.mp4", "duration": 86401},
                        {"name": "film.mp4", "duration": True}, {"name": "film.mp4", "duration": 0}):
            self.assertEqual(self.client.post("/presentations/api/assets/local-video", json=invalid).status_code, 400)
        self.assertEqual(self.guest.post("/presentations/api/assets/local-video", json={"name": "x.mp4", "duration": 2}).status_code, 401)
        show = self.save(self.create(), [self.cue("Long film", kind="video", duration=3600, assetId=asset["id"],
                                              note="Private note", marker=True)]).json
        manifest = self.guest.get(show["url"] + "media")
        self.assertEqual(manifest.status_code, 200)
        self.assertTrue(manifest.json["cues"][0]["asset"]["localOnly"])
        self.assertNotIn("note", manifest.json["cues"][0])
        self.assertNotIn("marker", manifest.json["cues"][0])
        path = f"/presentations/api/shows/{show['id']}/live"
        started = self.client.put(path, json={"version": 0, "action": "start"}).json
        self.save(show, [self.cue("Edited", kind="video", duration=40, assetId=asset["id"])])
        self.assertEqual(self.guest.get(show["url"] + "media").json["cues"][0]["duration"], 3600)
        report = {"id": "local-screen-1234", "position": 0, "ready": False, "blocked": False, "visible": True,
                  "error": "Choose local file", "localMedia": {"required": 1, "selected": 0}}
        self.assertEqual(self.guest.post(show["url"] + "report", json=report).status_code, 200)
        self.assertEqual(self.client.get(path).json["screens"][0]["requiredLocal"], 1)
        self.assertEqual(self.guest.post(show["url"] + "report", json={**report, "localMedia": {"required": -1}}).status_code, 400)
        self.client.put(path, json={"version": started["version"], "action": "revoke"})
        self.assertEqual(self.guest.get(show["url"] + "media").status_code, 404)

    def test_notes_markers_emergency_controls_calibration_and_screen_reports(self):
        show = self.save(self.create(), [self.cue(duration=100, note="Private conductor instruction", marker=True)]).json
        path = f"/presentations/api/shows/{show['id']}/live"
        version = 0
        def command(action, **extra):
            nonlocal version
            response = self.client.put(path, json={"version": version, "action": action, **extra})
            self.assertEqual(response.status_code, 200, response.json)
            version = response.json["version"]
            return response.json
        command("start")
        command("pause")
        command("seek", position=12)
        command("black")
        command("mute")
        output = {"aspect": "4:3", "scale": 80, "x": 5, "y": -3, "pattern": "grid", "safeArea": True}
        calibrated = command("configure", output=output)
        self.assertEqual(calibrated["output"], output)
        returned = command("return")
        self.assertEqual(returned["position"], 12)
        self.assertFalse(returned["playing"])
        self.assertFalse(returned["black"])
        self.assertFalse(returned["muted"])
        self.assertEqual(returned["output"]["pattern"], "off")
        with self.app.app_context():
            stored = self.db.session.get(self.models["StudioPresentation"], show["id"])
            self.assertEqual(stored.settings["output"]["pattern"], "off")
        watch = self.guest.get(show["url"] + "state").json
        self.assertNotIn("note", watch["show"]["cues"][0])
        self.assertNotIn("marker", watch["show"]["cues"][0])
        self.assertIn("Private conductor instruction", self.client.get(path).json["show"]["cues"][0]["note"])
        report = {"id": "screen-12345678", "position": 12, "ready": True, "blocked": False, "visible": True, "error": ""}
        self.assertEqual(self.guest.post(show["url"] + "report", json=report).status_code, 200)
        live = self.client.get(path).json
        self.assertEqual(live["version"], version)
        self.assertEqual(live["screens"][0]["id"], report["id"])
        self.assertEqual(self.guest.post(show["url"] + "report", json={**report, "ready": "yes"}).status_code, 400)
        self.assertEqual(self.client.put(path, json={"version": version, "action": "configure", "output": {**output, "scale": 500}}).status_code, 400)
        command("revoke")
        self.assertEqual(self.guest.post(show["url"] + "report", json=report).status_code, 404)

    def test_versions_restore_duplicate_and_known_good_concert_snapshot(self):
        image = self.asset()
        child = self.save(self.create(), [self.cue("original", duration=20)]).json
        concert = self.create()
        concert = self.save(concert, [], programme={"sets": [child["id"]], "placeholderId": image["id"]}).json
        path = f"/presentations/api/shows/{concert['id']}"
        first = self.client.put(path + "/live", json={"version": 0, "action": "start"}).json
        self.assertEqual(first["show"]["cues"][0]["name"], "original")
        self.save(child, [self.cue("edited", duration=30)])
        ready = self.client.get(path + "/readiness").json
        self.assertIn("earlier saved version", ready["readinessWarnings"][0])
        versions = self.client.get(path + "/versions").json["versions"]
        self.assertTrue(versions[0]["hasSnapshot"])
        known = self.client.put(path + "/live", json={"version": first["version"], "action": "start", "snapshotRevision": concert["revision"]})
        self.assertEqual(known.status_code, 200)
        self.assertEqual(known.json["show"]["cues"][0]["name"], "original")
        copied = self.client.post(path + "/duplicate", json={})
        self.assertEqual(copied.status_code, 201)
        self.assertNotEqual(copied.json["url"], concert["url"])
        self.assertEqual(copied.json["programme"]["sets"], concert["programme"]["sets"])
        newer = self.save(concert, [], title="Renamed", programme=concert["programme"]).json
        restored = self.client.post(path + "/versions", json={"revision": newer["revision"], "restore": concert["revision"]})
        self.assertEqual(restored.status_code, 200)
        self.assertEqual(restored.json["title"], "Concert")
        self.assertEqual(restored.json["revision"], newer["revision"] + 1)
        self.assertEqual(self.client.post(path + "/versions", json={"revision": newer["revision"], "restore": concert["revision"]}).status_code, 409)
