"""Site connector: the network search's parsers, the one-attempt recorder login, the pairing code in the file name and
the status page's guard. Synthetic devices only: the search itself was checked on a real network (two Hikvision
recorders, EZVIZ, Dahua and CP Plus cameras), and no test here proves behaviour on a real recorder."""

import hashlib
import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["DCC_HOME"] = tempfile.mkdtemp()

import dcconnector  # noqa: E402
import dcdiscovery  # noqa: E402
import dcrelay  # noqa: E402

ONVIF_REPLY = b"""<?xml version="1.0"?><e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope"
 xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"><e:Body><d:ProbeMatches><d:ProbeMatch>
 <d:Scopes>onvif://www.onvif.org/type/video_encoder onvif://www.onvif.org/name/Dahua onvif://www.onvif.org/hardware/DH-IPC-HDW1230T1-A-S5</d:Scopes>
 <d:XAddrs>http://192.168.1.221/onvif/device_service</d:XAddrs></d:ProbeMatch></d:ProbeMatches></e:Body></e:Envelope>"""
SADP_REPLY = b"""<?xml version="1.0" encoding="UTF-8"?><ProbeMatch><Uuid>A</Uuid><Types>inquiry</Types>
<DeviceDescription>DS-7616NI-Q1</DeviceDescription><HttpPort>81</HttpPort><IPv4Address>8.8.8.8</IPv4Address><Activated>true</Activated></ProbeMatch>"""

USER, SECRET = "viewer", "site-pass"
PAGES = {
    "/ISAPI/System/deviceInfo": "<DeviceInfo><deviceName>Head Office</deviceName><model>DS-7616NI-Q1</model></DeviceInfo>",
    "/ISAPI/ContentMgmt/InputProxy/channels": "<InputProxyChannelList><InputProxyChannel><id>1</id><name>Gate</name></InputProxyChannel>"
    "<InputProxyChannel><id>2</id><name>Store</name></InputProxyChannel></InputProxyChannelList>",
    "/ISAPI/ContentMgmt/InputProxy/channels/status": "<InputProxyChannelStatusList><InputProxyChannelStatus><id>1</id><online>true</online>"
    "</InputProxyChannelStatus><InputProxyChannelStatus><id>2</id><online>false</online></InputProxyChannelStatus></InputProxyChannelStatusList>",
}


class FakeRecorder(BaseHTTPRequestHandler):
    """A Digest-protected Hikvision-like recorder that counts failed logins."""

    failed: list = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        header = self.headers.get("Authorization", "")
        ok = False
        if header.startswith("Digest "):
            f = dcdiscovery.Digest._parse(header) or {}
            md5 = lambda t: hashlib.md5(t.encode()).hexdigest()  # noqa: E731, S324
            ha1, ha2 = md5(f"{USER}:hik:{SECRET}"), md5(f"GET:{self.path}")
            ok = f.get("username") == USER and f.get("response") == md5(f"{ha1}:{f.get('nonce')}:{f.get('nc')}:{f.get('cnonce')}:auth:{ha2}")
            if not ok:
                type(self).failed.append(self.path)
        if not ok:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Digest realm="hik", qop="auth", nonce="n1", algorithm=MD5')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = PAGES.get(self.path.split("?")[0], "").encode()
        self.send_response(200 if body else 404)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Parsers(unittest.TestCase):
    def test_onvif_and_sadp_replies(self):
        d = dcdiscovery.parse_onvif(ONVIF_REPLY)
        self.assertEqual((d["vendor"], d["model"], d["recorder"], d["onvif_path"]), ("dahua", "DH-IPC-HDW1230T1-A-S5", False, "/onvif/device_service"))
        s = dcdiscovery.parse_sadp(SADP_REPLY)
        self.assertEqual((s["vendor"], s["model"], s["http_port"], s["recorder"]), ("hikvision", "DS-7616NI-Q1", 81, True))
        self.assertIsNone(dcdiscovery.parse_sadp(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><ProbeMatch/>'))

    def test_only_private_addresses_on_this_network(self):
        devices: dict = {}
        dcdiscovery._merge(devices, "8.8.8.8", {"vendor": "generic"})
        dcdiscovery._merge(devices, "192.168.1.64", dcdiscovery.parse_sadp(SADP_REPLY))  # the reply's own address is ignored
        self.assertEqual(list(devices), ["192.168.1.64"])
        self.assertTrue(dcdiscovery.on_own_network("192.168.1.9", ["192.168.1.15"]))
        self.assertFalse(dcdiscovery.on_own_network("192.168.2.9", ["192.168.1.15"]))
        self.assertFalse(dcdiscovery.on_own_network("8.8.8.8", ["192.168.1.15"]))

    def test_stream_addresses(self):
        self.assertEqual(dcdiscovery.stream_address("hikvision", "192.168.1.64", 554, 3), "rtsp://192.168.1.64:554/Streaming/Channels/302")
        self.assertEqual(dcdiscovery.stream_address("dahua", "192.168.1.9", 554, 2), "rtsp://192.168.1.9:554/cam/realmonitor?channel=2&subtype=1")


class CameraAddresses(unittest.TestCase):
    def test_snapshots_main_stream_and_plain_errors(self):
        self.assertEqual(dcconnector.snapshot_path("rtsp://a:b@192.168.1.64:554/Streaming/Channels/202"), "/ISAPI/Streaming/channels/202/picture")
        self.assertEqual(dcconnector.snapshot_path("rtsp://192.168.1.9/cam/realmonitor?channel=3&subtype=1"), "/cgi-bin/snapshot.cgi?channel=3")
        self.assertIsNone(dcconnector.snapshot_path("rtsp://192.168.1.9/live/ch0"))
        self.assertEqual(dcconnector.main_stream("rtsp://192.168.1.64:554/Streaming/Channels/402"), "rtsp://192.168.1.64:554/Streaming/Channels/401")
        self.assertEqual(dcconnector.main_stream("rtsp://192.168.1.9/cam/realmonitor?channel=3&subtype=1"), "rtsp://192.168.1.9/cam/realmonitor?channel=3&subtype=0")
        url = "rtsp://admin:pw@192.168.1.64:554/Streaming/Channels/402"
        msg = dcconnector.plain(RuntimeError(f"Server returned 404 Not Found: '{url}'"), url)
        self.assertIn("no video at this address", msg)
        self.assertNotIn("pw", dcconnector._short(RuntimeError(f"x {url[:30]}"), url))  # even a cut-off address is hidden

    def test_relay_only_reaches_this_network(self):
        with self.assertRaises(dcrelay.DestinationDenied):
            dcrelay.resolve_destination("rtsp://a:b@8.8.8.8:554/x")
        with self.assertRaises(dcrelay.DestinationDenied):
            dcrelay.resolve_destination("rtsp://camera.example.com/x")


class RecorderLogin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeRecorder)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.port = cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        FakeRecorder.failed.clear()

    def device(self):
        return {"host": "127.0.0.1", "http_port": self.port, "vendor": "hikvision"}

    def test_reads_cameras_with_the_right_login(self):
        r = dcdiscovery.read_cameras(self.device(), USER, SECRET)
        self.assertEqual([(c["number"], c["name"], c["online"]) for c in r["cameras"]], [(1, "Gate", True), (2, "Store", False)])
        self.assertEqual(r["cameras"][0]["stream"], "rtsp://127.0.0.1:554/Streaming/Channels/102")
        self.assertEqual(FakeRecorder.failed, [])

    def test_a_wrong_password_is_tried_exactly_once(self):
        with self.assertRaises(dcdiscovery.Rejected):
            dcdiscovery.read_cameras(self.device(), USER, "wrong")
        self.assertEqual(len(FakeRecorder.failed), 1)  # never retried, so the recorder doesn't lock


class AddFromThisPage(RecorderLogin):
    def test_read_then_add_sends_the_login_only_with_the_cameras(self):
        link = dcconnector.Link(["https://example.invalid"], headless=True)
        link.api, link.token = "https://example.invalid", "dcc_t"
        link.found = {"devices": [self.device()]}
        with unittest.mock.patch.object(dcdiscovery, "on_own_network", return_value=True):
            with self.assertRaises(ValueError) as wrong:
                link.local_read("127.0.0.1", USER, "nope")
            self.assertIn("won't lock", str(wrong.exception))
            cams = link.local_read("127.0.0.1", USER, SECRET)
        self.assertEqual([(c["number"], c["online"], c["added"]) for c in cams], [(1, True, False), (2, False, False)])
        sent = {}
        with unittest.mock.patch.object(dcconnector, "call", side_effect=lambda api, tok, m, path, body=None: sent.update(path=path, body=body) or {"added": 1}):
            self.assertEqual(link.local_add("127.0.0.1", [{"number": 1, "name": "Front gate"}]), 1)
        self.assertEqual(sent["path"], "/connector/cameras")
        self.assertEqual(sent["body"]["cameras"], [{"number": 1, "name": "Front gate", "stream": "rtsp://127.0.0.1:554/Streaming/Channels/102"}])
        self.assertEqual((sent["body"]["username"], sent["body"]["password"]), (USER, SECRET))
        with self.assertRaises(ValueError):  # the login isn't kept after adding
            link.local_add("127.0.0.1", [{"number": 2, "name": "x"}])


class Pairing(unittest.TestCase):
    def test_code_in_the_download_name(self):
        self.assertEqual(dcconnector.code_from_name(r"C:\Users\a\Downloads\DineCaptain-Connector-ABCD-EFGH.exe"), "ABCDEFGH")
        self.assertEqual(dcconnector.code_from_name("DineCaptain-Connector-ABCD-EFGH (1).exe"), "ABCDEFGH")  # browsers add (1)
        self.assertEqual(dcconnector.code_from_name("/Applications/DineCaptain Connector WXYZ-2345.app"), "WXYZ2345")
        self.assertEqual(dcconnector.code_from_name("DineCaptainConnector.exe"), "")
        self.assertEqual(dcconnector.clean_code("abcd efgh"), "ABCDEFGH")
        # A Mac app reads it from its bundle's folder, not from the program inside it.
        exe = "/private/var/folders/x/AppTranslocation/1/d/DineCaptain Connector QRST-2345.app/Contents/MacOS/DineCaptainConnector"
        with unittest.mock.patch.object(dcconnector.sys, "executable", exe), unittest.mock.patch.object(dcconnector, "SYSTEM", "Darwin"):
            self.assertEqual(dcconnector.code_from_name(dcconnector.bundle_path()), "QRST2345")

    def test_state_is_private(self):
        dcconnector.save_state(token="dcc_x")
        self.assertEqual(dcconnector.load_state()["token"], "dcc_x")
        if os.name != "nt":
            self.assertEqual(os.stat(dcconnector.state_path()).st_mode & 0o777, 0o600)

    def test_read_only_for_devices_it_found(self):
        link = dcconnector.Link(["https://example.invalid"], headless=True)
        link.found = {"devices": [{"host": "192.168.1.64", "vendor": "hikvision"}]}
        link.read({"id": "j1", "host": "10.9.9.9", "login": {"username": "a", "password": "b"}})
        self.assertFalse(link.results[0]["ok"])
        self.assertIn("hasn't found", link.results[0]["error"])


class StatusPage(unittest.TestCase):
    def test_only_this_computers_browser(self):
        sock = dcconnector.claim_port()
        if sock is None:
            self.skipTest("port in use")
        link = dcconnector.Link(["https://example.invalid"], headless=True)
        server = dcconnector.serve(link, sock)
        try:
            def ask(method, path, headers):
                c = http.client.HTTPConnection("127.0.0.1", dcconnector.PORT, timeout=5)
                c.request(method, path, body=json.dumps({"code": "x"}) if method == "POST" else None, headers=headers)
                r = c.getresponse()
                return r.status, r.read()

            host = {"Host": f"127.0.0.1:{dcconnector.PORT}"}
            self.assertEqual(ask("GET", "/status", host)[0], 200)
            self.assertEqual(ask("GET", "/status", {"Host": "evil.example:47123"})[0], 403)  # DNS rebinding
            self.assertEqual(ask("POST", "/pair", host)[0], 403)  # no custom header: a web page elsewhere can't post
            self.assertEqual(ask("POST", "/pair", host | {"x-dc": "1", "Origin": "https://evil.example"})[0], 403)
            status, body = ask("POST", "/pair", host | {"x-dc": "1", "content-type": "application/json"})
            self.assertEqual(status, 200)
            self.assertFalse(json.loads(body)["ok"])  # "x" isn't a code
        finally:
            server.shutdown()
            sock.close()


if __name__ == "__main__":
    unittest.main()
