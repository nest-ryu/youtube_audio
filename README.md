# YouTube 오디오 다운로드 (BBC 공식 · 유튜브 · 타 사이트)

**BBC Learning English 공식 팟캐스트 MP3**를 유튜브를 거치지 않고 받고,
유튜브 채널 영상과 **yt-dlp가 지원하는 다른 사이트·직접 MP3 링크**도 MP3로 저장하는 Streamlit 앱입니다.

실서버: <https://youtube-audio-down.streamlit.app/>

## 화면 구성

| 탭 | 하는 일 |
| --- | --- |
| 🎧 **BBC 공식 MP3** | BBC Learning English 공식 RSS 피드에서 최신 에피소드 목록(제목·날짜·길이·용량)을 읽어 선택한 회차를 바로 MP3로 저장 |
| 🎵 **유튜브·타 사이트** | 채널명/채널 URL로 영상 목록을 받아 MP3 변환, 또는 사운드클라우드·비메오·팟캐스트 페이지·직접 MP3 주소를 넣어 MP3로 저장 |

### 🎧 BBC 공식 MP3 탭

- 프로그램 선택: 6 Minute English, Learning English Conversations, Learning English from the News,
  Learning English Grammar, Learning English Vocabulary, Learning Easy English,
  Learning English For Work, Learning English Stories (2026-12 기준 동작 확인한 8개 피드)
- 피드 목록은 15분간 캐시되고 `🔄 새로고침`으로 즉시 갱신
- 내려받는 주소: 피드의 `enclosure`(저용량) 대신 같은 에피소드의 **고음질(128 kbps)** 주소를 먼저 시도하고,
  실패하면 피드 원본 주소로 자동 대체
- 받은 MP3는 `YYYY-MM-DD_제목.mp3` 이름으로 `💾 MP3 저장` 버튼에서 내려받음

### 🎵 유튜브·타 사이트 탭

- 채널명·채널 URL·영상 URL·재생목록 URL 입력 → 최근 영상 **3개** 표시 → 체크 후 다운로드(192 kbps MP3)
  (검색이 오래 걸리지 않도록 채널 전체 목록 대신 앞의 3개만 요청)
- 채널/재생목록이 아닌 **단일 영상·타 사이트 주소**를 넣으면 자동으로 정보 확인 화면으로 넘어감
- 확장자가 `.mp3 · .m4a · .aac · .wav · .ogg · .opus · .flac` 인 **직접 오디오 링크**는 ffmpeg 변환 없이 그대로 저장
- 그 밖의 주소는 yt-dlp가 처리 (사운드클라우드, 데일리모션, 팟캐스트 페이지 등)

## 필수 요구사항

1. **Python 3.9 이상**
2. **FFmpeg** (오디오 변환용, Streamlit Cloud는 `packages.txt`의 `ffmpeg`)
3. yt-dlp 최신판 + JavaScript 런타임(`deno`/`node`) — YouTube 챌린지 해결용

## 설치 · 실행

```bash
pip install -r requirements.txt
streamlit run youtube_audio_downloader.py
```

## 문제 해결

### `HTTP Error 403: Forbidden` / `Sign in to confirm you're not a bot` (유튜브)
YouTube가 서버(데이터센터) IP를 차단하고 있을 때 생깁니다. Streamlit Cloud 같은 클라우드에서 자주 발생하며,
어떤 yt-dlp 클라이언트 설정으로도 막히는 경우가 있습니다.

1. `requirements.txt`의 yt-dlp가 최신인지 확인 (`pip install -U "yt-dlp[default,curl-cffi]"`)
2. JavaScript 런타임 확인 — 없으면 YouTube 챌린지 해결이 안 되어 403이 늘어납니다.
   이 저장소는 `requirements.txt`의 `deno`, `packages.txt`의 `nodejs`로 해결합니다.
3. 그래도 막히면 IP 문제입니다. 내 PC에서 실행하면 보통 정상 동작합니다.
4. Streamlit Secrets로 설정할 수 있습니다 (앱을 고치지 않아도 됨).
   - `YOUTUBE_PROXY = "http://아이디:비밀번호@호스트:포트"` — 주거용 프록시
   - `YOUTUBE_COOKIES = """(Netscape 형식 cookies.txt 내용)"""` — YouTube 로그인 쿠키
5. 유튜브가 막혀도 **BBC Learning English 음성은 🎧 BBC 공식 MP3 탭**에서 받을 수 있습니다.

### BBC 피드를 불러오지 못할 때
- 피드 주소(`https://podcasts.files.bbci.co.uk/<ID>.rss`)가 열리는지 확인하고 `🔄 새로고침`을 누릅니다.
- 회차가 오래된 프로그램은 피드에 과거분만 있을 수 있습니다(최신 60개까지 표시).

### 사운드클라우드 · 비메오 등이 실패할 때
- 로그인·쿠키가 필요한 사이트는 yt-dlp가 거부합니다. 공개 트랙/영상만 가능합니다.
- 비메오는 현재 웹 클라이언트에 로그인이 필요해 대부분 실패합니다(사이트 정책).
- 직접 MP3 주소는 사이트 정책과 무관하게 내려받을 수 있습니다.

## 라이선스

교육 및 개인 사용 목적으로 제작되었습니다. 각 사이트의 이용약관과 저작권을 준수해 사용하세요.
