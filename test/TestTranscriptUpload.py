import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import requests
import labbcat


def response(model, status=200):
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps({"code": 0, "model": model}).encode()
    return result


class TestTranscriptUpload(unittest.TestCase):
    """Check the multipart requests without connecting to a LaBB-CAT server."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.transcript, self.audio, self.video = [
            Path(directory.name, name) for name in ("test.txt", "test.wav", "test.mp4")]
        for path in (self.transcript, self.audio, self.video):
            path.write_bytes(path.suffix.encode())
        with patch.object(requests.Session, "send", return_value=response("test")):
            self.store = labbcat.LabbcatEdit("https://example.org/")
        self.addCleanup(self.store.session.close)

    @patch.object(requests.Session, "send")
    def test_newTranscript(self, send):
        send.side_effect = [
            response({"id": "upload", "parameters": []}),
            response({"transcripts": {"test.txt": 1}})]
        result = self.store.newTranscript(
            self.transcript, [self.audio, self.video], "_main", None, "corpus", None)
        self.assertEqual({"test.txt": 1}, result)
        upload, parameters = [call.args[0] for call in send.call_args_list]
        self.assertIn(b'name="transcript"; filename="test.txt"', upload.body)
        self.assertIn(b'name="media_main"; filename="test.wav"', upload.body)
        self.assertIn(b'name="media_main"; filename="test.mp4"', upload.body)
        self.assertIn(b'Content-Type: audio/wav', upload.body)
        self.assertIn(b'Content-Type: video/mp4', upload.body)
        self.assertEqual("PUT", parameters.method)
        self.assertIn("labbcat_corpus=corpus", parameters.url)

    @patch.object(requests.Session, "send")
    def test_legacy_upload(self, send):
        send.side_effect = [response(None, 404), response({"result": {"test.txt": 1}})]
        result = self.store.newTranscript(
            self.transcript, [self.audio, self.video], None, None, None, None)
        self.assertEqual({"test.txt": 1}, result)
        body = send.call_args.args[0].body
        self.assertIn(b'name="uploadfile1_0"; filename="test.txt"', body)
        self.assertIn(b'name="uploadmedia1"; filename="test.wav"', body)
        self.assertIn(b'name="uploadmedia1"; filename="test.mp4"', body)

    @patch.object(requests.Session, "send", return_value=response({}))
    def test_single_or_no_media(self, send):
        for media, count in [(str(self.audio), 1), (self.audio, 1), (None, 0), ([], 0),
                             ((self.audio, self.video), 2)]:
            with self.subTest(media=media):
                self.store.transcriptUpload(self.transcript, media, False)
                self.assertEqual(count, send.call_args.args[0].body.count(b'name="media"'))

    @patch.object(requests.Session, "send")
    def test_no_reupload_on_server_or_parameter_errors(self, send):
        for replies in ([response(None, 500)],
                        [response({"id": "upload", "parameters": []}), response(None, 404)]):
            with self.subTest(replies=replies):
                send.reset_mock()
                send.side_effect = replies
                with self.assertRaises(labbcat.ResponseException):
                    self.store.newTranscript(
                        self.transcript, [self.audio, self.video], None, None, None, None)
                self.assertEqual(len(replies), send.call_count)

    def test_files_closed_on_failure(self):
        with patch.object(self.store, "_postMultipartRequest", side_effect=OSError) as post:
            with self.assertRaises(OSError):
                self.store.transcriptUpload(self.transcript, [self.audio, self.video], False)
            for name, part in post.call_args.args[2]:
                self.assertTrue(part[1].closed, name)
