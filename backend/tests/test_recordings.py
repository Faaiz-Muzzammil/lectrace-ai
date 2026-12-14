"""Lecture recordings: video or audio, on their own or with the teacher's transcript."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lectrace.api import create_app
from lectrace.ingest.media import SCREEN_MARK, SPEECH_MARK, MediaReading, MediaSegment, _to_moments, seconds_of
from lectrace.knowledge.embeddings import HashEmbedder
from lectrace.llm.base import LLMRequest
from lectrace.llm.gemini import GeminiBackend

from .conftest import make_settings
from .fakes import SimModel

VIDEO = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 64
VTT = (
    "WEBVTT\n\n"
    "00:00:00.000 --> 00:00:20.000\nToday: heaps, and how heap sort uses them.\n\n"
    "00:05:00.000 --> 00:05:20.000\nThe root of a max-heap is the largest key.\n\n"
    "00:10:00.000 --> 00:10:20.000\nSift-down restores the heap after removing the root.\n"
)


@pytest.fixture
def sim() -> SimModel:
    return SimModel()


@pytest.fixture
def client(tmp_path, sim):
    app = create_app(make_settings(tmp_path), backend=sim, embedder=HashEmbedder(), inline_jobs=True)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def client_nollm(tmp_path):
    app = create_app(make_settings(tmp_path), backend=None, embedder=HashEmbedder(), inline_jobs=True)
    with TestClient(app) as c:
        yield c


def _course(client) -> int:
    r = client.post("/api/courses", json={"code": "CS-210", "title": "Data Structures"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _upload(client, cid, name, data, transcript: tuple[str, str] | None = None, number=4, week=4):
    files = {"file": (name, data)}
    if transcript:
        files["transcript"] = (transcript[0], transcript[1].encode("utf-8"))
    return client.post(f"/api/courses/{cid}/lectures", data={"number": number, "week": week}, files=files)


def _passages(client, lecture_id):
    return client.get(f"/api/lectures/{lecture_id}/passages").json()["passages"]


# --------------------------------------------------------------------------- pieces


def test_times_are_read_in_every_common_form():
    assert seconds_of("12:30") == 750
    assert seconds_of("1:02:03") == 3723
    assert seconds_of("0:05.5") == 5
    assert seconds_of("95s") == 95
    assert seconds_of("soon") is None


def test_clip_times_are_moved_to_the_whole_recording():
    reading = MediaReading(segments=[MediaSegment(start="0:30", end="1:00", speech="Heaps.")])
    [m] = _to_moments(reading, 600, 1200, clipped=True)
    assert (m.start, m.end) == (630, 660)
    # A model that counted from the start of the whole recording is recognised, not shifted twice.
    reading = MediaReading(segments=[MediaSegment(start="10:30", end="11:00", speech="Heaps."),
                                     MediaSegment(start="15:00", end="15:30", speech="Sift-down.")])  # fmt: skip
    assert [(m.start, m.end) for m in _to_moments(reading, 600, 1200, clipped=True)] == [(630, 660), (900, 930)]


def test_a_recording_goes_to_gemini_clipped_and_at_low_resolution():
    req = LLMRequest(model="m", system="sys", turns=[{"role": "user", "text": "Read this.", "media": [
        {"kind": "video", "mime_type": "video/mp4", "uri": "https://files/abc", "digest": "d", "tokens": 1,
         "start_s": 600, "end_s": 1200}]}], json_schema={"type": "object", "properties": {}})  # fmt: skip
    contents, config = GeminiBackend.build_media_call(req)
    video, text = contents[0].parts
    assert video.file_data.file_uri == "https://files/abc" and video.file_data.mime_type == "video/mp4"
    assert (video.video_metadata.start_offset, video.video_metadata.end_offset) == ("600s", "1200s")
    assert text.text == "Read this."
    assert config.media_resolution.value == "MEDIA_RESOLUTION_LOW"
    assert config.response_mime_type == "application/json" and config.system_instruction == "sys"


def test_a_new_upload_of_the_same_recording_reuses_cached_readings():
    def req(uri):
        return LLMRequest(model="m", system="s", turns=[{"role": "user", "text": "t", "media": [
            {"kind": "audio", "mime_type": "audio/mp3", "uri": uri, "digest": "same", "tokens": 1}]}])  # fmt: skip
    assert req("https://files/1").fingerprint() == req("https://files/2").fingerprint()


# --------------------------------------------------------------------------- a recording on its own


def test_a_video_is_transcribed_into_timed_passages(client, sim):
    cid = _course(client)
    r = _upload(client, cid, "Lecture 4 heaps.mp4", VIDEO)
    assert r.status_code == 201, r.text
    lec = r.json()
    assert lec["status"] == "ready", lec["error"]
    assert lec["kind"] == "recording"
    assert lec["media"] == {"url": f"/api/lectures/{lec['id']}/media", "kind": "video", "duration_s": 1500}
    assert any("transcribed by AI" in n for n in lec["notes"])

    passages = _passages(client, lec["id"])
    assert passages[0]["locator"].startswith("00:00") and passages[0]["start_s"] == 0
    assert passages[0]["text"].startswith(SPEECH_MARK)
    assert any(SCREEN_MARK in p["text"] and "Heap sort step" in p["text"] for p in passages)
    # Windows are clipped, and the clip times land at their place in the whole lecture.
    starts = [p["start_s"] for p in passages]
    assert starts == sorted(starts) and max(starts) >= 1200
    assert any("At 1230 seconds" in p["text"] for p in passages)
    windows = [m["media"][0] for agent, m in ((a, r.turns[0]) for a, r in sim.calls) if agent == "media"]
    assert [(w["start_s"], w["end_s"]) for w in windows] == [(0, 600), (600, 1200), (1200, 1500)]
    # The upload is removed from Google once it has been read.
    assert sim.deleted == ["files/1"]

    # A citation of a recording carries where to play it.
    ref = passages[1]["ref"]
    p = client.get(f"/api/courses/{cid}/passages/{ref}").json()
    assert p["media"]["url"] == lec["media"]["url"] and p["start_s"] == passages[1]["start_s"]


def test_audio_is_read_until_it_ends(client, sim):
    cid = _course(client)
    lec = _upload(client, cid, "lecture-4.mp3", b"ID3" + bytes(4000)).json()
    assert lec["status"] == "ready", lec["error"]
    assert lec["media"] == {"url": f"/api/lectures/{lec['id']}/media", "kind": "audio", "duration_s": 2400}
    passages = _passages(client, lec["id"])
    assert all(SCREEN_MARK not in p["text"] for p in passages)
    assert max(p["end_s"] for p in passages) == 2400
    assert sum(1 for a, _ in sim.calls if a == "media") == 2  # 0-30:00, then 30:00 to the end


def test_a_recording_that_cannot_be_read_fails_with_a_way_forward(tmp_path):
    sim = SimModel(mistakes={"media_fails"})
    app = create_app(make_settings(tmp_path), backend=sim, embedder=HashEmbedder(), inline_jobs=True)
    with TestClient(app) as client:
        lec = _upload(client, _course(client), "lecture.mp4", VIDEO).json()
    assert lec["status"] == "error"
    assert "could not be transcribed" in lec["error"] and "attach the lecture's transcript" in lec["error"]
    assert sim.deleted == ["files/1"]


def test_a_recording_without_a_key_or_transcript_asks_for_one(client_nollm):
    lec = _upload(client_nollm, _course(client_nollm), "lecture.mp4", VIDEO).json()
    assert lec["status"] == "error"
    assert "no Gemini API key" in lec["error"] and "transcript" in lec["error"]


# --------------------------------------------------------------------------- a recording with its transcript


def test_the_teachers_transcript_is_the_text_and_the_video_adds_the_screen(client, sim):
    cid = _course(client)
    lec = _upload(client, cid, "lecture-4.mp4", VIDEO, transcript=("lecture-4.vtt", VTT)).json()
    assert lec["status"] == "ready", lec["error"]
    assert lec["kind"] == "recording" and lec["transcript_filename"] == "lecture-4.vtt"
    passages = _passages(client, lec["id"])
    assert passages[0]["text"].startswith("Today: heaps, and how heap sort uses them.")
    assert all(SPEECH_MARK not in p["text"] for p in passages)  # the words are the teacher's, not the model's
    by_start = {p["start_s"]: p["text"] for p in passages}
    assert f"{SCREEN_MARK} Slide: Heap sort step 2" in by_start[300]
    # Only the screen was asked for.
    assert all("You read what is shown" in r.system for a, r in sim.calls if a == "media")


def test_a_transcript_alone_is_enough_without_a_key(client_nollm):
    lec = _upload(client_nollm, _course(client_nollm), "lecture-4.mp4", VIDEO, transcript=("lecture-4.vtt", VTT)).json()
    assert lec["status"] == "ready", lec["error"]
    assert lec["unit_count"] == 3
    assert any("on screen" in w and "no Gemini API key" in w for w in lec["warnings"])


def test_a_plain_text_transcript_keeps_screen_notes_as_their_own_passages(client):
    text = "Today we cover heaps. " * 20
    lec = _upload(client, _course(client), "lecture-4.mp4", VIDEO, transcript=("lecture-4.txt", text)).json()
    assert lec["status"] == "ready", lec["error"]
    passages = _passages(client, lec["id"])
    assert passages[0]["locator"] == "Part 1" and passages[0]["start_s"] is None
    assert any(p["text"].startswith(SCREEN_MARK) and p["start_s"] == 300 for p in passages)


def test_a_transcript_can_only_be_attached_to_a_recording(client):
    r = _upload(client, _course(client), "notes.txt", b"Heaps.", transcript=("lecture-4.vtt", VTT))
    assert r.status_code == 422 and "only to a video or audio recording" in r.text


def test_deleting_a_recording_removes_its_transcript_too(client, tmp_path):
    lec = _upload(client, _course(client), "lecture-4.mp4", VIDEO, transcript=("lecture-4.vtt", VTT)).json()
    uploads = tmp_path / "data" / "uploads"
    assert len(list(uploads.iterdir())) == 2
    assert client.delete(f"/api/lectures/{lec['id']}").status_code == 204
    assert list(uploads.iterdir()) == []


# --------------------------------------------------------------------------- playing it back


def test_the_recording_streams_with_byte_ranges(client):
    lec = _upload(client, _course(client), "lecture-4.mp4", VIDEO, transcript=("lecture-4.vtt", VTT)).json()
    whole = client.get(lec["media"]["url"])
    assert whole.status_code == 200 and whole.headers["content-type"] == "video/mp4"
    assert whole.content == VIDEO
    part = client.get(lec["media"]["url"], headers={"Range": "bytes=100-199"})
    assert part.status_code == 206 and part.content == VIDEO[100:200]


def test_a_document_has_no_recording_to_play(client):
    lec = _upload(client, _course(client), "notes.txt", b"Heaps are complete binary trees.").json()
    assert lec["media"] is None
    assert client.get(f"/api/lectures/{lec['id']}/media").status_code == 404


def test_health_lists_recording_and_transcript_types(client):
    limits = client.get("/api/health").json()["limits"]
    assert ".mp4" in limits["recording_types"] and ".mp3" in limits["recording_types"]
    assert ".mp4" in limits["lecture_types"]
    assert limits["transcript_types"] == [".md", ".srt", ".txt", ".vtt"]
    assert limits["max_media_upload_mb"] >= limits["max_upload_mb"]


def test_a_document_renamed_to_a_video_is_refused(client):
    lec = _upload(client, _course(client), "lecture.mp4", b"<html><body>not a video</body></html>").json()
    assert lec["status"] == "error" and "not a .mp4 recording" in lec["error"]
