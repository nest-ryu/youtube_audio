#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
YouTube 오디오 다운로드 - Streamlit 버전

1) 🎧 BBC 공식 MP3 : BBC Learning English 공식 팟캐스트 RSS 피드에서 최신 에피소드를
   골라 유튜브를 거치지 않고 바로 MP3로 내려받습니다.
2) 🎵 유튜브·타 사이트 : 유튜브 채널 영상 목록, 그리고 yt-dlp가 지원하는 다른 사이트
   (사운드클라우드·비메오·팟캐스트 등)나 직접 MP3 링크를 MP3로 내려받습니다.
"""

import os
import re
import shutil
import sys
import tempfile
import html
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse

import requests
import streamlit as st

try:
    from yt_dlp import YoutubeDL
    from yt_dlp.version import __version__ as YTDLP_VERSION
except ImportError:
    YTDLP_VERSION = None
    st.error("yt-dlp가 설치되어 있지 않습니다. 'pip install yt-dlp'를 실행해주세요.")
    st.stop()

try:
    from yt_dlp.networking.impersonate import ImpersonateTarget
    IMPERSONATE_CHROME = ImpersonateTarget(client='chrome')
except Exception:  # 구버전 yt-dlp 호환
    IMPERSONATE_CHROME = None

# YouTube가 서버 IP를 차단했을 때 보여줄 안내 문구
IP_BLOCK_HINT = (
    "YouTube가 이 앱이 실행 중인 서버(Streamlit Cloud)의 IP를 차단해 "
    "영상 데이터를 내려주지 않고 있습니다(HTTP 403 / 봇 확인). "
    "yt-dlp를 최신판으로 맞추고 JS 런타임·클라이언트를 바꿔 모두 시도했지만 "
    "서버 IP 자체가 막혀 있어 앱 코드만으로는 해결되지 않습니다.\n\n"
    "**해결 방법(관리자 설정 필요)**\n"
    "1. 주거용 프록시 사용: Streamlit 앱 설정 → Secrets 에 `YOUTUBE_PROXY = \"http://아이디:비밀번호@호스트:포트\"` 추가\n"
    "2. YouTube 쿠키 사용: Secrets 에 `YOUTUBE_COOKIES = \"\"\"(Netscape 형식 cookies.txt 내용)\"\"\"` 추가\n"
    "3. 내 PC에서 직접 실행(`streamlit run youtube_audio_downloader.py`)하면 보통 정상 동작합니다.\n"
    "4. BBC Learning English 음성은 위쪽 **🎧 BBC 공식 MP3** 탭에서 유튜브와 무관하게 받을 수 있습니다."
)

IP_BLOCK_MARKERS = (
    '403: Forbidden',
    "not a bot",
    'The downloaded file is empty',
    'The page needs to be reloaded',
)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

KST = timezone(timedelta(hours=9))

# 🎵 유튜브·타 사이트 탭에서 한 번에 가져오는 영상 개수(검색 결과 수).
# 채널 영상 목록을 전부(수천 개) 받아오면 오래 걸리므로 3개만 가져온다.
SEARCH_RESULT_LIMIT = 3

# ---------------------------------------------------------------- 공통 유틸


def _secret(name: str) -> str:
    """Streamlit Secrets 값을 안전하게 읽기(없으면 빈 문자열)."""
    try:
        value = st.secrets[name]
    except Exception:
        return ""
    return str(value).strip() if value is not None else ""


def _strip_html(text: str) -> str:
    """RSS 설명문의 HTML 태그를 걷어내고 한 줄로 정리."""
    if not text:
        return ""
    cleaned = re.sub(r'<[^>]+>', ' ', text)
    return re.sub(r'\s+', ' ', html.unescape(cleaned)).strip()


def _parse_duration_value(raw) -> int:
    """'00:06:13' 또는 '373' 같은 길이 표기를 초로 변환."""
    if raw is None:
        return 0
    text = str(raw).strip()
    if not text:
        return 0
    try:
        if ':' in text:
            total = 0.0
            for part in text.split(':'):
                total = total * 60 + float(part)
            return int(total)
        return int(float(text))
    except (TypeError, ValueError):
        return 0


def _format_hms(seconds) -> str:
    try:
        seconds = int(float(seconds))
    except (TypeError, ValueError):
        return "-"
    if seconds <= 0:
        return "-"
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _human_size(n) -> str:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return "-"
    if n <= 0:
        return "-"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / 1024 / 1024:.1f} MB"


def _make_filesafe_title(title: str) -> str:
    """Windows에서도 안전한 파일명으로 변환."""
    decomposed = unicodedata.normalize('NFKD', title or '')
    base = ''.join(c for c in decomposed if unicodedata.category(c) != 'Mn')
    base = re.sub(r'[<>:\\\\/|?*"]', ' ', base)
    base = ''.join(ch for ch in base if ch >= ' ')
    base = re.sub(r'\s+', ' ', base).strip().rstrip('.')
    if len(base) > 120:
        base = base[:120].rstrip()
    return base or "audio"


# ---------------------------------------------------------------- BBC 공식 피드

# BBC Learning English 공식 팟캐스트 RSS 피드 (2026-12 확인)
BBC_FEEDS: Dict[str, str] = {
    "6 Minute English (6분 영어)": "p02pc9tn",
    "Learning English Conversations (영어 회화)": "p02pc9zn",
    "Learning English from the News (뉴스로 배우는 영어)": "p05hw4bq",
    "Learning English Grammar (문법)": "p02pc9wq",
    "Learning English Vocabulary (어휘)": "p02pc9xz",
    "Learning Easy English (쉬운 영어)": "p0hsrwv5",
    "Learning English For Work (직장 영어)": "p0h6ffwg",
    "Learning English Stories (이야기)": "p02pc9s1",
}

ITUNES_NS = "http://www.itunes.com/dtds/podcast-1.0.dtd"


def _bbc_high_quality_url(url: str) -> str:
    """피드의 저용량(mp3 low) 주소를 같은 에피소드의 고음질 주소로 바꾼다."""
    if not url:
        return ""
    upgraded = url.replace("audio-nondrm-download-rss-low", "audio-nondrm-download-rss")
    upgraded = upgraded.replace("proto/http/", "proto/https/")
    return upgraded


def _find_episode_page_mp3(page_url: str) -> str:
    """BBC Learning English 에피소드 페이지에서 가장 음질이 좋은 MP3 주소를 찾는다."""
    if not page_url or "/learningenglish/english/features/" not in page_url:
        return ""
    try:
        resp = requests.get(page_url, headers={"User-Agent": UA}, timeout=(10, 40))
        resp.raise_for_status()
    except Exception:  # noqa: BLE001 - 못 찾으면 다음 후보로 넘어간다
        return ""
    found = re.findall(r'https://downloads\.bbc\.co\.uk/[^"\'<> ]+\.mp3', resp.text)
    return found[0] if found else ""


@st.cache_data(ttl=900, show_spinner=False)
def fetch_bbc_episodes(feed_id: str, max_items: int = 60) -> Dict:
    """BBC 공식 RSS 피드에서 에피소드 목록(제목·날짜·길이·오디오 URL)을 읽는다."""
    feed_url = f"https://podcasts.files.bbci.co.uk/{feed_id}.rss"
    resp = requests.get(feed_url, headers={"User-Agent": UA}, timeout=(10, 40))
    resp.raise_for_status()

    root = ET.fromstring(resp.content)
    channel = root.find("channel")
    if channel is None:
        raise ValueError("RSS 형식이 아닙니다 (channel 없음)")

    feed_title = _strip_html(channel.findtext("title") or feed_id)
    episodes: List[Dict] = []

    for item in channel.findall("item"):
        enclosure = item.find("enclosure")
        audio_url = (enclosure.get("url") or "").strip() if enclosure is not None else ""
        if not audio_url:
            media = item.find("{http://search.yahoo.com/mrss/}content")
            if media is not None:
                audio_url = (media.get("url") or "").strip()
        if not audio_url:
            continue

        title = _strip_html(item.findtext("title") or "제목 없음")

        published_date = ""
        published_iso = ""
        raw_date = item.findtext("pubDate") or ""
        if raw_date:
            try:
                dt = parsedate_to_datetime(raw_date).astimezone(KST)
                published_date = dt.strftime("%Y-%m-%d")
                published_iso = dt.strftime("%Y-%m-%d %H:%M")
            except (TypeError, ValueError):
                published_date = raw_date[:16]

        duration = _parse_duration_value(item.findtext(f"{{{ITUNES_NS}}}duration"))

        size = 0
        if enclosure is not None:
            try:
                size = int(enclosure.get("length") or 0)
            except (TypeError, ValueError):
                size = 0

        guid = (item.findtext("guid") or "").strip()
        episode_id = guid.split(":")[-1] if guid else audio_url[-24:]

        description_text = html.unescape(item.findtext("description") or "")
        page_candidates = re.findall(
            r'https?://www\.bbc\.co\.uk/learningenglish/english/features/[^"\'<>\s]+',
            description_text,
        )

        episodes.append({
            "id": episode_id,
            "ep_page": page_candidates[0] if page_candidates else "",
            "title": title,
            "subtitle": _strip_html(item.findtext(f"{{{ITUNES_NS}}}subtitle") or ""),
            "published": published_date,
            "published_full": published_iso,
            "duration": duration,
            "duration_str": _format_hms(duration),
            "size": size,
            "size_str": _human_size(size),
            "audio_url": audio_url,
            "hq_url": _bbc_high_quality_url(audio_url),
            "page_url": (item.findtext("link") or "").strip(),
        })

        if len(episodes) >= max_items:
            break

    return {"feed_title": feed_title, "feed_url": feed_url, "episodes": episodes}


@st.cache_data(ttl=3600, max_entries=16, show_spinner=False)
def fetch_bbc_audio(page_url: str, urls: Tuple[str, ...]) -> Tuple[Optional[bytes], str, str]:
    """BBC 공식 오디오를 서버에서 받아 MP3 바이트로 돌려준다.

    에피소드 페이지의 고음질 MP3(260kbps) → 피드 고음질(128kbps) → 피드 원본 순서로 시도한다.
    """
    last_error = ""
    seen = set()

    page_mp3 = _find_episode_page_mp3(page_url)
    candidates = ([page_mp3] if page_mp3 else []) + list(urls)

    for url in candidates:
        if not url or url in seen:
            continue
        seen.add(url)
        try:
            resp = requests.get(url, headers={"User-Agent": UA}, timeout=(10, 180))
            resp.raise_for_status()
            data = resp.content
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if len(data) < 50_000:
                raise ValueError(f"내려받은 파일이 너무 작습니다 ({len(data):,} bytes)")
            if data[:3] != b"ID3" and "audio" not in ctype and "octet-stream" not in ctype:
                raise ValueError(f"오디오 응답이 아닙니다 (Content-Type: {ctype or '없음'})")
            return data, resp.url or url, ""
        except Exception as exc:  # noqa: BLE001 - 사용자에게 이유를 보여주기 위해
            last_error = f"{url.split('/')[-1][:60]} → {exc}"
    return None, "", last_error


# ---------------------------------------------------------------- yt-dlp 다운로더


class YouTubeAudioDownloader:
    # YouTube가 데이터센터 IP를 차단(403 / 봇 확인)할 때 순서대로 시도할 설정 조합.
    # 앞의 설정이 실패하면 다음 클라이언트 조합으로 자동 재시도한다.
    DOWNLOAD_ATTEMPTS = (
        ('기본 설정', {}),
        ('android_vr 클라이언트', {
            'extractor_args': {'youtube': {'player_client': ['android_vr']}},
        }),
        ('web_safari HLS 클라이언트', {
            'extractor_args': {'youtube': {'player_client': ['web_safari']}},
            'format': 'bestaudio[protocol^=m3u8]/bestaudio/best',
            'impersonate': IMPERSONATE_CHROME,
        }),
    )

    DIRECT_AUDIO_EXTS = ('.mp3', '.m4a', '.aac', '.wav', '.ogg', '.oga', '.opus', '.flac')

    def __init__(self, download_dir: str = "downloads"):
        """
        초기화

        Args:
            download_dir: 다운로드 파일을 저장할 디렉토리
        """
        self.download_dir = download_dir
        if not os.path.exists(download_dir):
            os.makedirs(download_dir)
        self.last_error = ""

        # yt-dlp 옵션 설정
        # Streamlit Cloud에서는 FFmpeg가 PATH에 있을 것으로 예상
        self.ydl_opts = {
            'format': 'bestaudio/best',
            'postprocessors': [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': '192',
            }],
            'outtmpl': os.path.join(download_dir, '%(title)s.%(ext)s'),
            'quiet': True,
            'no_warnings': False,
            'noprogress': True,
            'progress_hooks': [],
            'postprocessor_hooks': [],
            # YouTube JS 챌린지(nsig / PO token) 해결용 런타임
            'js_runtimes': self._js_runtimes(),
            # 네트워크 안정성
            'force_ipv4': True,
            'retries': 3,
            'fragment_retries': 3,
            'socket_timeout': 30,
        }

        # (선택) Streamlit Secrets 로 주거용 프록시 / YouTube 츄키를 넣을 수 있다.
        proxy = _secret("YOUTUBE_PROXY")
        if proxy:
            self.ydl_opts['proxy'] = proxy
        cookie_file = self._write_cookie_file(_secret("YOUTUBE_COOKIES"))
        if cookie_file:
            self.ydl_opts['cookiefile'] = cookie_file

        # 진행 표시 훅 연결
        self.ydl_opts['progress_hooks'].append(self._progress_hook)
        self.ydl_opts['postprocessor_hooks'].append(self._postprocessor_hook)

        # Streamlit 세션 상태에 진행상황 저장용
        if 'progress' not in st.session_state:
            st.session_state.progress = None

    @staticmethod
    def _write_cookie_file(cookies_text: str):
        """Secrets에 넣은 Netscape 형식 츄키 내용을 임시 파일로 저장."""
        if not cookies_text:
            return None
        try:
            path = os.path.join(tempfile.gettempdir(), 'yt_cookies.txt')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(cookies_text if cookies_text.endswith('\n') else cookies_text + '\n')
            os.chmod(path, 0o600)
            return path
        except OSError:
            return None

    @staticmethod
    def _js_runtimes() -> Dict[str, Dict]:
        """사용 가능한 JavaScript 런타임을 yt-dlp 형식으로 반환."""
        runtimes: Dict[str, Dict] = {}
        venv_bin = os.path.dirname(sys.executable)
        for name in ('deno', 'node', 'bun'):
            path = shutil.which(name) or os.path.join(venv_bin, name)
            if path and os.path.exists(path):
                runtimes[name] = {'path': path}
        return runtimes or {'deno': {}}

    def _normalize_visible_text(self, text: str) -> str:
        """유니코드 수학 볼드 등 특수 스타일 문자를 일반 문자로 정규화."""
        if not text:
            return ""
        # NFKD 정규화로 호환 분해 후 결합 부호 제거
        decomposed = unicodedata.normalize('NFKD', text)
        without_marks = ''.join(c for c in decomposed if unicodedata.category(c) != 'Mn')
        # 가시성 향상을 위해 공백 정리
        normalized_spaces = re.sub(r"\s+", " ", without_marks).strip()
        return normalized_spaces

    def _make_filesafe_title(self, title: str) -> str:
        """Windows에서도 안전한 파일명으로 변환."""
        return _make_filesafe_title(self._normalize_visible_text(title))

    def _progress_hook(self, status_dict: Dict):
        """다운로드 진행상황 표시 훅"""
        status = status_dict.get('status')
        if status == 'downloading':
            downloaded = status_dict.get('downloaded_bytes') or 0
            total = status_dict.get('total_bytes') or status_dict.get('total_bytes_estimate') or 0
            percent = (downloaded / total * 100) if total else 0.0
            st.session_state.progress = {
                'percent': percent,
                'speed': status_dict.get('speed'),
                'eta': status_dict.get('eta'),
                'downloaded': downloaded,
                'total': total,
            }
        elif status == 'finished':
            st.session_state.progress = {'status': 'converting'}
        elif status == 'error':
            st.session_state.progress = {'status': 'error'}

    def _postprocessor_hook(self, pp_dict: Dict):
        """후처리(오디오 변환) 진행 표시 훅"""
        status = pp_dict.get('status')
        pp = pp_dict.get('postprocessor')
        if status == 'started' and pp == 'FFmpegExtractAudio':
            st.session_state.progress = {'status': 'converting'}
        elif status == 'finished' and pp == 'FFmpegExtractAudio':
            st.session_state.progress = {'status': 'completed'}

    # ------------------------------------------------------------ 채널 목록

    def get_channel_videos(self, channel_name: str, max_results: int = SEARCH_RESULT_LIMIT) -> List[Dict]:
        """
        채널명으로 최신 영상 목록 가져오기

        Args:
            channel_name: 유튜브 채널명
            max_results: 가져올 최대 영상 수

        Returns:
            영상 정보 리스트
        """
        search_opts = {
            'quiet': True,
            'no_warnings': True,
            'extract_flat': True,
        }

        try:
            with YoutubeDL(search_opts) as ydl:
                # 방법 1: 채널명으로 검색하여 채널 URL 찾기
                try:
                    search_query = f"ytsearch1:{channel_name}"
                    info = ydl.extract_info(search_query, download=False)

                    if info and 'entries' in info and len(info['entries']) > 0:
                        first_result = info['entries'][0]
                        channel_id = first_result.get('channel_id') or first_result.get('channel')
                        channel_name_found = first_result.get('channel')

                        if channel_id or channel_name_found:
                            # 채널 URL 구성
                            if channel_id:
                                if channel_id.startswith('@'):
                                    channel_url = f"https://www.youtube.com/{channel_id}/videos"
                                elif channel_id.startswith('UC'):
                                    channel_url = f"https://www.youtube.com/channel/{channel_id}/videos"
                                else:
                                    channel_url = f"https://www.youtube.com/channel/{channel_id}/videos"
                            elif channel_name_found:
                                channel_url = f"https://www.youtube.com/c/{channel_name_found}/videos"
                            else:
                                channel_url = None

                            if channel_url:
                                return self._get_videos_from_url(channel_url, max_results)
                except Exception:
                    pass

                # 방법 2: 직접 채널 URL 시도
                possible_urls = [
                    f"https://www.youtube.com/@{channel_name}/videos",
                    f"https://www.youtube.com/c/{channel_name}/videos",
                    f"https://www.youtube.com/user/{channel_name}/videos",
                    f"https://www.youtube.com/channel/{channel_name}/videos",
                ]

                for url in possible_urls:
                    try:
                        videos = self._get_videos_from_url(url, max_results)
                        if videos:
                            return videos
                    except Exception:
                        continue

                return []

        except Exception as e:
            st.error(f"오류 발생: {e}")
            return []

    def _get_videos_from_url(self, channel_url: str, max_results: int = SEARCH_RESULT_LIMIT) -> Optional[List[Dict]]:
        """채널/재생목록 URL로부터 영상 목록 가져오기"""
        channel_opts = {
            'quiet': True,
            'no_warnings': True,
            'extract_flat': True,
            # 앞의 max_results개만 요청해서 채널 전체 목록(수천 개)을 받아오지 않는다
            'playlist_items': f'1:{max_results}',
        }

        try:
            with YoutubeDL(channel_opts) as ydl:
                channel_info = ydl.extract_info(channel_url, download=False)

                if channel_info and 'entries' in channel_info:
                    videos = []
                    for i, entry in enumerate(channel_info['entries'][:max_results], 1):
                        if not entry:
                            continue
                        video_id = entry.get('id')
                        if not video_id:
                            continue
                        title = entry.get('title', '제목 없음')
                        url = entry.get('url') or f"https://www.youtube.com/watch?v={video_id}"
                        duration = entry.get('duration', 0)

                        videos.append({
                            'index': i,
                            'title': title,
                            'url': url,
                            'id': video_id,
                            'duration': duration,
                        })

                    return videos if videos else None
        except Exception as e:
            raise Exception(f"URL에서 영상 목록 가져오기 실패: {e}")

    def format_duration(self, seconds) -> str:
        """초를 시간:분:초 형식으로 변환"""
        if not seconds:
            return "알 수 없음"
        seconds = int(float(seconds))
        hours = seconds // 3600
        minutes = (seconds % 3600) // 60
        secs = seconds % 60
        if hours > 0:
            return f"{hours}:{minutes:02d}:{secs:02d}"
        return f"{minutes}:{secs:02d}"

    # ------------------------------------------------------- 단일 미디어 URL

    def _is_direct_audio_url(self, url: str) -> bool:
        """확장자가 오디오 파일인 직접 링크인지 판별."""
        try:
            path = urlparse(url).path.lower()
        except ValueError:
            return False
        return path.endswith(self.DIRECT_AUDIO_EXTS)

    def get_media_info(self, url: str) -> Optional[Dict]:
        """단일 영상/오디오 URL의 정보를 조회한다. 실패하면 last_error에 이유를 담는다."""
        self.last_error = ""
        url = (url or "").strip()
        if not re.match(r'^https?://', url):
            self.last_error = "URL은 http:// 또는 https:// 로 시작해야 합니다."
            return None

        if self._is_direct_audio_url(url):
            path = unquote(urlparse(url).path)
            name = os.path.splitext(os.path.basename(path))[0] or "audio"
            return {
                'title': name,
                'url': url,
                'extractor': '직접 오디오 링크',
                'uploader': urlparse(url).netloc,
                'duration': 0,
                'duration_str': '-',
                'direct': True,
            }

        info_opts = {
            'quiet': True,
            'no_warnings': True,
            'skip_download': True,
            'noplaylist': True,
            'js_runtimes': self._js_runtimes(),
            'force_ipv4': True,
            'socket_timeout': 30,
        }
        for key in ('proxy', 'cookiefile'):
            if key in self.ydl_opts:
                info_opts[key] = self.ydl_opts[key]

        try:
            with YoutubeDL(info_opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as e:  # noqa: BLE001 - 이유를 그대로 보여준다
            self.last_error = str(e).strip() or e.__class__.__name__
            return None

        if not info:
            self.last_error = "이 URL에서 미디어 정보를 찾지 못했습니다."
            return None

        if info.get('_type') in ('playlist', 'multi_video') or info.get('entries'):
            self.last_error = (
                "재생목록·채널 주소입니다. 영상 하나의 주소를 넣거나, "
                "위쪽 채널 검색을 이용해 주세요."
            )
            return None

        duration = info.get('duration') or 0
        return {
            'title': info.get('title') or '제목 없음',
            'url': info.get('webpage_url') or url,
            'extractor': info.get('extractor_key') or info.get('extractor') or '기타 사이트',
            'uploader': info.get('uploader') or info.get('channel') or '',
            'duration': duration,
            'duration_str': self.format_duration(duration) if duration else '-',
            'direct': False,
        }

    def download_media(self, url: str, title: str = "", direct: bool = False) -> Optional[str]:
        """단일 미디어 URL을 MP3로 저장. 직접 오디오 링크는 변환 없이 그대로 받는다."""
        if direct or self._is_direct_audio_url(url):
            return self._download_direct_audio(url, title)
        return self.download_video(url, title)

    def _download_direct_audio(self, url: str, title: str = "") -> Optional[str]:
        """직접 오디오 링크를 스트리밍으로 저장(ffmpeg 불필요)."""
        self.last_error = ""
        st.session_state.progress = {'status': 'downloading', 'percent': 0}
        path_part = urlparse(url).path.lower()
        raw_ext = os.path.splitext(path_part)[1] or '.mp3'
        ext = raw_ext if raw_ext in self.DIRECT_AUDIO_EXTS else '.mp3'
        safe_title = self._make_filesafe_title(title or "audio")
        target = os.path.join(self.download_dir, f"{safe_title}{ext}")
        temp_target = target + ".part"

        try:
            with requests.get(url, headers={"User-Agent": UA}, stream=True, timeout=(10, 120)) as resp:
                resp.raise_for_status()
                ctype = (resp.headers.get("Content-Type") or "").lower()
                total = int(resp.headers.get("Content-Length") or 0)
                written = 0
                with open(temp_target, 'wb') as f:
                    for chunk in resp.iter_content(chunk_size=64 * 1024):
                        if not chunk:
                            continue
                        f.write(chunk)
                        written += len(chunk)
                        if total:
                            st.session_state.progress = {
                                'status': 'downloading',
                                'percent': written / total * 100,
                                'downloaded': written,
                                'total': total,
                            }
            if written < 10_000:
                raise ValueError(f"내려받은 파일이 너무 작습니다 ({written:,} bytes)")
            if 'audio' not in ctype and 'octet-stream' not in ctype and 'text/html' in ctype:
                raise ValueError("오디오가 아니라 웹페이지(HTML)가 내려왔습니다. 링크를 확인해 주세요.")
            os.replace(temp_target, target)
            st.session_state.progress = {'status': 'completed'}
            return target
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc) or exc.__class__.__name__
            if os.path.exists(temp_target):
                try:
                    os.remove(temp_target)
                except OSError:
                    pass
            return None

    # ------------------------------------------------------------ 다운로드

    def download_video(self, video_url: str, video_title: str = "") -> Optional[str]:
        """
        영상을 MP3로 다운로드

        Args:
            video_url: 다운로드할 영상 URL
            video_title: 영상 제목 (로그용)

        Returns:
            다운로드된 파일 경로 (성공 시)
        """
        st.session_state.progress = {'status': 'downloading', 'percent': 0}
        self.last_error = ""
        # 파일명 안전화 적용
        safe_title = self._make_filesafe_title(video_title or "")

        errors: List[str] = []
        for label, overrides in self.DOWNLOAD_ATTEMPTS:
            ydl_opts_local = dict(self.ydl_opts)
            ydl_opts_local['outtmpl'] = os.path.join(self.download_dir, f"{safe_title}.%(ext)s")
            ydl_opts_local.update(overrides)

            try:
                with YoutubeDL(ydl_opts_local) as ydl:
                    ydl.download([video_url])
            except Exception as e:
                message = str(e).strip() or e.__class__.__name__
                errors.append(f"{label}: {message}")
                self._remove_partial_files(safe_title)
                continue

            downloaded_path = self._find_downloaded_file(safe_title)
            if downloaded_path:
                return downloaded_path

            errors.append(f"{label}: 다운로드는 끝났지만 mp3 파일을 찾지 못했습니다")
            self._remove_partial_files(safe_title)

        self.last_error = "\n".join(errors)
        return None

    def _find_downloaded_file(self, safe_title: str):
        """다운로드 결과 mp3 경로 찾기."""
        expected_path = os.path.join(self.download_dir, f"{safe_title}.mp3")
        if os.path.exists(expected_path):
            return expected_path

        try:
            candidates = [
                f for f in os.listdir(self.download_dir)
                if f.startswith(safe_title) and f.endswith('.mp3')
            ]
        except OSError:
            return None

        if not candidates:
            return None
        candidates.sort(
            key=lambda x: os.path.getmtime(os.path.join(self.download_dir, x)),
            reverse=True,
        )
        return os.path.join(self.download_dir, candidates[0])

    def _remove_partial_files(self, safe_title: str):
        """재시도를 방해하지 않도록 실패한 시도의 임시 파일 정리."""
        for suffix in ('.part', '.ytdl', '.temp'):
            path = os.path.join(self.download_dir, f"{safe_title}{suffix}")
            if os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass


# ---------------------------------------------------------------- 화면 조각


def _render_download_button(file_path: str, file_name: str, key: str, mime: str = "audio/mpeg"):
    """완성된 파일을 브라우저로 내려받는 버튼."""
    try:
        with open(file_path, 'rb') as f:
            file_data = f.read()
        size = _human_size(os.path.getsize(file_path))
        st.download_button(
            label=f"💾 MP3 저장 ({size})",
            data=file_data,
            file_name=file_name,
            mime=mime,
            key=key,
            # 클릭해도 앱을 다시 실행하지 않게 함 → 큰 파일도 다운로드가 끊기지 않음
            on_click="ignore",
        )
    except Exception as e:
        st.error(f"파일 읽기 오류: {e}")


def render_bbc_tab():
    """🎧 BBC 공식 MP3 탭."""
    st.markdown(
        "**BBC Learning English 공식 팟캐스트**에서 최신 에피소드를 골라 바로 MP3로 저장합니다. "
        "유튜브를 거치지 않고 BBC가 제공하는 공식 오디오를 그대로 받습니다."
    )

    col1, col2 = st.columns([3, 1])
    with col1:
        feed_label = st.selectbox("프로그램", list(BBC_FEEDS.keys()), key="bbc_feed_select")
    with col2:
        st.write("")
        if st.button("🔄 새로고침", use_container_width=True, key="bbc_refresh"):
            fetch_bbc_episodes.clear()
            st.rerun()

    count = st.slider("최근 에피소드 수", min_value=3, max_value=30, value=8, step=1, key="bbc_count")

    feed_id = BBC_FEEDS[feed_label]
    with st.spinner("BBC 공식 피드에서 목록을 불러오는 중..."):
        try:
            feed = fetch_bbc_episodes(feed_id)
        except Exception as e:  # noqa: BLE001
            st.error(f"BBC 피드를 불러오지 못했습니다: {e}")
            st.caption("네트워크 상태를 확인한 뒤 '🔄 새로고침'을 눌러 주세요.")
            return

    episodes = feed["episodes"][:count]
    if not episodes:
        st.warning("피드에 에피소드가 없습니다.")
        return

    st.caption(
        f"피드: [{feed['feed_title']}]({feed['feed_url']}) · 최신 {len(feed['episodes'])}개 중 {len(episodes)}개 표시"
    )
    st.caption(
        "용량은 피드 표기(저용량) 기준입니다. 실제로는 **에피소드 페이지의 고음질 MP3(260kbps) → "
        "피드 고음질(128kbps) → 피드 원본** 순서로 받으므로 더 클 수 있습니다."
    )

    if 'bbc_ready' not in st.session_state:
        st.session_state.bbc_ready = {}

    selected = []
    for ep in episodes:
        col_check, col_info = st.columns([1, 9])
        with col_check:
            if st.checkbox("선택", key=f"bbc_pick_{feed_id}_{ep['id']}", label_visibility="hidden"):
                selected.append(ep)
        with col_info:
            title = html.escape(ep['title'])
            meta = f"📅 {ep['published'] or '-'} · ⏱️ {ep['duration_str']} · 💽 {ep['size_str']} 이상"
            st.markdown(f"<div style='font-size:19px; margin-bottom:2px;'>{title}</div>", unsafe_allow_html=True)
            if ep['page_url']:
                st.markdown(
                    f"<div style='color:#666;'>{meta} | 🔗 <a href='{ep['page_url']}' target='_blank'>BBC 페이지</a></div>",
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(f"<div style='color:#666;'>{meta}</div>", unsafe_allow_html=True)
        st.markdown("---")

    if not selected:
        st.info("에피소드를 선택하면 아래에 MP3 준비 버튼이 나타납니다.")
    else:
        if st.button(f"⬇️ 선택한 에피소드 MP3 준비 ({len(selected)}개)", type="primary",
                     use_container_width=True, key="bbc_prepare"):
            progress = st.progress(0.0)
            status = st.empty()
            failed = []
            for i, ep in enumerate(selected):
                status.info(f"📥 내려받는 중 ({i + 1}/{len(selected)}): {ep['title']}")
                progress.progress((i + 1) / len(selected))
                data, used_url, error = fetch_bbc_audio(
                    ep.get('ep_page', ''), (ep['hq_url'], ep['audio_url'])
                )
                if data:
                    file_name = f"{ep['published'] or 'BBC'}_{_make_filesafe_title(ep['title'])}.mp3"
                    st.session_state.bbc_ready[ep['id']] = {
                        'data': data,
                        'file_name': file_name,
                        'title': ep['title'],
                        'feed': feed_label,
                        'size': len(data),
                        'source': used_url,
                    }
                else:
                    failed.append((ep['title'], error))
            progress.empty()
            status.empty()
            if failed:
                st.error(f"{len(failed)}개는 받지 못했습니다.")
                for title, error in failed:
                    st.markdown(f"**{html.escape(title)}**")
                    st.code(error, language=None)
            if st.session_state.bbc_ready:
                st.success(f"✅ MP3 {len(st.session_state.bbc_ready)}개가 준비되었습니다. 아래 버튼으로 저장하세요.")

    if st.session_state.get('bbc_ready'):
        st.markdown(f"### 📁 준비된 MP3 파일 ({len(st.session_state.bbc_ready)}개)")
        for ep_id, item in list(st.session_state.bbc_ready.items()):
            col_a, col_b = st.columns([3, 1])
            with col_a:
                st.markdown(f"**{html.escape(item['title'])}**")
                st.caption(f"{item['file_name']} · {_human_size(item['size'])} · 출처: BBC 공식 팟캐스트")
            with col_b:
                st.download_button(
                    label="💾 MP3 저장",
                    data=item['data'],
                    file_name=item['file_name'],
                    mime="audio/mpeg",
                    key=f"bbc_dl_{ep_id}",
                    # 클릭해도 앱을 다시 실행하지 않게 함 → 큰 파일도 다운로드가 끊기지 않음
                    on_click="ignore",
                )
            st.markdown("---")
        if st.button("🗑️ 준비된 목록 비우기", key="bbc_clear"):
            st.session_state.bbc_ready = {}
            st.rerun()


def render_media_url_section(downloader: "YouTubeAudioDownloader"):
    """🔗 단일 URL(타 사이트·직접 MP3) 다운로드 섹션."""
    st.markdown("### 🔗 다른 사이트·직접 MP3 링크로 받기")
    st.caption(
        "유튜브 말고도 yt-dlp가 지원하는 사이트(사운드클라우드, 비메오, 데일리모션, 팟캐스트 페이지 등)와 "
        "오디오 파일 주소(.mp3 등)를 넣으면 MP3로 받을 수 있습니다."
    )

    if 'media_input_value' not in st.session_state:
        st.session_state.media_input_value = ""
    if 'media_input_key' not in st.session_state:
        st.session_state.media_input_key = 0

    url_input = st.text_input(
        "영상·오디오 주소",
        value=st.session_state.media_input_value,
        placeholder="예: https://soundcloud.com/계정/곡이름  또는  https://.../audio.mp3",
        key=f"media_url_input_{st.session_state.media_input_key}",
    )

    col1, col2 = st.columns([1, 3])
    with col1:
        check_clicked = st.button("🔎 정보 확인", use_container_width=True, key="media_check")
    with col2:
        if st.button("🧹 입력·결과 지우기", key="media_clear"):
            st.session_state.media_item = None
            st.session_state.media_files = []
            st.session_state.media_input_value = ""
            st.session_state.media_input_key += 1  # 입력창을 새로 만들어 내용을 비운다
            st.rerun()

    if check_clicked and url_input.strip():
        with st.spinner("미디어 정보를 확인하는 중..."):
            item = downloader.get_media_info(url_input.strip())
        if item:
            st.session_state.media_item = item
            st.session_state.media_files = []
        else:
            st.session_state.media_item = None
            st.session_state.media_files = []
            st.error("이 주소에서는 미디어를 찾지 못했습니다.")
            st.code(downloader.last_error or "알 수 없는 이유", language=None)
            if any(marker in (downloader.last_error or "") for marker in IP_BLOCK_MARKERS):
                st.info(IP_BLOCK_HINT)

    item = st.session_state.get('media_item')
    if item:
        st.markdown("---")
        col_a, col_b = st.columns([3, 1])
        with col_a:
            st.markdown(f"**{html.escape(item['title'])}**")
            st.caption(
                f"사이트: {item['extractor']}"
                + (f" · 올린 사람: {item['uploader']}" if item.get('uploader') else "")
                + f" · 길이: {item['duration_str']}"
            )
            st.code(item['url'], language=None)
        with col_b:
            if st.button("⬇️ MP3로 받기", type="primary", use_container_width=True, key="media_download"):
                with st.spinner("MP3로 받는 중... (사이트에 따라 1~2분 걸릴 수 있습니다)"):
                    path = downloader.download_media(item['url'], item['title'], direct=bool(item.get('direct')))
                if path:
                    st.session_state.media_files = [{
                        'title': item['title'],
                        'path': path,
                        'filename': os.path.basename(path),
                    }]
                else:
                    st.session_state.media_files = []
                    st.error("다운로드에 실패했습니다.")
                    st.code(downloader.last_error or "알 수 없는 오류", language=None)
                    if any(marker in (downloader.last_error or "") for marker in IP_BLOCK_MARKERS):
                        st.info(IP_BLOCK_HINT)

    for file_info in st.session_state.get('media_files', []):
        st.markdown("---")
        st.markdown(f"**{html.escape(file_info['title'])}**")
        st.caption(f"{file_info['filename']} · {_human_size(os.path.getsize(file_info['path']))}")
        _render_download_button(
            file_info['path'], file_info['filename'], key=f"media_dl_{file_info['filename']}"
        )


def render_youtube_tab(downloader: "YouTubeAudioDownloader"):
    """🎵 유튜브·타 사이트 탭."""
    if 'videos' not in st.session_state:
        st.session_state.videos = None

    col1, col2 = st.columns([3, 1])

    with col1:
        if 'channel_input_value' not in st.session_state:
            st.session_state.channel_input_value = ""
        if 'input_key' not in st.session_state:
            st.session_state.input_key = 0

        channel_input = st.text_input(
            "채널명 · 채널 URL · 영상 URL",
            value=st.session_state.channel_input_value,
            placeholder="예: TED 또는 https://www.youtube.com/@TED/videos 또는 영상 하나의 URL",
            key=f"channel_input_{st.session_state.input_key}",
        )

    with col2:
        st.write("")  # 간격 맞추기
        search_button = st.button("🔍 검색", type="primary", use_container_width=True, key="yt_search")

    # 자주 쓰는 채널 빠른 선택 버튼 (URL 사용 - 더 빠름)
    st.markdown("### ⚡ 자주 쓰는 채널")
    quick_channel_bbc = st.button("🎧 BBC Learning English (유튜브 채널)", use_container_width=True, key="quick_bbc")
    quick_channel_bob = st.button("📺 Learn English with Bob the Canadian", use_container_width=True, key="quick_bob")

    def quick_search(channel_url: str, fallback_name: str):
        with st.spinner("채널을 검색하는 중..."):
            try:
                videos = downloader._get_videos_from_url(channel_url, max_results=SEARCH_RESULT_LIMIT)
                if not videos:
                    videos = downloader.get_channel_videos(fallback_name, max_results=SEARCH_RESULT_LIMIT)
                if videos:
                    st.session_state.videos = videos
                    st.session_state.channel_input_value = ""
                    st.session_state.input_key += 1  # 입력창 key 변경으로 강제 재생성
                    st.rerun()
                else:
                    st.error("❌ 영상을 찾을 수 없습니다.")
                    st.session_state.videos = None
                    st.rerun()
            except Exception as e:
                st.error(f"오류 발생: {e}")
                st.session_state.videos = None

    if quick_channel_bbc:
        quick_search(
            channel_url="https://www.youtube.com/@bbclearningenglish/videos",
            fallback_name="BBC Learning English",
        )
    if quick_channel_bob:
        quick_search(
            channel_url="https://www.youtube.com/@LearnEnglishwithBobtheCanadian/videos",
            fallback_name="Learn English with Bob the Canadian",
        )

    # 영상 검색 실행 (일반 검색 버튼)
    if search_button and channel_input:
        search_term = channel_input.strip()

        with st.spinner("확인하는 중..."):
            videos = None
            if search_term.startswith('http'):
                try:
                    videos = downloader._get_videos_from_url(search_term, max_results=SEARCH_RESULT_LIMIT)
                except Exception:
                    videos = None
                if not videos:
                    # 채널/재생목록이 아니면 단일 영상·타 사이트 주소로 처리
                    item = downloader.get_media_info(search_term)
                    st.session_state.channel_input_value = ""
                    st.session_state.input_key += 1
                    if item:
                        st.session_state.media_item = item
                        st.session_state.media_files = []
                        st.session_state.videos = None
                        st.rerun()
                    else:
                        st.session_state.videos = None
                        st.error("❌ 이 주소에서 영상·오디오를 찾지 못했습니다.")
                        st.code(downloader.last_error or "알 수 없는 이유", language=None)
                        if any(marker in (downloader.last_error or "") for marker in IP_BLOCK_MARKERS):
                            st.info(IP_BLOCK_HINT)
                    st.stop()
            else:
                try:
                    videos = downloader.get_channel_videos(search_term, max_results=SEARCH_RESULT_LIMIT)
                except Exception as e:
                    st.error(f"오류 발생: {e}")
                    videos = None

            st.session_state.channel_input_value = ""
            st.session_state.input_key += 1

            if videos:
                st.session_state.videos = videos
                st.success(f"✅ {len(videos)}개의 영상을 찾았습니다!")
            else:
                st.error("❌ 영상을 찾을 수 없습니다. 채널명 또는 URL을 확인해주세요.")
                st.session_state.videos = None
            st.rerun()

    # 영상 목록 표시
    if st.session_state.videos:
        st.markdown("---")
        st.subheader(f"📹 영상 목록 ({len(st.session_state.videos)}개)")

        selected_videos = []
        for video in st.session_state.videos:
            col1, col2, col3 = st.columns([1, 5, 1])

            with col1:
                if st.checkbox("선택", key=f"video_{video['id']}", label_visibility="hidden"):
                    selected_videos.append(video)

            with col2:
                duration_str = downloader.format_duration(video.get('duration', 0))
                title_norm = html.escape(downloader._normalize_visible_text(video['title']))
                st.markdown(f"<div style='font-size: 20px; font-weight: 400; margin-bottom: 5px;'>{title_norm}</div>", unsafe_allow_html=True)
                st.markdown(f"<p style='color: #666; margin-top: 5px;'>⏱️ {duration_str} | 🔗 <a href='{html.escape(video['url'])}' target='_blank'>YouTube 보기</a></p>", unsafe_allow_html=True)

            with col3:
                st.markdown(f"<div style='text-align: center; color: #888;'>#{video['index']}</div>", unsafe_allow_html=True)

            st.markdown("---")

        if selected_videos:
            st.markdown("---")
            st.subheader(f"📥 다운로드 ({len(selected_videos)}개 선택됨)")

            if st.button("⬇️ 선택한 영상 다운로드", type="primary", use_container_width=True, key="yt_download"):
                progress_bar = st.progress(0)
                status_text = st.empty()
                downloaded_files_list = []
                failed_downloads = []
                total_selected = len(selected_videos)

                for idx, video in enumerate(selected_videos):
                    status_text.info(f"📥 다운로드 중 ({idx + 1}/{total_selected}): {video['title']}")
                    progress_bar.progress((idx + 1) / total_selected)

                    downloaded_file = downloader.download_video(video['url'], video['title'])

                    if downloaded_file:
                        title_display = downloader._normalize_visible_text(video['title'])
                        downloaded_files_list.append({
                            'title': title_display,
                            'path': downloaded_file,
                            'filename': os.path.basename(downloaded_file),
                        })
                    else:
                        failed_downloads.append({
                            'title': downloader._normalize_visible_text(video['title']),
                            'error': downloader.last_error or '알 수 없는 오류',
                        })

                progress_bar.empty()
                success_count = len(downloaded_files_list)
                if success_count == total_selected:
                    status_text.success(f"✅ 모든 다운로드가 완료되었습니다! ({success_count}개)")
                elif success_count > 0:
                    status_text.warning(
                        f"⚠️ {success_count}/{total_selected}개만 다운로드되었습니다. "
                        f"실패한 {len(failed_downloads)}개는 아래 오류 내용을 확인하세요."
                    )
                else:
                    status_text.error("❌ 다운로드에 실패했습니다. 아래 오류 내용을 확인하세요.")

                if failed_downloads:
                    if any(marker in failure['error'] for failure in failed_downloads for marker in IP_BLOCK_MARKERS):
                        st.info(IP_BLOCK_HINT)
                    with st.expander(f"❌ 다운로드 실패 원인 ({len(failed_downloads)}개)", expanded=(success_count == 0)):
                        for failure in failed_downloads:
                            st.markdown(f"**{failure['title']}**")
                            st.code(failure['error'], language=None)

                if downloaded_files_list:
                    st.markdown("### 📁 다운로드 완료된 파일")
                    for file_info in downloaded_files_list:
                        col1, col2 = st.columns([3, 1])
                        with col1:
                            st.markdown(f"**{html.escape(file_info['title'])}**")
                            st.code(os.path.abspath(file_info['path']), language=None)
                        with col2:
                            _render_download_button(
                                file_info['path'],
                                file_info['filename'],
                                key=f"download_btn_{file_info['filename']}",
                            )
                        st.markdown("---")

    st.markdown("---")
    render_media_url_section(downloader)


def main():
    """Streamlit 메인 앱"""
    st.set_page_config(
        page_title="YouTube 오디오 다운로드 (BBC 공식 · 유튜브 · 타 사이트)",
        page_icon="🎧",
        layout="wide",
    )

    st.title("🎧 YouTube 오디오 다운로드")
    st.caption("BBC Learning English 공식 MP3 · 유튜브 채널 · 그 밖의 사이트")

    if 'downloader' not in st.session_state:
        st.session_state.downloader = YouTubeAudioDownloader()
    downloader = st.session_state.downloader

    for key, default in (('media_item', None), ('media_files', []), ('bbc_ready', {})):
        if key not in st.session_state:
            st.session_state[key] = default

    # 사이드바
    with st.sidebar:
        st.header("⚙️ 사용 방법")
        st.markdown("""
        **🎧 BBC 공식 MP3**
        1. 프로그램 선택
        2. 에피소드 체크
        3. `MP3 준비` → `MP3 저장`

        **🎵 유튜브·타 사이트**
        1. 채널명 또는 URL 입력 → 검색
        2. 영상 체크 → 다운로드
        3. 또는 아래에 사운드클라우드·MP3 주소를 붙여넣기
        """)
        st.markdown("---")
        st.caption("💡 채널 URL을 직접 입력하면 더 정확합니다")
        st.caption("예: `https://www.youtube.com/@channelname/videos`")
        st.markdown("---")
        if YTDLP_VERSION:
            runtimes = ", ".join(downloader._js_runtimes().keys()) or "없음"
            st.caption(f"yt-dlp {YTDLP_VERSION} · JS 런타임: {runtimes}")
            st.caption(f"Python {sys.version.split()[0]}")
        st.caption(f"서버 시각: {datetime.now(KST).strftime('%Y-%m-%d %H:%M')} (KST)")

    tab_bbc, tab_youtube = st.tabs(["🎧 BBC 공식 MP3", "🎵 유튜브·타 사이트"])

    with tab_bbc:
        render_bbc_tab()

    with tab_youtube:
        render_youtube_tab(downloader)


if __name__ == "__main__":
    main()
