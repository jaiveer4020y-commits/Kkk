from http.server import BaseHTTPRequestHandler
import json
import requests
import re
from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad
from urllib.parse import quote, urlparse, parse_qs, urljoin

class MasterExtractor:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36"
        })
        self.key = bytes.fromhex("6b69656d7469656e6d75613931316361")
        self.iv = bytes.fromhex("313233343536373839306f6975797472")
        self.origin_domain = "https://watchout.rpmvid.com"

    def decrypt_source(self, encrypted_hex):
        try:
            cipher = AES.new(self.key, AES.MODE_CBC, self.iv)
            decrypted = unpad(cipher.decrypt(bytes.fromhex(encrypted_hex)), AES.block_size)
            return json.loads(decrypted).get('source')
        except Exception as e:
            print(f"Decryption Error: {e}")
            return None

    def get_stream_by_title(self, title):
        try:
            # 1. Resolve Title to ID
            worker_url = f"https://hlsworker.watchoutofficial2006.workers.dev/?title={quote(title)}"
            res = self.session.get(worker_url, timeout=10).json()
            if not res.get('result', {}).get('files'):
                return None
            video_id = res['result']['files'][0]['file_code']

            # 2. Get Encrypted API Response
            api_url = f"{self.origin_domain}/api/v1/video?id={video_id}"
            enc_res = self.session.get(api_url, headers={"Referer": self.origin_domain})
            
            # 3. Decrypt to get the M3U8 Master Link
            return self.decrypt_source(enc_res.text)
        except:
            return None

master = MasterExtractor()

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url_path = urlparse(self.path)
        params = parse_qs(url_path.query)
        
        title = params.get('title', [None])[0]
        proxy_url = params.get('url', [None])[0]

        try:
            # SCENARIO A: User provides a title
            if title:
                target_url = master.get_stream_by_title(title)
                if not target_url:
                    return self.send_error_msg("Video not found or extraction failed.")
            
            # SCENARIO B: Request is a proxied segment or sub-playlist
            elif proxy_url:
                target_url = proxy_url
            
            else:
                return self.send_error_msg("Please provide a ?title= or ?url=")

            # FETCH DATA FROM SOURCE
            resp = master.session.get(target_url, headers={"Referer": master.origin_domain}, stream=True)
            content_type = resp.headers.get('Content-Type', '')

            # IF PLAYLIST: Rewrite all links to route back through this proxy
            if "mpegurl" in content_type.lower() or target_url.endswith(".m3u8"):
                text = resp.text
                base_url = target_url.rsplit('/', 1)[0] + '/'
                host = self.headers.get('Host')
                proxy_base = f"https://{host}/api/index?url="

                # Regex to find: 1. Lines not starting with #, 2. URI="link" in headers
                def rewrite_url(match):
                    original = match.group(1)
                    if original.startswith("http"):
                        full_url = original
                    else:
                        full_url = urljoin(base_url, original)
                    return f"{proxy_base}{quote(full_url)}"

                # Rewrite TS/M3U8 links
                text = re.sub(r'^(?!#)(.+)$', rewrite_url, text, flags=re.MULTILINE)
                # Rewrite Encryption Keys and Maps
                text = re.sub(r'URI="([^"]+)"', lambda m: f'URI="{proxy_base}{quote(urljoin(base_url, m.group(1)))}"', text)

                self.send_response(200)
                self.send_header('Content-Type', 'application/vnd.apple.mpegurl')
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()
                self.wfile.write(text.encode())

            # IF SEGMENT (TS/M4S/MP4): Stream binary data
            else:
                self.send_response(200)
                self.send_header('Content-Type', content_type)
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()
                self.wfile.write(resp.content)

        except Exception as e:
            self.send_error_msg(str(e))

    def send_error_msg(self, msg):
        self.send_response(500)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps({"error": msg}).encode())
